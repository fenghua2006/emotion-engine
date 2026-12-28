"""游戏接口 v1。每次调用只处理一个 NPC、一个事件，游戏持有完整快照。"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, replace

from core import APPRAISAL_LIMITS, Appraisal, Channel, EmotionalState, Personality
from engine import EmotionEngine, MemoryStore, SensitizationPattern, SensitizationStore
from expression import _action_tendency, _dominant_channel, _expression_params
from jev import JEV
from tolerance import ToleranceState, VALID_ZONES

VERSION = 1
# 与 L1 参考线同样的 10 分钟步长。空闲时不按帧累加交互和信任。
IDLE_SECONDS = 600

# 基础游戏事件。顺序为相关度、效价、预期、应对、他人归因、社会评价。
_EVENTS = {
    "gift":     Appraisal(0.80,  0.75, 0.55, 0.80, 1.00,  0.70),
    "praise":   Appraisal(0.70,  0.60, 0.65, 0.75, 0.95,  0.90),
    "help":     Appraisal(0.90,  0.85, 0.55, 0.90, 0.90,  0.65),
    "insult":   Appraisal(0.85, -0.50, 0.60, 0.55, 1.00, -0.95),
    "betrayal": Appraisal(1.00, -0.95, 0.30, 0.30, 1.00, -0.85),
    "apology":  Appraisal(0.65,  0.45, 0.70, 0.75, 0.90,  0.60),
    "loss":     Appraisal(1.00, -0.85, 0.60, 0.10, 0.40,  0.00),
    "mistake":  Appraisal(0.90, -0.70, 0.65, 0.90, 0.00, -0.20),
}
EVENTS = (*_EVENTS, "idle", "away", "state")
_INITIAL_KEYS = {"personality", "trust", "love"}
_KEYS = _INITIAL_KEYS | {
    "event", "appraisal", "text", "snapshot", "elapsed_seconds", "intensity",
    "boundary_violation",
}
_SCARS = {"social_hurt", "self_blame", "criticism", "cold_shoulder"}
_CHANNELS = {ch.value for ch in Channel}
_TRAITS = set(asdict(Personality()))
# 关闭缓存，避免在服务进程中留下游戏对话。
_TEXT = JEV(use_llm=False, cache_size=0)


def _number(value, name, low=0, high=1):
    if (type(value) not in (int, float) or not low <= value <= high
            or not math.isfinite(value)):
        raise ValueError(f"{name} must be a number in [{low}, {high}]")
    return float(value)


def _personality(values):
    if not isinstance(values, dict) or not values.keys() <= _TRAITS:
        raise ValueError("personality requires OCEAN fields")
    return Personality(**{k: _number(v, k) for k, v in values.items()})


def _new(data):
    p = _personality(data.get("personality", {}))
    raw = {ch.value: max(0.0, v) for ch, v in p.baseline().items()}
    for key, limit in (("trust", 1), ("love", 2)):
        if key in data:
            raw[key] = _number(data[key], key, 0, limit)
    return EmotionEngine(EmotionalState(**raw, _last_update=0.0), p,
                         MemoryStore(), SensitizationStore(), _last_saga=0.0)


def _snapshot(engine, pending_seconds):
    # 只带下一次计算所需的状态，不含对话、SQLite、LLM 或 Python 对象。
    # 保留负荷的完整精度，避免显示用的四舍五入改变下一次滞回判定。
    tol = engine.tolerance.to_dict()
    tol["load"] = engine.tolerance.load
    data = {
        "version": VERSION, "time": engine.state._last_update,
        "pending_seconds": pending_seconds,
        "personality": asdict(engine.personality), "raw": engine.state.to_dict(),
        "atmosphere": engine.atmosphere, "shocks": engine._recent_shocks,
        "tolerance": tol,
        "scars": {k: asdict(v) for k, v in engine.scars.patterns.items()},
    }
    return json.dumps(data, allow_nan=False, separators=(",", ":"))


def _restore(encoded):
    if not isinstance(encoded, str) or len(encoded) > 16384:
        raise ValueError("snapshot must be a v1 string of at most 16384 characters")
    try:
        data = json.loads(encoded)
        # json.loads 允许非标准的 NaN 和 Infinity，快照不能包含这些值。
        json.dumps(data, allow_nan=False)
        pending = _number(data["pending_seconds"], "pending_seconds", 0, IDLE_SECONDS)
        if pending >= IDLE_SECONDS:
            raise ValueError
        if type(data["version"]) is not int or data["version"] != VERSION:
            raise ValueError
        if set(data["personality"]) != _TRAITS or set(data["raw"]) != _CHANNELS:
            raise ValueError
        p = _personality(data["personality"])
        raw = {k: _number(v, k, 0, {"trust": 1, "love": 2}.get(k, 1e9))
               for k, v in data["raw"].items()}
        clock = _number(data["time"], "time", 0, 1e12)
        shocks = data["shocks"]
        if not isinstance(shocks, list) or len(shocks) > 5:
            raise ValueError
        tol = data["tolerance"]
        if (tol["zone"] not in VALID_ZONES or tol["capacity_model"] != "multi"
                or tol["pending_zone"] not in (*VALID_ZONES, None)
                or type(tol["pending_ticks"]) is not int or tol["pending_ticks"] not in (0, 1)):
            raise ValueError
        _number(tol["load"], "load", 0, 3)
        scars = SensitizationStore()
        for tag, item in data["scars"].items():
            if tag not in _SCARS or item["tag"] != tag:
                raise ValueError
            for key in ("positive_counter", "trigger_count"):
                if type(item[key]) is not int or not 0 <= item[key] <= 10**12:
                    raise ValueError
            _number(item["threshold_shift"], "threshold_shift", 0, 0.6)
            _number(item["last_triggered"], "last_triggered", 0, clock)
            scars.patterns[tag] = SensitizationPattern(**item)
        return EmotionEngine(
            EmotionalState(**raw, _last_update=clock), p, MemoryStore(), scars,
            atmosphere=_number(data["atmosphere"], "atmosphere", -1, 1),
            _recent_shocks=[_number(v, "shock") for v in shocks],
            tolerance=ToleranceState.from_dict(tol), _last_saga=clock,
        ), pending
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        raise ValueError("invalid or incompatible NPC snapshot") from None


def _appraisal(data):
    if "text" in data:
        text = data["text"]
        if not isinstance(text, str) or not text.strip() or len(text) > 2048:
            raise ValueError("text requires 1 to 2048 characters")
        return _TEXT.analyze(text).appraisal
    if "appraisal" in data:
        values = data["appraisal"]
        if not isinstance(values, dict) or not values or not values.keys() <= APPRAISAL_LIMITS.keys():
            raise ValueError("expected one or more known appraisal fields")
        app = Appraisal(**{k: _number(v, k, *APPRAISAL_LIMITS[k]) for k, v in values.items()})
        if app.goal_relevance <= 0:
            raise ValueError("custom appraisal requires a positive goal_relevance")
        return app
    return _EVENTS.get(data["event"])


def step(payload: dict) -> dict:
    """提交一个事件，返回新的 JSON 兼容结果。相同请求可以安全重试。"""
    if not isinstance(payload, dict) or not payload.keys() <= _KEYS:
        raise ValueError("expected a game request with known fields")
    if len(payload.keys() & {"event", "appraisal", "text"}) != 1:
        raise ValueError("supply exactly one of event, appraisal, text")
    event = payload.get("event")
    if "event" in payload and event not in EVENTS:
        raise ValueError("event must be one of " + ", ".join(EVENTS))
    limit = 31536000 if event == "away" else 86400
    dt = _number(payload.get("elapsed_seconds", 0), "elapsed_seconds", 0, limit)
    strength = _number(payload.get("intensity", 1), "intensity")
    boundary = payload.get("boundary_violation", False)
    if type(boundary) is not bool:
        raise ValueError("boundary_violation must be boolean")
    if event in ("state", "idle", "away") and (boundary or strength != 1):
        raise ValueError("only interaction events accept intensity or boundary effects")
    if event == "state" and dt:
        raise ValueError("state is read-only")
    if event == "away" and dt < 60:
        raise ValueError("away requires at least 60 elapsed_seconds")
    if "snapshot" in payload:
        if payload.keys() & _INITIAL_KEYS:
            raise ValueError("personality, trust and love are for new NPCs only")
        engine, pending = _restore(payload["snapshot"])
    else:
        engine, pending = _new(payload), 0.0

    app = _appraisal(payload)
    pending = round(pending + dt, 9)
    if engine.state._last_update + pending > 1e12:
        raise ValueError("NPC clock out of range")
    if event == "away":
        engine.wake(now=engine.state._last_update + pending)
        pending = 0.0
    else:
        while pending >= IDLE_SECONDS:
            engine.tick(now=engine.state._last_update + IDLE_SECONDS)
            pending = round(pending - IDLE_SECONDS, 9)
        if app is not None and strength > 0 and (app.goal_relevance > 0 or boundary):
            if strength != 1:
                app = replace(app, goal_relevance=app.goal_relevance * strength,
                              goal_conduciveness=app.goal_conduciveness * strength,
                              social_evaluation=app.social_evaluation * strength)
            engine.tick(app, now=engine.state._last_update + pending, boundary_violation=boundary)
            pending = 0.0

    state = engine.state
    # OCEAN 极端值下，旧版怒气基线最低可到 -0.02。
    state.anger = max(0.0, state.anger)
    zone = engine.tolerance.zone
    return {
        "version": VERSION, "snapshot": _snapshot(engine, pending),
        "raw": state.to_dict(), "felt": state.felt_all(),
        "dominant": _dominant_channel(state, engine.personality).removesuffix("_dominant"),
        "action": _action_tendency(state, engine.atmosphere, zone),
        "zone": zone, "tolerance": engine.tolerance.to_dict(),
        "atmosphere": engine.atmosphere, "scars": engine.scars.all_scars(),
        "expression": {k: max(-1.0, min(1.0, v))
                       for k, v in _expression_params(state, zone).items()},
    }

