"""本地 LLM 配置存储测试。

覆盖：写入 / 读取、DPAPI 加密、清除、损坏文件、公开视图脱敏、
环境变量覆盖配置目录。
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import llm_config_store as store


SECRET = "sk-test-0123456789abcdef0123456789abcdef"


class LLMConfigStoreTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "llm_config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_load_roundtrip(self):
        config = {
            "enabled": True,
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": SECRET,
            "fallback_key": "",
        }

        public = store.save_config(config, path=self.path)
        loaded = store.load_config(path=self.path)

        self.assertTrue(self.path.is_file())
        self.assertEqual(loaded["api_key"], SECRET)
        self.assertEqual(loaded["fallback_key"], "")
        self.assertTrue(loaded["enabled"])
        self.assertEqual(loaded["model"], "deepseek-chat")
        self.assertTrue(public["has_api_key"])
        self.assertFalse(public["has_fallback_key"])
        self.assertNotIn(SECRET, json.dumps(public))

    def test_windows_dpapi_encrypts_key_at_rest(self):
        if not store._dpapi_available():
            self.skipTest("DPAPI only on Windows")

        store.save_config({"enabled": True, "api_key": SECRET}, path=self.path)
        raw = self.path.read_text(encoding="utf-8")

        self.assertNotIn(SECRET, raw)
        self.assertIn("dpapi:", raw)
        self.assertTrue(json.loads(raw)["api_key_protected"])

    def test_empty_key_clears_secret(self):
        store.save_config({"enabled": True, "api_key": SECRET}, path=self.path)
        store.save_config({"enabled": True, "api_key": ""}, path=self.path)

        loaded = store.load_config(path=self.path)
        self.assertEqual(loaded["api_key"], "")

    def test_missing_and_corrupt_file_return_empty(self):
        self.assertEqual(store.load_config(path=self.path), {})

        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(store.load_config(path=self.path), {})

        self.path.write_text("[1, 2, 3]", encoding="utf-8")
        self.assertEqual(store.load_config(path=self.path), {})

    def test_public_config_redacts_secrets(self):
        public = store.public_config({
            "enabled": True,
            "api_key": SECRET,
            "fallback_key": SECRET + "-fb",
        }, path=self.path)

        text = json.dumps(public)
        self.assertNotIn(SECRET, text)
        self.assertTrue(public["has_api_key"])
        self.assertTrue(public["has_fallback_key"])
        self.assertEqual(
            set(public["storage"]),
            {"path", "exists", "encrypted", "version"},
        )

    def test_has_settings(self):
        self.assertFalse(store.has_settings({}))
        self.assertFalse(store.has_settings({"enabled": False}))
        self.assertTrue(store.has_settings({"enabled": True}))
        self.assertTrue(store.has_settings({"api_key": SECRET}))

    def test_delete_config(self):
        store.save_config({"enabled": True, "api_key": SECRET}, path=self.path)
        store.delete_config(path=self.path)
        self.assertFalse(self.path.exists())
        store.delete_config(path=self.path)

    def test_config_dir_env_override(self):
        with mock.patch.dict(
            os.environ,
            {store.CONFIG_DIR_ENV: self.tmp.name},
            clear=False,
        ):
            self.assertEqual(
                store.config_path(), Path(self.tmp.name) / store.FILE_NAME,
            )


if __name__ == "__main__":
    unittest.main()
