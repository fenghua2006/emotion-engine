#!/usr/bin/env python3
"""OneBot v11 -> Emotion Engine bridge.

用途
----
把 NapCatQQ / LLOneBot 上报的 QQ 消息转给本地情绪引擎，再把角色的台词
发回 QQ。只依赖 Python 标准库。

拓扑
----
QQ <-> NapCat
        |  HTTP Server :3000   （bridge 调用 send_*_msg）
        |  HTTP Client :9021   （NapCat 把事件 POST 给 bridge）
        v
      bridge.py  ->  Emotion Engine :9020

群聊使用多角色场景（/api/scene/turn），私聊使用单角色（/api/event）。
群聊默认只在被 @ 时回应，避免在陌生群里刷屏。

环境变量
--------
EMOTION_ENGINE_URL   默认 http://127.0.0.1:9020
ONEBOT_API_URL       默认 http://127.0.0.1:3000
ONEBOT_TOKEN         OneBot HTTP Server/Client 的 token
BRIDGE_PORT          默认 9021
QQ_GROUP_TRIGGER     at（默认）| prefix | all
QQ_GROUP_PREFIX      默认 小情绪
QQ_SCENE_ACTORS      默认 furina,kokomi,columbina
QQ_REPLY_DELAY       多角色回复间隔秒数，默认 0.6
DEEPSEEK_API_KEY     可选；设置后群聊会启用 LLM 台词
DEEPSEEK_BASE_URL    默认 https://api.deepseek.com/v1
DEEPSEEK_MODEL       默认 deepseek-chat
QQ_DRY_RUN           1 时只打印要发送的内容，不真正调用 OneBot
QQ_STICKERS          1 时按情绪附带本地表情包图片（默认关闭）
QQ_STICKER_DIR       表情包根目录，默认 bridge/stickers
QQ_STICKER_RATE      每条回复附表情的概率，默认 0.35
QQ_STICKER_MIN_DOMINANT 主导情绪低于该值不发表情，默认 0.45
QQ_SPLIT_REPLY       1 时把回复拆成多条短消息（默认开）
QQ_SPLIT_GROUP       1 时群聊也拆条（默认关，避免三个角色刷屏）
QQ_MAX_CHUNKS        单条回复最多拆几段，默认 3
QQ_CHUNK_DELAY       段与段之间等待秒数，默认 0.45
QQ_VISION            1 时用视觉模型识别收到的图片 / 表情包（默认开）
DEEPSEEK_VISION_MODEL 视觉模型，默认 deepseek-flash
QQ_VISION_MAX_BYTES  单张图片最大字节数，默认 8 MiB
QQ_VISION_MAX_IMAGES 每条消息最多识别几张图，默认 2
QQ_VISION_TIMEOUT    单次视觉调用超时秒数，默认 45
QQ_PROACTIVE         1 时开启私聊主动联系（默认关）
QQ_PROACTIVE_TARGET  主动消息接收者 QQ 号（开启时必填）
QQ_PROACTIVE_INTERVAL 检查间隔秒数，默认 60
QQ_PROACTIVE_MIN_SILENCE 最小静默秒数，默认 600
QQ_PROACTIVE_THRESHOLD 主动意愿阈值，默认 0.30
QQ_PROACTIVE_COOLDOWN 两次主动联系的冷却秒数，默认 1800
QQ_PROACTIVE_MAX_PER_DAY 每日主动上限，默认 2
QQ_PROACTIVE_QUIET_START / QQ_PROACTIVE_QUIET_END 安静时段，默认 23 / 7
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import queue
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Windows 控制台默认 GBK，中文台词会直接抛 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ENGINE = os.getenv("EMOTION_ENGINE_URL", "http://127.0.0.1:9020").rstrip("/")
ONEBOT = os.getenv("ONEBOT_API_URL", "http://127.0.0.1:3000").rstrip("/")
ONEBOT_TOKEN = os.getenv("ONEBOT_TOKEN", "").strip()
BRIDGE_PORT = int(os.getenv("BRIDGE_PORT", "9021"))
GROUP_TRIGGER = os.getenv("QQ_GROUP_TRIGGER", "at").strip().lower()
GROUP_PREFIX = os.getenv("QQ_GROUP_PREFIX", "小情绪").strip()
SCENE_ACTORS = [
    part.strip()
    for part in os.getenv(
        "QQ_SCENE_ACTORS", "furina,kokomi,columbina",
    ).split(",")
    if part.strip()
] or ["furina", "kokomi", "columbina"]
REPLY_DELAY = float(os.getenv("QQ_REPLY_DELAY", "0.6"))
DRY_RUN = os.getenv("QQ_DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")
DEEPSEEK_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_BASE_URL = os.getenv(
    "DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1",
).rstrip("/")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip()

MAX_TEXT = 1000
SEEN_LIMIT = 2000
QUEUE_LIMIT = 100

BRIDGE_DIR = Path(__file__).resolve().parent
STICKER_ENABLED = os.getenv("QQ_STICKERS", "").strip().lower() in (
    "1", "true", "yes", "on",
)
STICKER_DIR = Path(
    os.getenv("QQ_STICKER_DIR", str(BRIDGE_DIR / "stickers")),
).expanduser().resolve()


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


STICKER_RATE = max(0.0, min(1.0, _env_float("QQ_STICKER_RATE", 0.35)))
STICKER_MIN_DOMINANT = max(
    0.0, min(1.0, _env_float("QQ_STICKER_MIN_DOMINANT", 0.45)),
)
STICKER_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

SPLIT_REPLY = os.getenv("QQ_SPLIT_REPLY", "1").strip().lower() in (
    "1", "true", "yes", "on",
)
SPLIT_GROUP = os.getenv("QQ_SPLIT_GROUP", "").strip().lower() in (
    "1", "true", "yes", "on",
)
MAX_CHUNKS = max(1, int(_env_float("QQ_MAX_CHUNKS", 3)))
CHUNK_DELAY = max(0.0, _env_float("QQ_CHUNK_DELAY", 0.45))

VISION_ENABLED = os.getenv("QQ_VISION", "1").strip().lower() in (
    "1", "true", "yes", "on",
)
VISION_MODEL = os.getenv(
    "DEEPSEEK_VISION_MODEL", "deepseek-flash",
).strip() or "deepseek-flash"
VISION_MAX_BYTES = max(
    1024, int(_env_float("QQ_VISION_MAX_BYTES", 8 * 1024 * 1024)),
)
VISION_MAX_IMAGES = max(
    0, int(_env_float("QQ_VISION_MAX_IMAGES", 2)),
)
VISION_TIMEOUT = max(5.0, _env_float("QQ_VISION_TIMEOUT", 45.0))
VISION_PROMPT_IMAGE = (
    "描述这张图片：主体、画面文字、整体气氛。只描述可见内容，"
    "不要猜人物身份或来源。用中文，80 字以内。"
)
VISION_PROMPT_STICKER = (
    "这是 QQ 聊天里的表情包 / 贴图。描述画面内容、上面的文字，"
    "以及它表达的情绪或梗；不要猜人物身份。用中文，60 字以内。"
)
_IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"GIF87a", "image/gif", ".gif"),
    (b"GIF89a", "image/gif", ".gif"),
)

PROACTIVE_ENABLED = os.getenv("QQ_PROACTIVE", "").strip().lower() in (
    "1", "true", "yes", "on",
)
PROACTIVE_TARGET = os.getenv("QQ_PROACTIVE_TARGET", "").strip()
PROACTIVE_INTERVAL = max(
    10.0, min(3600.0, _env_float("QQ_PROACTIVE_INTERVAL", 60.0)),
)
PROACTIVE_CONFIG = {
    "min_silence_seconds": max(
        0.0, _env_float("QQ_PROACTIVE_MIN_SILENCE", 600.0),
    ),
    "silence_window_seconds": max(
        60.0, _env_float("QQ_PROACTIVE_SILENCE_WINDOW", 10800.0),
    ),
    "cooldown_seconds": max(
        0.0, _env_float("QQ_PROACTIVE_COOLDOWN", 1800.0),
    ),
    "max_per_day": max(
        0, min(20, int(_env_float("QQ_PROACTIVE_MAX_PER_DAY", 2))),
    ),
    "max_unanswered": max(
        0, min(10, int(_env_float("QQ_PROACTIVE_MAX_UNANSWERED", 2))),
    ),
    "quiet_start_hour": 23,
    "quiet_end_hour": 7,
    "threshold": max(
        0.0, min(1.0, _env_float("QQ_PROACTIVE_THRESHOLD", 0.30)),
    ),
}
_proactive_last_status = ""


_seen: "OrderedDict[str, float]" = OrderedDict()
_seen_lock = threading.Lock()
_jobs: "queue.Queue[dict]" = queue.Queue(maxsize=QUEUE_LIMIT)


def log(message: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def remember_message(message_id) -> bool:
    """返回 True 表示这条消息第一次见到；False 表示重复。"""
    key = str(message_id or "").strip()
    if not key:
        return True
    with _seen_lock:
        if key in _seen:
            return False
        _seen[key] = time.time()
        while len(_seen) > SEEN_LIMIT:
            _seen.popitem(last=False)
    return True


def post_json(url: str, payload: dict, *, token: str = "",
              timeout: float = 120.0) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else {}


def onebot_api(action: str, payload: dict) -> dict:
    if DRY_RUN:
        log(f"[dry-run] {action}: {json.dumps(payload, ensure_ascii=False)}")
        return {"status": "ok", "retcode": 0, "data": None}
    result = post_json(f"{ONEBOT}/{action}", payload, token=ONEBOT_TOKEN)
    if result.get("retcode") not in (0, None):
        raise RuntimeError(f"OneBot {action} failed: {result}")
    return result


def clean_reply(text: str) -> str:
    """去掉结尾句号——QQ 上连发短句比一句完整陈述更像真人。"""
    value = str(text or "").strip()
    while value.endswith("。"):
        value = value[:-1].rstrip()
    return value


def split_reply(text: str, max_chunks: int = None) -> list:
    """把一段回复拆成多条短消息。

    先按句号 / 换行拆句（句号丢弃），再按逗号拆成短句；
    超过 max_chunks 时把尾部合并，避免一次刷太多条。
    """
    value = clean_reply(text)
    if not value:
        return []
    limit = max(1, int(max_chunks or MAX_CHUNKS))
    clauses = []
    for sentence in re.findall(r"[^。！？!?\n]+[。！？!?]?", value):
        sentence = clean_reply(sentence)
        for part in re.split(r"[，,]", sentence):
            part = clean_reply(part)
            if part and any(
                char.isalnum() or "一" <= char <= "鿿"
                for char in part
            ):
                clauses.append(part)
    if not clauses:
        return []
    if len(clauses) > limit:
        clauses = clauses[:limit - 1] + ["，".join(clauses[limit - 1:])]
    return clauses


def reply_chunks(text: str, *, group: bool = False) -> list:
    if group and not SPLIT_GROUP:
        value = clean_reply(text)
        return [value] if value else []
    if not group and not SPLIT_REPLY:
        value = clean_reply(text)
        return [value] if value else []
    return split_reply(text, MAX_CHUNKS)


def _sticker_manifest(character_id: str) -> dict:
    """读取 <sticker_dir>/<character>/manifest.json。

    结构：{情绪名或 "default": ["文件名", ...]}。
    缺失或损坏时返回空字典，不影响正常聊天。
    """
    root = STICKER_DIR.resolve()
    base = (root / character_id).resolve()
    try:
        base.relative_to(root)
    except ValueError:
        return {}
    path = base / "manifest.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    cleaned = {}
    for key, value in data.items():
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            continue
        names = [item for item in value if isinstance(item, str) and item.strip()]
        if names:
            cleaned[str(key).strip().lower()] = names
    return cleaned


def _sticker_file(character_id: str, name: str):
    """把 manifest 里的文件名解析成安全路径；越界或格式不对时返回 None。"""
    root = STICKER_DIR.resolve()
    base = (root / character_id).resolve()
    try:
        base.relative_to(root)
    except ValueError:
        return None
    candidate = (base / name).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    if candidate.suffix.lower() not in STICKER_EXTS:
        return None
    return candidate if candidate.is_file() else None


def pick_sticker(character_id: str, dominant: str,
                 dominant_value: float, rng=None):
    """按主导情绪选一张本地表情；关闭、概率未命中或没有素材时返回 None。"""
    if not STICKER_ENABLED or STICKER_RATE <= 0:
        return None
    try:
        value = float(dominant_value or 0.0)
    except (TypeError, ValueError):
        value = 0.0
    if value < STICKER_MIN_DOMINANT:
        return None
    rng = rng or random
    if rng.random() > STICKER_RATE:
        return None
    manifest = _sticker_manifest(character_id)
    # 私聊给出 joy_dominant，群聊和示例清单使用 joy。优先保留自定义完整键。
    key = str(dominant or "").strip().lower()
    names = manifest.get(key) or manifest.get(key.removesuffix("_dominant"))
    if not names:
        names = manifest.get("default")
    if not names:
        return None
    return _sticker_file(character_id, rng.choice(names))


def _message_segments(text: str, sticker=None) -> list:
    segments = []
    text = str(text or "").strip()
    if text:
        segments.append({"type": "text", "data": {"text": text[:MAX_TEXT]}})
    if sticker is not None:
        segments.append({
            "type": "image",
            "data": {"file": Path(sticker).resolve().as_uri()},
        })
    return segments


def _send_chunks(action: str, id_key: str, target_id, chunks: list,
                 sticker=None) -> None:
    for index, chunk in enumerate(chunks):
        if index:
            time.sleep(CHUNK_DELAY)
        segments = _message_segments(
            chunk, sticker if index == len(chunks) - 1 else None,
        )
        if segments:
            onebot_api(action, {
                id_key: int(target_id),
                "message": segments,
            })


def send_group(group_id, text: str, sticker=None) -> None:
    chunks = reply_chunks(text, group=True)
    if chunks:
        _send_chunks("send_group_msg", "group_id", group_id, chunks, sticker)


def send_private(user_id, text: str, sticker=None) -> None:
    chunks = reply_chunks(text, group=False)
    if chunks:
        _send_chunks("send_private_msg", "user_id", user_id, chunks, sticker)


def _proactive_payload() -> dict:
    return {
        "action": "send",
        "config": dict(PROACTIVE_CONFIG),
    }


def handle_proactive() -> None:
    """向引擎询问一次私聊主动联系；到点才真正发 QQ 消息。"""
    global _proactive_last_status
    if not PROACTIVE_ENABLED:
        return
    target = PROACTIVE_TARGET
    if not target:
        if _proactive_last_status != "missing_target":
            log("[proactive] QQ_PROACTIVE_TARGET 未设置，跳过")
            _proactive_last_status = "missing_target"
        return
    if not target.isdigit():
        if _proactive_last_status != "bad_target":
            log("[proactive] QQ_PROACTIVE_TARGET 必须是 QQ 号")
            _proactive_last_status = "bad_target"
        return
    try:
        result = post_json(
            f"{ENGINE}/api/proactive",
            _proactive_payload(),
            timeout=20.0,
        )
    except Exception as exc:
        log(f"[proactive] request failed: {type(exc).__name__}")
        return
    if not result.get("ok"):
        log(f"[proactive] engine error: {result.get('error') or 'unknown'}")
        return
    if result.get("sent"):
        text = str(result.get("text") or "").strip()
        if not text:
            log("[proactive] engine returned empty text")
            return
        candidate = result.get("candidate") or {}
        log(
            f"[proactive] send to {target}: {text!r} "
            f"(urgency={candidate.get('urgency', 0):.3f})"
        )
        send_private(target, text)
        _proactive_last_status = "sent"
        return

    chosen = result.get("chosen") or {}
    reason = (
        result.get("reason")
        or chosen.get("blocked_reason")
        or "not_eligible"
    )
    if reason != _proactive_last_status:
        urgency = float(chosen.get("urgency") or 0.0)
        log(f"[proactive] wait: {reason} (urgency={urgency:.3f})")
        _proactive_last_status = reason


def proactive_loop() -> None:
    """定时把一次主动检查放进单线程队列，避免和消息处理并发。"""
    if not PROACTIVE_ENABLED:
        return
    if not PROACTIVE_TARGET:
        log("[proactive] 已开启，但缺少 QQ_PROACTIVE_TARGET")
        return
    time.sleep(min(10.0, PROACTIVE_INTERVAL))
    while True:
        try:
            _jobs.put_nowait({"__proactive": True})
        except queue.Full:
            log("[proactive] queue full, skip this check")
        time.sleep(PROACTIVE_INTERVAL)


def scene_config(group_id) -> dict:
    config = {
        "world_id": f"qqgroup_{group_id}",
        "actors": [
            {"id": chr(65 + index), "character": character}
            for index, character in enumerate(SCENE_ACTORS)
        ],
    }
    if DEEPSEEK_KEY:
        config["llm"] = {
            "enabled": True,
            "api_key": DEEPSEEK_KEY,
            "base_url": DEEPSEEK_BASE_URL,
            "model": DEEPSEEK_MODEL,
        }
    return config


def _image_mime(raw: bytes):
    """按文件内容判断图片格式；不信文件名 / Content-Type。"""
    for magic, mime, suffix in _IMAGE_MAGIC:
        if raw.startswith(magic):
            return mime, suffix
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return None, None


def _read_image_ref(ref: str) -> bytes:
    """读取 OneBot image 的本地路径 / http URL / base64://。"""
    ref = str(ref or "").strip()
    if not ref:
        return b""
    if ref.startswith("base64://"):
        if len(ref) > VISION_MAX_BYTES * 2:
            return b""
        try:
            return base64.b64decode(ref[9:], validate=False)[:VISION_MAX_BYTES + 1]
        except Exception:
            return b""
    if len(ref) > 20000:
        return b""
    if ref.startswith(("http://", "https://")):
        try:
            request = urllib.request.Request(
                ref, headers={"User-Agent": "EmotionQQBridge/0.1"},
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read(VISION_MAX_BYTES + 1)
        except Exception:
            return b""
    if ref.startswith("file://"):
        try:
            from urllib.request import url2pathname
            ref = url2pathname(ref[7:])
        except Exception:
            return b""
    path = Path(ref).expanduser()
    if not path.is_file():
        return b""
    try:
        with path.open("rb") as handle:
            return handle.read(VISION_MAX_BYTES + 1)
    except OSError:
        return b""


def _image_data_url(segment) -> str:
    """把 OneBot image 段转成视觉 API 可用的 data URL。"""
    data = segment.get("data") if isinstance(segment, dict) else None
    if not isinstance(data, dict):
        return ""
    for key in ("url", "file", "path"):
        ref = str(data.get(key) or "").strip()
        if not ref:
            continue
        if ref.startswith("data:image/"):
            return ref if len(ref) <= VISION_MAX_BYTES * 2 else ""
        raw = _read_image_ref(ref)
        if not raw:
            continue
        if len(raw) > VISION_MAX_BYTES:
            log(f"[vision] image too large (> {VISION_MAX_BYTES} bytes)")
            return ""
        mime, _ = _image_mime(raw)
        if not mime:
            log("[vision] unsupported image format")
            return ""
        return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
    return ""


def _is_sticker(segment) -> bool:
    if isinstance(segment, dict) and segment.get("type") == "mface":
        return True
    data = segment.get("data") if isinstance(segment, dict) else None
    if not isinstance(data, dict):
        return False
    sub_type = str(data.get("sub_type") or "").strip().lower()
    if sub_type in ("1", "sticker", "emoji"):
        return True
    summary = str(data.get("summary") or "")
    return any(word in summary for word in ("表情", "动画", "emoji"))


def _describe_image(segment) -> str:
    """调用本地引擎 /api/vision；失败返回空串，由调用方退回占位符。"""
    if not VISION_ENABLED:
        return ""
    image = _image_data_url(segment)
    if not image:
        return ""
    payload = {
        "image": image,
        "prompt": (
            VISION_PROMPT_STICKER if _is_sticker(segment)
            else VISION_PROMPT_IMAGE
        ),
        "vision_model": VISION_MODEL,
    }
    if DEEPSEEK_KEY:
        payload["api_key"] = DEEPSEEK_KEY
        payload["base_url"] = DEEPSEEK_BASE_URL
    try:
        result = post_json(
            f"{ENGINE}/api/vision", payload, timeout=VISION_TIMEOUT,
        )
    except Exception as exc:
        log(f"[vision] request failed: {type(exc).__name__}")
        return ""
    if not result.get("ok"):
        log(f"[vision] {result.get('error') or 'failed'}")
        return ""
    return str(result.get("description") or "").strip()


def _with_image_descriptions(text: str, images: list) -> str:
    """把图片替换成“看到什么”的文本，交给情绪引擎判断。"""
    if not images or not VISION_ENABLED or VISION_MAX_IMAGES <= 0:
        return text
    notes = []
    for segment in images[:VISION_MAX_IMAGES]:
        label = "表情包" if _is_sticker(segment) else "图片"
        description = _describe_image(segment)
        if description:
            notes.append(f"[{label}：{description}]")
            log(f"[vision] {label}: {description[:80]!r}")
        else:
            notes.append(f"[{label}]")
    extra = len(images) - VISION_MAX_IMAGES
    if extra > 0:
        notes.append(f"[另有 {extra} 张图片]")
    value = re.sub(
        r"\[图片\]|\[表情包(?::[^\]]*)?\]", "", text,
    ).strip()
    return " ".join(part for part in (value, *notes) if part).strip()


def handle_private(event: dict) -> None:
    text, _, images = extract_message(
        event.get("message"), event.get("self_id"),
    )
    text = _with_image_descriptions(text, images)
    if not text:
        return
    user_id = event.get("user_id")
    if not user_id:
        return
    payload = {"text": text}
    if DEEPSEEK_KEY:
        payload.update({
            "api_key": DEEPSEEK_KEY,
            "base_url": DEEPSEEK_BASE_URL,
            "model": DEEPSEEK_MODEL,
        })
    result = post_json(f"{ENGINE}/api/event", payload)
    utterance = str(result.get("utterance") or "").strip()
    state = result.get("state") or {}
    sticker = pick_sticker(
        str(state.get("character_id") or ""),
        str(state.get("dominant") or ""),
        state.get("dominant_value") or 0.0,
    )
    parts = reply_chunks(utterance, group=False)
    log(f"private {user_id}: {text!r} -> {utterance!r}"
        + (f" ({len(parts)} parts)" if len(parts) > 1 else "")
        + (f" + sticker {sticker.name}" if sticker else ""))
    send_private(user_id, utterance, sticker)


def handle_group(event: dict) -> None:
    text, mentioned, images = extract_message(
        event.get("message"), event.get("self_id"), with_mention=True,
    )
    if not text:
        return

    triggered = False
    if GROUP_TRIGGER == "all":
        triggered = True
    elif GROUP_TRIGGER == "prefix" and GROUP_PREFIX and text.startswith(GROUP_PREFIX):
        triggered = True
        text = text[len(GROUP_PREFIX):].strip()
    elif mentioned:
        triggered = True
    if not triggered:
        return

    group_id = event.get("group_id")
    if not group_id:
        return

    text = _with_image_descriptions(text, images)
    result = post_json(f"{ENGINE}/api/scene/turn", {
        "text": text,
        "speaker_id": "user",
        "config": scene_config(group_id),
    })
    actors = result.get("actors") or {}
    log(f"group {group_id}: {text!r} -> {len(actors)} actor(s)")
    for index, (actor_id, actor) in enumerate(actors.items()):
        utterance = str(actor.get("utterance") or "").strip()
        if not utterance:
            continue
        name = str(actor.get("name") or actor_id)
        dominant = str(actor.get("dominant") or "")
        dominant_value = (actor.get("state") or {}).get(dominant.removesuffix("_dominant"), 0.0)
        sticker = pick_sticker(
            str(actor.get("character_id") or ""),
            dominant,
            dominant_value,
        )
        parts = reply_chunks(utterance, group=True)
        log(f"  {actor_id} {name}: {utterance!r}"
            + (f" ({len(parts)} parts)" if len(parts) > 1 else "")
            + (f" + sticker {sticker.name}" if sticker else ""))
        if index:
            time.sleep(max(0.0, REPLY_DELAY))
        send_group(group_id, utterance, sticker)


_CQ_IMAGE_RE = re.compile(r"\[CQ:image,([^\]]*)\]")


def _cq_image_segment(params: str) -> dict:
    data = {}
    for item in str(params or "").split(","):
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        value = (
            value.replace("&#44;", ",")
            .replace("&#91;", "[")
            .replace("&#93;", "]")
            .replace("&amp;", "&")
        )
        data[key] = value
    return {"type": "image", "data": data}


def extract_message(message, self_id=None, *, with_mention: bool = False):
    """把 OneBot message 转成 (纯文本, 是否 @ 自己, 图片段列表)。"""
    mentioned = False
    images: list[dict] = []

    if isinstance(message, str):
        # 兼容 CQ 码格式。
        text = message
        marker = f"[CQ:at,qq={self_id}]"
        if marker in text:
            mentioned = True
            text = text.replace(marker, "")
        for match in _CQ_IMAGE_RE.finditer(text):
            images.append(_cq_image_segment(match.group(1)))
        text = _CQ_IMAGE_RE.sub("[图片]", text)
        return text.strip(), mentioned, images

    if not isinstance(message, list):
        return "", False, images

    parts: list[str] = []
    for segment in message:
        if not isinstance(segment, dict):
            continue
        kind = segment.get("type")
        data = segment.get("data") or {}
        if kind == "text":
            parts.append(str(data.get("text") or ""))
        elif kind == "at":
            qq = str(data.get("qq") or "")
            if qq and qq == str(self_id):
                mentioned = True
            elif qq:
                parts.append(f"@{qq}")
        elif kind in ("image", "mface"):
            has_media = kind == "image" or any(
                data.get(key) for key in ("url", "file", "path")
            )
            if has_media:
                images.append(segment)
            if kind == "mface":
                summary = str(data.get("summary") or "").strip()
                parts.append(
                    f"[表情包：{summary}]" if summary else "[表情包]"
                )
            else:
                parts.append("[图片]")
        elif kind == "face":
            parts.append("[表情]")
        elif kind == "reply":
            continue
        # 其它类型（语音、文件、卡片）不参与情绪判断。
    text = "".join(parts).strip()
    if with_mention:
        return text, mentioned, images
    return text, False, images


def extract_text(message, self_id=None, *, with_mention: bool = False):
    """兼容旧调用：只要文本，或用 ``with_mention`` 同时返回 @ 状态。"""
    text, mentioned, _ = extract_message(
        message, self_id, with_mention=with_mention,
    )
    return (text, mentioned) if with_mention else text


def handle_event(event: dict) -> None:
    if event.get("__proactive"):
        handle_proactive()
        return
    if event.get("post_type") != "message":
        return
    if str(event.get("user_id")) == str(event.get("self_id")):
        return
    if not remember_message(event.get("message_id")):
        return

    message_type = event.get("message_type")
    log(f"recv {message_type} user={event.get('user_id')} "
        f"group={event.get('group_id')} id={event.get('message_id')}")
    if message_type == "private":
        handle_private(event)
    elif message_type == "group":
        handle_group(event)


def worker() -> None:
    while True:
        event = _jobs.get()
        try:
            handle_event(event)
        except Exception as exc:  # 单条消息失败不应拖垮 bridge
            log(f"[error] {type(exc).__name__}: {exc}")
        finally:
            _jobs.task_done()


class BridgeHandler(BaseHTTPRequestHandler):
    server_version = "EmotionQQBridge/0.1"
    # 每个 OneBot 事件一个短连接即可；HTTP/1.0 避免客户端断开时的
    # keep-alive 复位噪音。
    protocol_version = "HTTP/1.0"

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _read_body(self) -> bytes:
        """读取请求体；NapCat 的 HTTP Client 使用 chunked 编码。"""
        encoding = self.headers.get("Transfer-Encoding", "").lower()
        if "chunked" in encoding:
            chunks: list[bytes] = []
            total = 0
            while True:
                line = self.rfile.readline(65536).strip()
                if not line:
                    break
                try:
                    size = int(line.split(b";", 1)[0], 16)
                except ValueError:
                    break
                if size <= 0:
                    # 吃掉 trailer 和结束空行。
                    while True:
                        trailer = self.rfile.readline(65536)
                        if trailer in (b"\r\n", b"\n", b""):
                            break
                    break
                if total + size > 1024 * 1024:
                    raise ValueError("event body too large")
                chunks.append(self.rfile.read(size))
                total += size
                self.rfile.read(2)  # chunk 后面的 CRLF
            return b"".join(chunks)

        length = int(self.headers.get("Content-Length", 0) or 0)
        if length <= 0:
            return b""
        if length > 1024 * 1024:
            raise ValueError("event body too large")
        return self.rfile.read(length)

    def _authorized(self, raw: bytes) -> bool:
        if not ONEBOT_TOKEN:
            return True
        header = self.headers.get("Authorization", "")
        if header == f"Bearer {ONEBOT_TOKEN}":
            return True
        # NapCat 的 HTTP Client 用 HMAC-SHA1：
        # x-signature: sha1=HMAC-SHA1(key=token, msg=raw_body)
        signature = self.headers.get("X-Signature", "")
        if signature.startswith("sha1="):
            expected = hmac.new(
                ONEBOT_TOKEN.encode("utf-8"), raw, hashlib.sha1,
            ).hexdigest()
            if hmac.compare_digest(signature, f"sha1={expected}"):
                return True
        from urllib.parse import parse_qs, urlparse
        query = parse_qs(urlparse(self.path).query)
        return ONEBOT_TOKEN in query.get("access_token", [])

    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/health", "/healthz"):
            self._send_json({
                "ok": True,
                "engine": ENGINE,
                "onebot": ONEBOT,
                "dry_run": DRY_RUN,
                "group_trigger": GROUP_TRIGGER,
                "queue": _jobs.qsize(),
            })
            return
        self.send_error(404)

    def do_POST(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path != "/onebot":
            self.send_error(404)
            return
        try:
            raw = self._read_body()
        except Exception as exc:
            log(f"[warn] cannot read event body: {exc}")
            raw = b""
        if not self._authorized(raw):
            log(f"[warn] unauthorized event ({len(raw)} bytes) from "
                f"{self.client_address[0]}")
            self._send_json({"error": "unauthorized"}, 401)
            return
        try:
            text = raw.decode("utf-8", errors="replace")
            event = json.loads(text) if text.strip() else {}
            if not isinstance(event, dict):
                raise ValueError("event must be an object")
        except Exception as exc:
            self._send_json({"error": f"invalid event: {exc}"}, 400)
            return

        # 立即确认，真正的处理放到单线程队列里串行执行。
        try:
            _jobs.put_nowait(event)
        except queue.Full:
            log("[warn] queue full, dropping event")
        self.send_response(204)
        self.end_headers()


def main() -> None:
    threading.Thread(target=worker, daemon=True, name="bridge-worker").start()
    if PROACTIVE_ENABLED:
        threading.Thread(
            target=proactive_loop, daemon=True, name="bridge-proactive",
        ).start()
    server = ThreadingHTTPServer(("127.0.0.1", BRIDGE_PORT), BridgeHandler)
    log(f"QQ bridge listening on http://127.0.0.1:{BRIDGE_PORT}/onebot")
    log(f"engine={ENGINE} onebot={ONEBOT} dry_run={DRY_RUN} "
        f"trigger={GROUP_TRIGGER} actors={','.join(SCENE_ACTORS)}")
    if PROACTIVE_ENABLED:
        log(
            "proactive=on target="
            f"{PROACTIVE_TARGET or '(missing)'} "
            f"interval={PROACTIVE_INTERVAL:g}s "
            f"min_silence={PROACTIVE_CONFIG['min_silence_seconds']:g}s "
            f"threshold={PROACTIVE_CONFIG['threshold']:.2f}"
        )
    if not DEEPSEEK_KEY:
        log("DEEPSEEK_API_KEY 未设置：使用本地模板台词。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("bridge stopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
