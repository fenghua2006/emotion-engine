"""私聊主动联系 `/api/proactive` 的服务端测试。

这里只测确定性的调度与返回，不启动 HTTP 服务、不发 QQ 消息。
"""

import time
import unittest

from dashboard import server
from engine import (
    EmotionalState, EmotionEngine, MemoryStore, Personality,
    SensitizationStore,
)


def make_engine() -> EmotionEngine:
    return EmotionEngine(
        state=EmotionalState(),
        personality=Personality(),
        memory=MemoryStore(),
        scars=SensitizationStore(),
    )


def proactive_config(**overrides):
    values = {
        "min_silence_seconds": 0,
        "silence_window_seconds": 10800,
        "cooldown_seconds": 0,
        "max_per_day": 5,
        "max_unanswered": 5,
        "quiet_start_hour": None,
        "quiet_end_hour": None,
        "threshold": 0.0,
    }
    values.update(overrides)
    return values


class PrivateProactiveTest(unittest.TestCase):

    def setUp(self):
        self.old_state = dict(server._state)
        self.old_proactive = dict(server._private_proactive_state)
        self.engine = make_engine()
        server._state.update({
            "engine": self.engine,
            "appraise_fn": None,
            "char_id": "furina",
            "char_name": "芙宁娜",
            "memory_id": "furina",
            "user_id": "alice",
            "history": [],
            "custom_desc": "",
        })
        server._private_proactive_state.update({
            "scheduler": None,
            "engine_ref": None,
            "actor_id": "",
            "user_id": "",
            "config": None,
        })

    def tearDown(self):
        server._private_proactive_state.clear()
        server._private_proactive_state.update(self.old_proactive)
        server._state.clear()
        server._state.update(self.old_state)

    def test_check_blocks_before_min_silence(self):
        now = 1000.0
        payload = server._private_proactive({
            "action": "check",
            "now": now,
            "config": proactive_config(min_silence_seconds=600),
        })

        self.assertIsNone(payload["chosen"])
        self.assertEqual(payload["candidates"][0]["blocked_reason"],
                         "min_silence")
        self.assertFalse(payload["candidates"][0]["eligible"])

    def test_send_returns_text_and_marks_contact(self):
        now = 1000.0
        self.engine.state.sadness = 0.70
        self.engine.state.love = 0.60
        self.engine.state.trust = 0.60

        payload = server._private_proactive({
            "action": "send",
            "now": now,
            "config": proactive_config(),
        })

        self.assertTrue(payload["sent"])
        self.assertIn("你还在吗", payload["text"])
        self.assertEqual(payload["actor_id"], "furina")
        self.assertEqual(payload["receipt"]["pending"], 1)
        self.assertEqual(payload["snapshot"]["total_contacts"], 1)
        self.assertEqual(payload["snapshot"]["pending"]["furina"], 1)

    def test_user_activity_clears_pending(self):
        now = 1000.0
        server._private_proactive({
            "action": "send",
            "now": now,
            "config": proactive_config(),
        })
        server._observe_private_activity("user", now=now + 10)

        snapshot = server._private_proactive_scheduler(
            now=now + 10,
        ).snapshot(now=now + 10)
        self.assertEqual(snapshot["pending"]["furina"], 0)
        self.assertEqual(snapshot["last_user_at"], now + 10)

    def test_check_does_not_tick_or_touch_state(self):
        self.engine.state.sadness = 0.4
        before = self.engine.state.to_dict()
        before_update = self.engine.state._last_update

        payload = server._private_proactive({
            "action": "check",
            "now": 1000.0,
            "config": proactive_config(),
        })

        self.assertTrue(payload["chosen"]["eligible"])
        self.assertEqual(self.engine.state.to_dict(), before)
        self.assertEqual(self.engine.state._last_update, before_update)

    def test_engine_replacement_rebuilds_scheduler(self):
        now = 1000.0
        server._private_proactive({
            "action": "send",
            "now": now,
            "config": proactive_config(),
        })
        replacement = make_engine()
        server._state["engine"] = replacement

        snapshot = server._private_proactive_scheduler(
            now=now + 1,
        ).snapshot(now=now + 1)
        self.assertEqual(snapshot["total_contacts"], 0)
        self.assertEqual(snapshot["last_user_at"], None)

    def test_unknown_action_is_rejected(self):
        with self.assertRaises(ValueError):
            server._private_proactive({
                "action": "dance",
                "now": time.time(),
            })

    def test_config_is_normalized(self):
        payload = server._private_proactive({
            "action": "check",
            "now": 1000.0,
            "config": {
                "threshold": 2,
                "max_per_day": 99,
                "min_silence_seconds": -10,
                "quiet_start_hour": None,
                "quiet_end_hour": None,
            },
        })
        config = payload["proactive"]["config"]
        self.assertEqual(config["threshold"], 1.0)
        self.assertEqual(config["max_per_day"], 20)
        self.assertEqual(config["min_silence_seconds"], 0.0)


if __name__ == "__main__":
    unittest.main()
