"""QQ bridge 表情包发送测试。

不依赖 NapCat / 网络：只验证 manifest、选图、路径安全和 OneBot 消息段。
"""

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "bridge"))

import qq_bridge  # noqa: E402


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


class _FixedRandom:
    def __init__(self, value=0.0):
        self.value = value

    def random(self):
        return self.value

    def choice(self, sequence):
        return sequence[0]


class BridgeStickerTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.original = (
            qq_bridge.STICKER_ENABLED,
            qq_bridge.STICKER_DIR,
            qq_bridge.STICKER_RATE,
            qq_bridge.STICKER_MIN_DOMINANT,
            qq_bridge.SPLIT_REPLY,
            qq_bridge.SPLIT_GROUP,
            qq_bridge.MAX_CHUNKS,
            qq_bridge.CHUNK_DELAY,
            qq_bridge.VISION_ENABLED,
            qq_bridge.VISION_MAX_IMAGES,
        )
        qq_bridge.VISION_ENABLED = True
        qq_bridge.VISION_MAX_IMAGES = 2
        qq_bridge.STICKER_ENABLED = True
        qq_bridge.STICKER_DIR = self.root
        qq_bridge.STICKER_RATE = 1.0
        qq_bridge.STICKER_MIN_DOMINANT = 0.1
        qq_bridge.SPLIT_REPLY = True
        qq_bridge.SPLIT_GROUP = False
        qq_bridge.MAX_CHUNKS = 3
        qq_bridge.CHUNK_DELAY = 0.0
        self.char_dir = self.root / "furina"
        self.char_dir.mkdir()
        (self.char_dir / "happy.png").write_bytes(PNG_1X1)
        (self.char_dir / "default.png").write_bytes(PNG_1X1)
        (self.char_dir / "manifest.json").write_text(
            json.dumps({
                "joy": ["happy.png"],
                "default": ["default.png"],
            }),
            encoding="utf-8",
        )

    def tearDown(self):
        (
            qq_bridge.STICKER_ENABLED,
            qq_bridge.STICKER_DIR,
            qq_bridge.STICKER_RATE,
            qq_bridge.STICKER_MIN_DOMINANT,
            qq_bridge.SPLIT_REPLY,
            qq_bridge.SPLIT_GROUP,
            qq_bridge.MAX_CHUNKS,
            qq_bridge.CHUNK_DELAY,
            qq_bridge.VISION_ENABLED,
            qq_bridge.VISION_MAX_IMAGES,
        ) = self.original
        self.tmp.cleanup()

    def test_pick_sticker_by_dominant(self):
        for label in ("joy", "joy_dominant"):
            with self.subTest(label=label):
                path = qq_bridge.pick_sticker(
                    "furina", label, 0.8, rng=_FixedRandom(),
                )
                self.assertEqual(path.name, "happy.png")

    def test_pick_sticker_falls_back_to_default(self):
        path = qq_bridge.pick_sticker(
            "furina", "anger", 0.8, rng=_FixedRandom(),
        )
        self.assertEqual(path.name, "default.png")

    def test_pick_sticker_respects_threshold_and_rate(self):
        qq_bridge.STICKER_MIN_DOMINANT = 0.9
        self.assertIsNone(qq_bridge.pick_sticker(
            "furina", "joy", 0.2, rng=_FixedRandom(),
        ))
        qq_bridge.STICKER_MIN_DOMINANT = 0.1
        qq_bridge.STICKER_RATE = 0.0
        self.assertIsNone(qq_bridge.pick_sticker(
            "furina", "joy", 0.8, rng=_FixedRandom(),
        ))
        qq_bridge.STICKER_RATE = 1.0
        qq_bridge.STICKER_ENABLED = False
        self.assertIsNone(qq_bridge.pick_sticker(
            "furina", "joy", 0.8, rng=_FixedRandom(),
        ))

    def test_manifest_rejects_path_traversal(self):
        (self.root / "secret.png").write_bytes(PNG_1X1)
        (self.char_dir / "manifest.json").write_text(
            json.dumps({"joy": ["../secret.png"]}),
            encoding="utf-8",
        )
        self.assertIsNone(qq_bridge.pick_sticker(
            "furina", "joy", 0.8, rng=_FixedRandom(),
        ))
        self.assertEqual(qq_bridge._sticker_manifest("../furina"), {})

    def test_send_private_includes_text_and_image(self):
        image = self.char_dir / "happy.png"
        with mock.patch.object(qq_bridge, "onebot_api") as api:
            qq_bridge.send_private(123, "哼。", image)
        action, payload = api.call_args.args
        self.assertEqual(action, "send_private_msg")
        self.assertEqual(payload["user_id"], 123)
        self.assertEqual(payload["message"][0]["type"], "text")
        self.assertEqual(payload["message"][1]["type"], "image")
        self.assertTrue(
            payload["message"][1]["data"]["file"].startswith("file:///"),
        )

    def test_send_group_without_sticker_is_text_only(self):
        with mock.patch.object(qq_bridge, "onebot_api") as api:
            qq_bridge.send_group(456, "在。")
        _, payload = api.call_args.args
        self.assertEqual(len(payload["message"]), 1)
        self.assertEqual(payload["message"][0]["type"], "text")

    def test_handle_private_attaches_sticker_from_state(self):
        result = {
            "utterance": "哼，知道了。",
            "state": {
                "character_id": "furina",
                "dominant": "joy",
                "dominant_value": 0.9,
            },
        }
        event = {
            "user_id": 123,
            "message": [{"type": "text", "data": {"text": "你好"}}],
        }
        with mock.patch.object(qq_bridge, "post_json", return_value=result), \
                mock.patch.object(qq_bridge, "onebot_api") as api:
            qq_bridge.handle_private(event)
        _, payload = api.call_args.args
        self.assertEqual(payload["message"][1]["type"], "image")

    def test_group_uses_channel_value_for_suffixed_dominant(self):
        actor = {
            "character_id": "furina", "utterance": "好呀", "dominant": "joy_dominant",
            "state": {"joy": 0.9},
        }
        event = {"group_id": 123, "message": "你好"}
        with mock.patch.object(qq_bridge, "GROUP_TRIGGER", "all"), \
                mock.patch.object(qq_bridge, "post_json", return_value={"actors": {"a": actor}}), \
                mock.patch.object(qq_bridge, "send_group") as send:
            qq_bridge.handle_group(event)
        self.assertEqual(send.call_args.args[2].name, "happy.png")

    def test_clean_reply_strips_only_trailing_period(self):
        self.assertEqual(qq_bridge.clean_reply("哼，知道了。"), "哼，知道了")
        self.assertEqual(qq_bridge.clean_reply("真的吗？"), "真的吗？")
        self.assertEqual(qq_bridge.clean_reply("好……。"), "好……")

    def test_split_reply_into_short_messages(self):
        self.assertEqual(
            qq_bridge.split_reply("累了就歇会儿呗，谁还能一直绷着啊。"),
            ["累了就歇会儿呗", "谁还能一直绷着啊"],
        )
        self.assertEqual(
            qq_bridge.split_reply("哼，知道了。"),
            ["哼", "知道了"],
        )

    def test_split_reply_caps_chunk_count(self):
        chunks = qq_bridge.split_reply("一，二，三，四，五", max_chunks=3)
        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[-1], "三，四，五")

    def test_send_private_sends_each_chunk(self):
        with mock.patch.object(qq_bridge, "onebot_api") as api:
            qq_bridge.send_private(123, "哼，知道了。")
        self.assertEqual(api.call_count, 2)
        first = api.call_args_list[0].args[1]["message"][0]["data"]["text"]
        second = api.call_args_list[1].args[1]["message"][0]["data"]["text"]
        self.assertEqual((first, second), ("哼", "知道了"))

    def test_group_splitting_is_off_by_default(self):
        with mock.patch.object(qq_bridge, "onebot_api") as api:
            qq_bridge.send_group(456, "哼，知道了。")
        self.assertEqual(api.call_count, 1)
        text = api.call_args.args[1]["message"][0]["data"]["text"]
        self.assertEqual(text, "哼，知道了")

    def test_extract_message_keeps_image_segments(self):
        text, mentioned, images = qq_bridge.extract_message([
            {"type": "text", "data": {"text": "看这个"}},
            {"type": "image", "data": {"url": "https://example.test/a.png"}},
        ])
        self.assertEqual(text, "看这个[图片]")
        self.assertFalse(mentioned)
        self.assertEqual(len(images), 1)

    def test_mface_without_media_keeps_summary_as_text(self):
        text, _, images = qq_bridge.extract_message([
            {"type": "mface", "data": {"summary": "得意"}},
        ])
        self.assertEqual(text, "[表情包：得意]")
        self.assertEqual(images, [])

    def test_image_data_url_accepts_base64(self):
        encoded = base64.b64encode(PNG_1X1).decode("ascii")
        url = qq_bridge._image_data_url({
            "data": {"file": "base64://" + encoded},
        })
        self.assertTrue(url.startswith("data:image/png;base64,"))

    def test_with_image_descriptions_replaces_placeholder(self):
        segment = {
            "type": "image",
            "data": {"summary": "[动画表情]"},
        }
        with mock.patch.object(
            qq_bridge, "_describe_image", return_value="一只得意的猫",
        ):
            text = qq_bridge._with_image_descriptions(
                "看这个[图片]", [segment],
            )
        self.assertEqual(text, "看这个 [表情包：一只得意的猫]")

    def test_handle_private_sends_description_to_engine(self):
        result = {
            "utterance": "看到了。",
            "state": {"character_id": "furina"},
        }
        event = {
            "user_id": 123,
            "message": [
                {"type": "text", "data": {"text": "看这个"}},
                {"type": "image", "data": {"summary": "[动画表情]"}},
            ],
        }
        with mock.patch.object(
            qq_bridge, "_describe_image", return_value="一只得意的猫",
        ), mock.patch.object(
            qq_bridge, "post_json", return_value=result,
        ) as post, mock.patch.object(qq_bridge, "send_private"):
            qq_bridge.handle_private(event)
        payload = post.call_args.args[1]
        self.assertIn("[表情包：一只得意的猫]", payload["text"])


