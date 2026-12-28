"""游戏接口契约。全程使用游戏时钟，不读写角色存档。"""

import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import Channel
from game_api import EVENTS, step
from scripts.build_game_package import build


def advance(previous, event, elapsed=0, **options):
    return step({"event": event, "elapsed_seconds": elapsed,
                 "snapshot": previous["snapshot"], **options})


class GameAPITest(unittest.TestCase):
    def test_exported_package_imports_without_project_on_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "emotion_game.zip"
            build(archive)
            # -I 隔离主仓库和用户路径，确保宿主项目无需同时放入 core.py 等文件。
            probe = (
                "import json, sys; sys.path.insert(0, sys.argv[1]); "
                "from emotion_game import step; import emotion_game.game_server; "
                "assert 'core' not in sys.modules and 'engine' not in sys.modules; "
                "print(json.dumps(step({'event':'gift'})))"
            )
            output = subprocess.check_output(
                [sys.executable, "-I", "-B", "-c", probe, str(archive)], cwd=tmp,
            )
            self.assertEqual(json.loads(output), step({"event": "gift"}))

    def test_round_trip_every_event(self):
        for event in EVENTS:
            with self.subTest(event=event):
                result = step({"event": event, "elapsed_seconds": 60 if event != "state" else 0})
                self.assertEqual(set(result["raw"]), {c.value for c in Channel})
                self.assertEqual(result["raw"].keys(), result["felt"].keys())
                self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
                self.assertEqual(advance(result, "state"), result)

    def test_story_and_saves_are_independent(self):
        first = step({"event": "gift", "elapsed_seconds": 60,
                      "personality": {"extraversion": 0.15, "neuroticism": 0.75}})
        self.assertEqual(first["dominant"], "joy")
        hurt = advance(first, "betrayal", 60)
        self.assertEqual(hurt["action"], "withdraw")
        self.assertLess(hurt["raw"]["trust"], first["raw"]["trust"])
        self.assertGreater(hurt["raw"]["anger"], first["raw"]["anger"])
        rested = advance(hurt, "idle", 3600)
        self.assertLess(rested["raw"]["anger"], hurt["raw"]["anger"])
        self.assertEqual(advance(first, "betrayal", 60), hurt)
        self.assertEqual(advance(first, "state"), first)

    def test_uneven_idle_updates_are_frame_independent(self):
        first = step({"event": "gift"})
        partial = first
        for seconds in [0.1] * 600 + [539, 1, 7, 650]:
            partial = advance(partial, "idle", seconds)
        whole = advance(first, "idle", 1257)
        self.assertEqual(partial, whole)
        self.assertEqual(advance(partial, "betrayal", 23), advance(first, "betrayal", 1280))

    def test_pause_and_zero_intensity(self):
        first = step({"event": "state", "trust": 0.8})
        self.assertEqual(first["dominant"], "neutral")
        self.assertEqual(first, advance(first, "idle"))
        self.assertEqual(first, advance(first, "betrayal", intensity=0))
        self.assertEqual(advance(first, "idle", 75), advance(first, "praise", 75, intensity=0))
        self.assertLess(advance(first, "gift", intensity=0.3)["raw"]["joy"],
                        advance(first, "gift")["raw"]["joy"])

    def test_offline_time_and_scar_history(self):
        result = step({"event": "state", "love": 0.7})
        result = advance(result, "away", 86400)
        self.assertGreater(result["raw"]["longing"], 0)
        for _ in range(3):
            result = advance(result, "betrayal", 60)
        self.assertEqual(result["scars"], {"social_hurt": 0.08})
        self.assertNotEqual(result["zone"], "regulated")
        self.assertEqual(advance(result, "state"), result)
        self.assertEqual(advance(result, "betrayal")["scars"], {"social_hurt": 0.16})

    def test_input_is_local_and_never_saves_text(self):
        with patch("jev.call_llm", side_effect=AssertionError), \
                patch("engine.sqlite3.connect", side_effect=AssertionError):
            data = step({"text": "NPC-test-123 谢谢你，你真好"})
            self.assertNotIn("NPC-test-123", data["snapshot"])
            self.assertGreater(data["raw"]["joy"], 0.35)
            self.assertEqual(step({"text": "稍等一下"}), step({"event": "state"}))

    def test_custom_appraisal_and_boundary(self):
        custom = {"appraisal": {"goal_relevance": 0.8, "goal_conduciveness": -0.85,
                                "other_agency": 1.0}, "trust": 0.3}
        ordinary = step(custom)
        crossed = step({**custom, "boundary_violation": True})
        self.assertLess(crossed["raw"]["trust"], ordinary["raw"]["trust"])
        self.assertGreater(crossed["raw"]["disgust"], ordinary["raw"]["disgust"])

    def test_extreme_personality_and_repeated_inputs_stay_finite(self):
        result = step({"event": "state", "personality": {"agreeableness": 1, "neuroticism": 0}})
        for _ in range(50):
            result = advance(result, "insult")
            self.assertTrue(all(math.isfinite(v) and v >= 0 for v in result["raw"].values()))
            self.assertTrue(all(-1 <= v <= 1 for v in result["expression"].values()))

    def test_bad_requests_do_not_silently_reset_an_npc(self):
        saved = step({"event": "state"})["snapshot"]
        for payload in (
            [], {}, {"event": "unknown"}, {"text": " "}, {"event": "gift", "text": "test"},
            {"event": "state", "elapsed_seconds": 1}, {"event": "away", "elapsed_seconds": 30},
            {"event": "idle", "elapsed_seconds": -1}, {"event": "gift", "intensity": True},
            {"event": "gift", "intensity": float("nan")}, {"event": "gift", "trust": 2},
            {"event": "praise", "boundary_violation": "false"}, {"event": "help", "stregth": 1},
            {"event": "gift", "personality": {"unknown": 0.1}},
            {"appraisal": {"goal_conduciveness": 1}}, {"appraisal": {"goal_relevance": -1}},
            {"event": "help", "snapshot": saved, "personality": {}},
            {"event": "help", "snapshot": None}, {"event": "help", "snapshot": "bad save"},
            {"event": "idle", "snapshot": saved.replace('"version":1', '"version":2')},
            {"event": "idle", "snapshot": saved.replace('"joy":0.35', '"joy":NaN')},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                step(payload)

