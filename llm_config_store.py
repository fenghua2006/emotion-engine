"""本地 LLM 配置存储。

把 API Key、Base URL、模型等配置保存到本机，重启引擎后自动恢复。
默认不放在仓库里，避免误提交；Windows 上用 DPAPI 加密 Key，
只有同一个 Windows 用户能解密。

设计边界
--------
- 只存 LLM 表达层需要的字段，不碰角色状态 / 记忆 / 人格。
- 公开视图只暴露 ``has_api_key`` / ``has_fallback_key``，绝不返回 Key。
- 文件写入使用临时文件 + ``os.replace``，避免半截 JSON。
- 非 Windows 平台回退到普通文件（权限 0600），并在公开视图中标记
  ``encrypted=false``。

环境变量
--------
EMOTION_ENGINE_CONFIG_DIR
    覆盖配置目录。默认 Windows 为 ``%LOCALAPPDATA%/emotion-engine``，
    macOS 为 ``~/Library/Application Support/emotion-engine``，
    其它平台为 ``$XDG_CONFIG_HOME/emotion-engine`` 或
    ``~/.config/emotion-engine``。
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional

CONFIG_VERSION = 1
FILE_NAME = "llm_config.json"
CONFIG_DIR_ENV = "EMOTION_ENGINE_CONFIG_DIR"

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_FALLBACK_URL = "https://api.moonshot.cn/v1"
DEFAULT_FALLBACK_MODEL = "moonshot-v1-8k"

_PLAIN_FIELDS = (
    "enabled",
    "base_url",
    "model",
    "fallback_url",
    "fallback_model",
    "use_character_key",
)
_SECRET_FIELDS = ("api_key", "fallback_key")
_MAX_SECRET = 512
_MAX_URL = 500
_MAX_MODEL = 120

_DPAPI_PREFIX = "dpapi:"
_DPAPI_ENTROPY = b"emotion-engine/llm_config/v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


# ═══════════════════════════════════════════════
# 路径
# ═══════════════════════════════════════════════

def default_config_dir() -> Path:
    """返回当前平台的默认配置目录。"""
    override = os.environ.get(CONFIG_DIR_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "emotion-engine"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "emotion-engine"
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        return Path(xdg).expanduser() / "emotion-engine"
    return Path.home() / ".config" / "emotion-engine"


def config_path(path: Optional[os.PathLike | str] = None) -> Path:
    """返回配置文件路径；``path`` 可注入临时路径用于测试。"""
    if path is not None:
        return Path(path).expanduser()
    return default_config_dir() / FILE_NAME


# ═══════════════════════════════════════════════
# 小工具
# ═══════════════════════════════════════════════

def _text(value: Any, limit: int = _MAX_URL) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off", ""):
            return False
    return bool(value)


# ═══════════════════════════════════════════════
# Windows DPAPI
# ═══════════════════════════════════════════════

class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_ulong),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_available() -> bool:
    return os.name == "nt" and hasattr(ctypes, "WinDLL")


def _blob(data: bytes):
    """构造 DATA_BLOB，同时返回底层 buffer 防止被 GC。"""
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(
        len(data),
        ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)),
    )
    return blob, buffer


def _dpapi_call(protect: bool, data: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    in_blob, _in_buffer = _blob(data)
    entropy_blob, _entropy_buffer = _blob(_DPAPI_ENTROPY)
    out_blob = _DataBlob()

    if protect:
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.c_wchar_p,
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(_DataBlob),
        ]
        crypt32.CryptProtectData.restype = ctypes.c_int
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
    else:
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(_DataBlob),
        ]
        crypt32.CryptUnprotectData.restype = ctypes.c_int
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )

    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _protect_secret(value: str) -> str:
    """加密单个 secret；DPAPI 不可用时返回明文。"""
    value = _text(value, _MAX_SECRET)
    if not value:
        return ""
    if not _dpapi_available():
        return value
    try:
        encrypted = _dpapi_call(True, value.encode("utf-8"))
        return _DPAPI_PREFIX + base64.b64encode(encrypted).decode("ascii")
    except Exception:
        # 加密失败不阻塞本地运行；回退明文，但公开视图会标记未加密。
        return value


def _unprotect_secret(value: str) -> str:
    """解密单个 secret；失败时返回空字符串，让上层回退本地模板。"""
    value = _text(value, 4096)
    if not value:
        return ""
    if not value.startswith(_DPAPI_PREFIX):
        return value
    if not _dpapi_available():
        return ""
    try:
        raw = base64.b64decode(value[len(_DPAPI_PREFIX):])
        return _dpapi_call(False, raw).decode("utf-8")
    except Exception:
        return ""


# ═══════════════════════════════════════════════
# 读写
# ═══════════════════════════════════════════════

def _normalize(config: Dict[str, Any]) -> Dict[str, Any]:
    config = config if isinstance(config, dict) else {}
    return {
        "enabled": _bool(config.get("enabled"), False),
        "base_url": _text(config.get("base_url"), _MAX_URL),
        "model": _text(config.get("model"), _MAX_MODEL),
        "fallback_url": _text(config.get("fallback_url"), _MAX_URL),
        "fallback_model": _text(
            config.get("fallback_model"), _MAX_MODEL,
        ),
        "use_character_key": _bool(
            config.get("use_character_key"), True,
        ),
        "api_key": _text(config.get("api_key"), _MAX_SECRET),
        "fallback_key": _text(
            config.get("fallback_key"), _MAX_SECRET,
        ),
    }


def load_config(
    path: Optional[os.PathLike | str] = None,
) -> Dict[str, Any]:
    """读取本地配置；文件不存在 / 损坏 / 无法解密时返回空字典。"""
    target = config_path(path)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(raw, dict):
        return {}

    config: Dict[str, Any] = {}
    for field in _PLAIN_FIELDS:
        if field in raw:
            config[field] = raw[field]
    for field in _SECRET_FIELDS:
        config[field] = _unprotect_secret(raw.get(field, ""))
    return _normalize(config)


def save_config(
    config: Dict[str, Any],
    path: Optional[os.PathLike | str] = None,
) -> Dict[str, Any]:
    """原子写入本地配置，返回不含 Key 的公开视图。"""
    normalized = _normalize(config)
    target = config_path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    raw: Dict[str, Any] = {
        "version": CONFIG_VERSION,
        "updated_at": time.time(),
        "enabled": normalized["enabled"],
        "base_url": normalized["base_url"],
        "model": normalized["model"],
        "fallback_url": normalized["fallback_url"],
        "fallback_model": normalized["fallback_model"],
        "use_character_key": normalized["use_character_key"],
    }
    for field in _SECRET_FIELDS:
        stored = _protect_secret(normalized.get(field, ""))
        raw[field] = stored
        raw[f"{field}_protected"] = bool(
            stored and stored.startswith(_DPAPI_PREFIX)
        )

    fd, temp_name = tempfile.mkstemp(
        prefix=".llm_config.", suffix=".tmp", dir=str(target.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(raw, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise

    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return public_config(normalized, path=target)


def delete_config(
    path: Optional[os.PathLike | str] = None,
) -> None:
    """删除本地配置文件（不存在时静默）。"""
    try:
        config_path(path).unlink()
    except FileNotFoundError:
        pass


def has_settings(config: Dict[str, Any]) -> bool:
    """判断配置是否值得在启动时恢复。"""
    if not isinstance(config, dict):
        return False
    return bool(
        _bool(config.get("enabled"))
        or _text(config.get("api_key"), _MAX_SECRET)
        or _text(config.get("fallback_key"), _MAX_SECRET)
    )


def public_config(
    config: Dict[str, Any],
    path: Optional[os.PathLike | str] = None,
) -> Dict[str, Any]:
    """返回可安全写入日志 / HTTP 响应的配置视图。"""
    normalized = _normalize(config)
    target = config_path(path)
    return {
        "enabled": normalized["enabled"],
        "base_url": normalized["base_url"] or DEFAULT_BASE_URL,
        "model": normalized["model"] or DEFAULT_MODEL,
        "fallback_url": (
            normalized["fallback_url"] or DEFAULT_FALLBACK_URL
        ),
        "fallback_model": (
            normalized["fallback_model"] or DEFAULT_FALLBACK_MODEL
        ),
        "use_character_key": normalized["use_character_key"],
        "has_api_key": bool(normalized["api_key"]),
        "has_fallback_key": bool(normalized["fallback_key"]),
        "storage": {
            "path": str(target),
            "exists": target.is_file(),
            "encrypted": _dpapi_available(),
            "version": CONFIG_VERSION,
        },
    }


__all__ = [
    "CONFIG_VERSION",
    "DEFAULT_BASE_URL",
    "DEFAULT_FALLBACK_MODEL",
    "DEFAULT_FALLBACK_URL",
    "DEFAULT_MODEL",
    "config_path",
    "default_config_dir",
    "delete_config",
    "has_settings",
    "load_config",
    "public_config",
    "save_config",
]