class BridgeProactiveTest(unittest.TestCase):

    def setUp(self):
        self.original = (
            qq_bridge.PROACTIVE_ENABLED,
            qq_bridge.PROACTIVE_TARGET,
            dict(qq_bridge.PROACTIVE_CONFIG),
            qq_bridge._proactive_last_status,
        )
        qq_bridge.PROACTIVE_ENABLED = True
        qq_bridge.PROACTIVE_TARGET = "123"
        qq_bridge.PROACTIVE_CONFIG = {
            "min_silence_seconds": 600,
            "threshold": 0.30,
            "cooldown_seconds": 1800,
            "max_per_day": 2,
            "max_unanswered": 2,
            "quiet_start_hour": 23,
            "quiet_end_hour": 7,
        }
        qq_bridge._proactive_last_status = ""

    def tearDown(self):
        (
            qq_bridge.PROACTIVE_ENABLED,
            qq_bridge.PROACTIVE_TARGET,
            qq_bridge.PROACTIVE_CONFIG,
            qq_bridge._proactive_last_status,
        ) = self.original

    def test_disabled_proactive_does_not_call_engine(self):
        qq_bridge.PROACTIVE_ENABLED = False
        with mock.patch.object(qq_bridge, "post_json") as post:
            qq_bridge.handle_proactive()
        post.assert_not_called()

    def test_missing_target_does_not_call_engine(self):
        qq_bridge.PROACTIVE_TARGET = ""
        with mock.patch.object(qq_bridge, "post_json") as post:
            qq_bridge.handle_proactive()
        post.assert_not_called()

    def test_sent_proactive_is_forwarded_to_private_chat(self):
        result = {
            "ok": True,
            "sent": True,
            "text": "你还在吗…\n刚刚忽然有点想你",
            "candidate": {"urgency": 0.42},
        }
        with mock.patch.object(
            qq_bridge, "post_json", return_value=result,
        ) as post, mock.patch.object(qq_bridge, "send_private") as send:
            qq_bridge.handle_proactive()

        payload = post.call_args.args[1]
        self.assertEqual(payload["action"], "send")
        self.assertEqual(payload["config"]["threshold"], 0.30)
        send.assert_called_once_with("123", result["text"])

    def test_waiting_proactive_does_not_send(self):
        result = {
            "ok": True,
            "sent": False,
            "chosen": {
                "urgency": 0.12,
                "blocked_reason": "below_threshold",
            },
        }
        with mock.patch.object(
            qq_bridge, "post_json", return_value=result,
        ), mock.patch.object(qq_bridge, "send_private") as send:
            qq_bridge.handle_proactive()
        send.assert_not_called()

    def test_proactive_job_is_routed_before_message_handling(self):
        with mock.patch.object(qq_bridge, "handle_proactive") as proactive, \
                mock.patch.object(qq_bridge, "handle_private") as private:
            qq_bridge.handle_event({"__proactive": True})
        proactive.assert_called_once_with()
        private.assert_not_called()


if __name__ == "__main__":
    unittest.main()
