"""历史回放时，内存版与 SQLite 版都应只按传入的时钟结算。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import (
    Appraisal, Channel, EmotionEngine, EmotionalState, MemoryItem,
    MemoryStore, MemoryStoreDB, Personality, SensitizationStore, init_db,
)

START = 1_700_000_000.0
DAY = 86400


class MemoryClockTests(unittest.TestCase):
    def make_engine(self, store_type):
        if store_type is MemoryStoreDB:
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            path = str(Path(tmp.name) / "clock.db")
            init_db(path).close()
            store = MemoryStoreDB(path)
            self.addCleanup(store.db.close)
        else:
            store = MemoryStore()
        personality = Personality()
        state = EmotionalState(**{
            ch.value: value for ch, value in personality.baseline().items()
        })
        state._last_update = START
        return EmotionEngine(state, personality, store, SensitizationStore())

    def test_tick_waits_thirty_minutes_regardless_of_wall_clock(self):
        event = Appraisal(goal_relevance=1.0, goal_conduciveness=1.0, expectedness=0.0)
        for store in (MemoryStore, MemoryStoreDB):
            for wall_time in (START - DAY, START + 30 * DAY):
                with self.subTest(store=store, wall_time=wall_time):
                    engine = self.make_engine(store)
                    with patch("engine.time.time", return_value=wall_time):
                        first = engine.tick(event, now=START)
                        self.assertEqual(first["memory"]["pending_count"], 1)
                        before = engine.tick(now=START + 1799)
                        self.assertEqual(before["memory"]["short_term_count"], 1)
                        after = engine.tick(now=START + 1800)
                        self.assertEqual(after["memory"]["pending_count"], 0)
                        self.assertEqual(after["memory"]["flash_count"], 1)

    def test_short_term_expires_at_seven_days_on_both_paths(self):
        for store in (MemoryStore, MemoryStoreDB):
            for path in ("tick", "wake"):
                with self.subTest(store=store, path=path):
                    engine = self.make_engine(store)
                    engine.memory.store(MemoryItem("短期", START, {}, 0.1, 0.1))
                    advance = getattr(engine, path)
                    advance(now=START + 7 * DAY - 60)
                    self.assertEqual(engine.memory.stats()["short_term_count"], 1)
                    advance(now=START + 7 * DAY)
                    self.assertEqual(engine.memory.stats()["short_term_count"], 0)

    def test_saga_once_per_day_across_wake_and_tick(self):
        for store in (MemoryStore, MemoryStoreDB):
            for path in ("tick", "wake"):
                with self.subTest(store=store, path=path):
                    engine = self.make_engine(store)
                    baseline = engine.personality.baseline()[Channel.JOY]
                    engine.memory.store(MemoryItem("长期", START, {"joy": 0.8}, 1.0, 1.0))
                    engine.wake(now=START + 1800)
                    self.assertEqual(engine.memory.stats()["flash_count"], 1)
                    engine.tick(now=START + DAY - 60)
                    self.assertAlmostEqual(engine.state.joy, baseline)
                    with patch("engine.time.time", side_effect=AssertionError("读取了系统时钟")):
                        getattr(engine, path)(now=START + DAY)
                        self.assertAlmostEqual(engine.state.joy, baseline + 0.02)
                        engine.tick(now=START + DAY)
                        self.assertAlmostEqual(engine.state.joy, baseline + 0.02)


if __name__ == "__main__":
    unittest.main()
