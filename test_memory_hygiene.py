"""记忆卫生测试：防止安抚、条件、转述、代词对象被写成事实。"""

import os
import tempfile
import unittest

from memory import MemoryExtractor, MemoryService, RelationshipMemoryStore


class ExtractorHygieneTest(unittest.TestCase):

    def setUp(self):
        self.extractor = MemoryExtractor()

    def _kinds(self, text):
        return [candidate.kind for candidate in self.extractor.extract(text)]

    def test_reassurance_is_not_a_boundary(self):
        self.assertEqual(self.extractor.extract("你不要担心我。"), [])
        self.assertEqual(self.extractor.extract("别怕。"), [])

    def test_pronoun_object_is_not_a_preference(self):
        self.assertEqual(
            self.extractor.extract("我不喜欢你这样担心我。"), [],
        )
        self.assertEqual(self.extractor.extract("我讨厌你。"), [])

    def test_negated_preference_is_ignored(self):
        self.assertEqual(
            self.extractor.extract("我没有不喜欢被说教。"), [],
        )

    def test_conditional_statement_is_ignored(self):
        self.assertEqual(
            self.extractor.extract("如果你不喜欢被说教，就告诉我。"), [],
        )

    def test_reported_speech_is_ignored(self):
        self.assertEqual(
            self.extractor.extract("他说我不喜欢被说教。"), [],
        )

    def test_quoted_speech_is_ignored(self):
        self.assertEqual(
            self.extractor.extract("他说“我不喜欢被说教”。"), [],
        )

    def test_true_memories_still_extract(self):
        candidates = self.extractor.extract(
            "我叫小枫，我不喜欢被说教，我受不了被催促，"
            "我答应周五把方案发给你。"
        )
        kinds = [candidate.kind for candidate in candidates]
        values = [candidate.summary for candidate in candidates]

        self.assertIn("fact", kinds)
        self.assertIn("preference", kinds)
        self.assertIn("boundary", kinds)
        self.assertIn("promise", kinds)
        self.assertIn("不喜欢被说教", values)
        self.assertIn("不要被催促", values)

    def test_real_boundary_is_kept(self):
        candidates = self.extractor.extract("不要吓我，也不要离开我。")
        values = [candidate.summary for candidate in candidates]
        self.assertIn("不要吓我", values)
        self.assertIn("不要离开我", values)


class MemoryCorrectionTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = RelationshipMemoryStore(
            os.path.join(self.tmp.name, "memory.db"),
        )
        self.service = MemoryService(self.store)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _add_fact(self, key, value, category):
        return self.store.upsert_fact(
            "furina", "alice", key, value, category=category,
        )

    def test_summary_and_recall_skip_unsafe_legacy_facts(self):
        self._add_fact("preference.dislike.你", "不喜欢你", "preference")
        self._add_fact("boundary.担心", "不要担心", "boundary")
        self._add_fact("preference.like.猫", "喜欢猫", "preference")
        self._add_fact("boundary.吓我", "不要吓我", "boundary")

        summary = self.store.update_relationship_summary(
            "furina", "alice", force=True,
        )
        recalled = self.store.recall_facts(
            "不喜欢担心吓我猫", "furina", "alice",
        )
        values = [fact.value for fact in recalled]

        self.assertIn("喜欢猫", summary)
        self.assertIn("不要吓我", summary)
        self.assertNotIn("不喜欢你", summary)
        self.assertNotIn("不要担心", summary)
        self.assertIn("喜欢猫", values)
        self.assertIn("不要吓我", values)
        self.assertNotIn("不喜欢你", values)
        self.assertNotIn("不要担心", values)

    def test_audit_marks_unsafe_facts(self):
        self._add_fact("preference.dislike.你", "不喜欢你", "preference")
        audit = self.service.audit("furina", "alice")
        flags = {fact["value"]: fact["usable"] for fact in audit["facts"]}
        self.assertFalse(flags["不喜欢你"])

    def test_forget_fact_updates_summary_and_recall(self):
        fact_id = self._add_fact(
            "preference.like.猫", "喜欢猫", "preference",
        )
        self.assertIn(
            "喜欢猫",
            self.store.update_relationship_summary(
                "furina", "alice", force=True,
            ),
        )

        self.assertTrue(self.service.forget("fact", fact_id, "furina", "alice"))

        summary = self.store.get_relationship("furina", "alice").summary
        active = self.store.get_facts("furina", "alice")
        self.assertNotIn("喜欢猫", summary)
        self.assertEqual(active, [])

    def test_forget_card_and_open_loop(self):
        card_id = self.service.remember_event(
            "furina", "alice", "一起看过一次雨。",
        )
        loop_id = self.store.add_open_loop(
            "还她一本书", "furina", "alice",
        )

        self.assertTrue(self.service.forget("card", card_id, "furina", "alice"))
        self.assertTrue(self.service.forget("loop", loop_id, "furina", "alice"))

        self.assertEqual(
            self.store.get_open_loops("furina", "alice"), [],
        )
        cards = self.store.list_cards("furina", "alice")
        self.assertEqual(cards, [])

    def test_unknown_forget_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            self.service.forget("dream", 1, "furina", "alice")


if __name__ == "__main__":
    unittest.main()
