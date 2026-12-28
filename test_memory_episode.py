"""v0.3 情景记忆卡测试。

只验证确定性触发、压缩摘要、去重、日上限和 L4 先验接线；
不启动 HTTP 服务，也不写真实记忆库。
"""

import os
import tempfile
import unittest

from dashboard import server
from memory import (
    MemoryService, RelationshipMemoryStore, _episode_significance,
    _episode_summary,
)

STRONG_APPRAISAL = {
    "goal_relevance": 0.8,
    "goal_conduciveness": -0.7,
    "expectedness": 0.2,
    "coping_potential": 0.3,
    "other_agency": 0.8,
    "social_evaluation": -0.6,
}
SAD_EMOTION = {
    "joy": 0.3, "sadness": 0.75, "anger": 0.5, "fear": 0.4,
    "love": 0.6, "disgust": 0.2, "surprise": 0.4, "trust": 0.6,
    "longing": 0.5, "guilt": 0.3,
}
NEUTRAL_EMOTION = {
    "joy": 0.5, "sadness": 0.5, "anger": 0.5, "fear": 0.5,
    "love": 0.5, "disgust": 0.5, "surprise": 0.5, "trust": 0.5,
    "longing": 0.5, "guilt": 0.5,
}


class EpisodeMemoryTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "episode.db")
        self.service = MemoryService(
            RelationshipMemoryStore(self.db_path),
            capture_episodes=True,
        )

    def tearDown(self):
        self.service.store.close()
        self.tmp.cleanup()

    def _cards(self, character_id="furina", user_id="alice"):
        return self.service.store.list_cards(character_id, user_id)

    def test_emotional_turn_creates_episode_card(self):
        stored = self.service.remember_turn(
            "furina", "alice", "我今天被老板骂了，很难过。",
            appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
            raw_ref="turn:1", now=1000.0,
        )

        self.assertEqual(stored[0]["type"], "card")
        self.assertEqual(stored[0]["kind"], "episode")
        cards = self._cards()
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual(card.kind, "episode")
        self.assertEqual(card.source, "user_said")
        self.assertEqual(card.raw_ref, "turn:1")
        self.assertEqual(card.summary, "对方说：我今天被老板骂了，很难过")
        self.assertIn("episode", card.tags)
        self.assertIn("sadness", card.tags)
        self.assertGreaterEqual(card.salience, 0.55)
        self.assertIn("goal_relevance", card.appraisal)
        self.assertEqual(card.emotion_snap["sadness"], 0.75)

    def test_mundane_turn_does_not_create_card(self):
        for text in ("我今天去公园散步了。", "你好", "嗯", "谢谢"):
            stored = self.service.remember_turn(
                "furina", "alice", text,
                appraisal={}, emotion_snap=NEUTRAL_EMOTION,
                now=1000.0,
            )
            self.assertEqual(stored, [], text)

    def test_emotional_state_alone_does_not_capture_mundane_event(self):
        stored = self.service.remember_turn(
            "furina", "alice", "今天吃了拉面。",
            appraisal={}, emotion_snap=SAD_EMOTION, now=1000.0,
        )

        self.assertEqual(stored, [])
        self.assertEqual(self._cards(), [])

    def test_strong_appraisal_can_capture_event_without_emotion_word(self):
        positive = {
            "goal_relevance": 0.9,
            "goal_conduciveness": 0.8,
            "expectedness": 0.3,
            "coping_potential": 0.7,
            "other_agency": 0.2,
            "social_evaluation": 0.6,
        }
        stored = self.service.remember_turn(
            "furina", "alice", "我今天面试通过了。",
            appraisal=positive, emotion_snap=NEUTRAL_EMOTION, now=1000.0,
        )

        self.assertEqual(stored[0]["kind"], "episode")
        self.assertEqual(len(self._cards()), 1)

    def test_capture_is_opt_in_for_library_callers(self):
        service = MemoryService(RelationshipMemoryStore(
            os.path.join(self.tmp.name, "default.db"),
        ))
        try:
            stored = service.remember_turn(
                "furina", "alice", "我今天被老板骂了，很难过。",
                appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
            )
            self.assertEqual(stored, [])
            self.assertEqual(service.store.list_cards("furina", "alice"), [])
        finally:
            service.store.close()

    def test_daily_cap_limits_episode_cards(self):
        service = MemoryService(
            RelationshipMemoryStore(os.path.join(self.tmp.name, "cap.db")),
            capture_episodes=True, max_episodes_per_day=1,
        )
        try:
            service.remember_turn(
                "furina", "alice", "我今天被老板骂了，很难过。",
                appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
                now=1000.0,
            )
            service.remember_turn(
                "furina", "alice", "我真的很害怕，你不要离开我。",
                appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
                now=2000.0,
            )
            cards = service.store.list_cards("furina", "alice")
            episodes = [card for card in cards if card.kind == "episode"]
            self.assertEqual(len(episodes), 1)
            self.assertIn("daily_episode_budget", [
                item["reason"] for item in service.last_gate_decisions
            ])
        finally:
            service.store.close()

    def test_duplicate_episode_is_suppressed(self):
        for now in (1000.0, 2000.0):
            self.service.remember_turn(
                "furina", "alice", "我今天被老板骂了，很难过。",
                appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
                now=now,
            )

        cards = self._cards()
        self.assertEqual(len(cards), 1)
        self.assertIn("duplicate_card", [
            item["reason"] for item in self.service.last_gate_decisions
        ])

    def test_fact_and_episode_can_coexist(self):
        stored = self.service.remember_turn(
            "furina", "alice", "我叫小枫，今天被老板骂了，很难过。",
            appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
            now=1000.0,
        )

        types = {item["type"] for item in stored}
        self.assertIn("fact", types)
        self.assertIn("card", types)
        facts = self.service.store.get_facts("furina", "alice")
        cards = self._cards()
        self.assertIn("小枫", [fact.value for fact in facts])
        self.assertEqual(len([c for c in cards if c.kind == "episode"]), 1)

    def test_promise_does_not_duplicate_episode(self):
        stored = self.service.remember_turn(
            "furina", "alice", "我答应周五把方案发给你。",
            appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
            now=1000.0,
        )

        self.assertEqual([item["type"] for item in stored], ["open_loop"])
        self.assertEqual(self._cards(), [])

    def test_episode_is_isolated_by_character(self):
        self.service.remember_turn(
            "furina", "alice", "我今天被老板骂了，很难过。",
            appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
            now=1000.0,
        )

        self.assertEqual(
            len(self.service.store.list_cards("furina", "alice")), 1,
        )
        self.assertEqual(
            self.service.store.list_cards("kokomi", "alice"), [],
        )

    def test_episode_summary_is_bounded(self):
        long_text = "我今天" + "很难过" * 100
        self.assertGreater(_episode_significance(
            long_text, STRONG_APPRAISAL, SAD_EMOTION,
        ), 0.55)
        summary = _episode_summary(long_text)
        self.assertLessEqual(len(summary), 120)
        self.assertTrue(summary.endswith("…"))

    def test_episode_feeds_appraisal_prior(self):
        self.service.remember_turn(
            "furina", "alice", "我今天被老板骂了，很难过。",
            appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
            now=1000.0,
        )

        prior = self.service.appraisal_prior("furina", "alice")
        self.assertGreater(prior["goal_relevance"], 0.0)
        self.assertLess(prior["social_evaluation"], 0.0)

    def test_raw_ref_prevents_duplicate_processing(self):
        for text in (
            "我今天被老板骂了，很难过。",
            "我今天又挨骂了，很难过。",
        ):
            self.service.remember_turn(
                "furina", "alice", text,
                appraisal=STRONG_APPRAISAL, emotion_snap=SAD_EMOTION,
                raw_ref="turn:same", now=1000.0,
            )

        cards = self._cards()
        self.assertEqual(len(cards), 1)

    def test_dashboard_memory_service_enables_episodes(self):
        old_state = dict(server._state)
        server._state.update({
            "memory_service": None,
            "memory_db_path": os.path.join(self.tmp.name, "dashboard.db"),
            "memory_last_error": "",
        })
        try:
            service = server._get_memory_service()
            self.assertIsNotNone(service)
            self.assertTrue(service.capture_episodes)
        finally:
            server._close_memory_service()
            server._state.clear()
            server._state.update(old_state)


if __name__ == "__main__":
    unittest.main()
