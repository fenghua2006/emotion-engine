"""薄 LLM 客户端：只负责把 prompt 发给兼容 OpenAI 的接口。

这一层不读取 ``EmotionEngine``，也不决定说什么；失败时返回 ``(None, None)``，
由调用方回退到本地模板。把网络细节放在这里，``engine.respond_llm()``
只保留编排与记忆写入。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import List, Optional, Tuple

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
# deepseek-flash 是当前支持 image_url 输入的视觉模型；
# deepseek-chat / deepseek-v4-pro 仍然是纯文本。
DEFAULT_VISION_MODEL = "deepseek-flash"


def _backends(api_key: Optional[str], base_url: str, model: str,
              fallback_key: Optional[str], fallback_url: str,
              fallback_model: str) -> List[Tuple[str, str, str, str]]:
    backends = [
        (
            api_key or os.environ.get("DEEPSEEK_API_KEY", ""),
            base_url,
            model,
            "DeepSeek",
        ),
    ]
    if fallback_key:
        backends.append((fallback_key, fallback_url, fallback_model, "Kimi"))
    return backends


def call_llm(prompt: str, *,
             api_key: Optional[str] = None,
             base_url: str = DEFAULT_BASE_URL,
             model: str = DEFAULT_MODEL,
             fallback_key: Optional[str] = None,
             fallback_url: str = "https://api.moonshot.cn/v1",
             fallback_model: str = "moonshot-v1-8k",
             timeout: float = 15.0,
             max_tokens: int = 200,
             temperature: float = 0.7) -> Tuple[Optional[str], Optional[str]]:
    """按主 API → fallback API 的顺序尝试；返回 (文本, backend 标签)。

    任一后端成功即返回；全部失败或没有 key 时返回 ``(None, None)``。
    异常被吞掉是刻意的——引擎永远不能因为网络问题而中断。
    """
    for key, url, mdl, tag in _backends(
        api_key, base_url, model, fallback_key, fallback_url, fallback_model,
    ):
        if not key:
            continue
        try:
            data = json.dumps({
                "model": mdl,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "temperature": temperature,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{url}/chat/completions",
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {key}",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                text = body["choices"][0]["message"]["content"].strip()
                if text:
                    return text, tag
        except Exception:
            continue
    return None, None


def call_vision(image_data_url: str, *,
                prompt: str,
                api_key: Optional[str] = None,
                base_url: str = DEFAULT_BASE_URL,
                model: str = DEFAULT_VISION_MODEL,
                timeout: float = 45.0,
                max_tokens: int = 800,
                temperature: float = 0.2,
                attempts: int = 2) -> Tuple[Optional[str], Optional[str]]:
    """把一张 base64 data URL 交给视觉模型，返回 (描述, backend 标签)。

    视觉调用只走主 API；失败时返回 ``(None, None)``，bridge 会退回
    ``[图片]``。Key 和图片都不会写进日志。视觉模型偶尔会返回空
    content（推理 token 占满），所以默认重试一次。
    """
    key = (api_key or os.environ.get("DEEPSEEK_API_KEY", "")).strip()
    if not key or not image_data_url:
        return None, None

    payload = {
        "model": model or DEFAULT_VISION_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": image_data_url},
                },
            ],
        }],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    for _attempt in range(max(1, attempts)):
        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url.rstrip('/')}/chat/completions",
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {key}",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            content = body["choices"][0]["message"].get("content")
            if isinstance(content, list):
                text = "".join(
                    str(part.get("text") or "")
                    for part in content
                    if isinstance(part, dict)
                )
            else:
                text = str(content or "")
            text = text.strip()
            if text:
                return text, "DeepSeek-Vision"
        except Exception:
            continue
    return None, None
