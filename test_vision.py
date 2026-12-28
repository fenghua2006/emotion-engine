"""视觉调用测试：只验证请求格式与解析，不访问网络。"""

import json
import unittest
from unittest import mock

import llm_client


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class VisionClientTests(unittest.TestCase):
    def test_requires_key_and_image(self):
        self.assertEqual(
            llm_client.call_vision("data:image/png;base64,AA", prompt="x"),
            (None, None),
        )
        self.assertEqual(
            llm_client.call_vision("", prompt="x", api_key="sk-test"),
            (None, None),
        )

    def test_sends_openai_compatible_image_block(self):
        body = {
            "choices": [{
                "message": {"content": "白底上有一个红色圆形。"},
            }],
        }
        with mock.patch.object(
            llm_client.urllib.request, "urlopen",
            return_value=_FakeResponse(body),
        ) as urlopen:
            text, backend = llm_client.call_vision(
                "data:image/png;base64,AAAA",
                prompt="描述这张图",
                api_key="sk-test",
                base_url="https://api.deepseek.com/v1",
                model="deepseek-flash",
            )

        self.assertEqual(text, "白底上有一个红色圆形。")
        self.assertEqual(backend, "DeepSeek-Vision")
        request = urlopen.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/chat/completions"))
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "deepseek-flash")
        content = payload["messages"][0]["content"]
        self.assertEqual(content[0]["type"], "text")
        self.assertEqual(content[1]["type"], "image_url")
        self.assertEqual(
            content[1]["image_url"]["url"], "data:image/png;base64,AAAA",
        )

    def test_accepts_list_content_and_returns_none_when_empty(self):
        body = {"choices": [{"message": {"content": [
            {"type": "text", "text": "一只猫"},
        ]}}]}
        with mock.patch.object(
            llm_client.urllib.request, "urlopen",
            return_value=_FakeResponse(body),
        ):
            self.assertEqual(
                llm_client.call_vision(
                    "data:image/png;base64,AA",
                    prompt="x",
                    api_key="sk-test",
                )[0],
                "一只猫",
            )

        with mock.patch.object(
            llm_client.urllib.request, "urlopen",
            return_value=_FakeResponse(
                {"choices": [{"message": {"content": ""}}]},
            ),
        ):
            self.assertEqual(
                llm_client.call_vision(
                    "data:image/png;base64,AA",
                    prompt="x",
                    api_key="sk-test",
                ),
                (None, None),
            )


if __name__ == "__main__":
    unittest.main()
