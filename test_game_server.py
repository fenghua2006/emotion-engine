"""用内存字节流覆盖真实 HTTP 解析和响应，不占用游戏或测试机端口。"""

import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import game_server


class GameServerTest(unittest.TestCase):
    def request(self, method="POST", path="/v1/step", body=b"{}", *,
                host="127.0.0.1:8765", content_type="application/json",
                extra="", length=None):
        headers = (
            f"{method} {path} HTTP/1.1\r\nHost: {host}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body) if length is None else length}\r\n{extra}\r\n"
        )
        sock = Mock()
        sock.makefile.return_value = io.BytesIO(headers.encode("ascii") + body)
        output = io.BytesIO()
        sock.sendall.side_effect = output.write
        game_server.GameHandler(sock, ("127.0.0.1", 30000), SimpleNamespace(server_port=8765))
        head, raw = output.getvalue().split(b"\r\n\r\n", 1)
        self.assertIn(b"Content-Type: application/json", head)
        self.assertNotIn(b"Access-Control-Allow-Origin", head)
        status = int(head.split()[1])
        data = json.loads(raw)
        if status >= 400:
            self.assertIsInstance(data["error"], str)
        return status, data

    def test_health_and_routes(self):
        self.assertEqual(self.request("GET", "/health"), (200, {"ok": True, "version": 1}))
        self.assertEqual(self.request("GET", "/v1/step")[0], 404)
        self.assertEqual(self.request("POST", "/unknown")[0], 404)
        self.assertGreaterEqual(self.request("OPTIONS")[0], 400)

    @patch("game_server.step")
    def test_step_accepts_utf8_and_forwards_snapshot(self, step):
        payload = {"event": "gift", "snapshot": "角色甲"}
        step.return_value = {"dominant": "joy", "snapshot": "下一轮"}
        result = self.request(
            body=json.dumps(payload, ensure_ascii=False).encode(),
            host="localhost:8765", extra="Origin: http://localhost:8765\r\n",
            content_type="application/json; charset=utf-8",
        )
        self.assertEqual(result, (200, step.return_value))
        step.assert_called_once_with(payload)

    @patch("game_server.step")
    def test_bad_inputs_never_reach_the_engine(self, step):
        for raw in (b"[]", b"null", b"invalid", b"\xff", b'{"x":NaN}', b'{"x":[1e999]}'):
            with self.subTest(raw=raw):
                self.assertEqual(self.request(body=raw)[0], 400)
        self.assertEqual(self.request(length=game_server.MAX_BODY + 1)[0], 413)
        self.assertEqual(self.request(length=-1)[0], 400)
        self.assertEqual(self.request(length=15)[0], 400)
        self.assertEqual(self.request(extra="Content-Length: 2\r\n")[0], 400)
        self.assertEqual(self.request(content_type="text/plain")[0], 415)
        step.assert_not_called()

    @patch("game_server.step")
    def test_rejects_cross_origin_and_nonlocal_requests(self, step):
        self.assertEqual(self.request(host="other.invalid")[0], 403)
        self.assertEqual(self.request(host="127.0.0.1:8766")[0], 403)
        self.assertEqual(self.request(extra="Origin: http://localhost:1234\r\n")[0], 403)
        self.assertEqual(self.request(extra="Origin: null\r\n")[0], 403)
        step.assert_not_called()

    @patch("game_server.step")
    def test_error_contract(self, step):
        step.side_effect = ValueError("invalid event")
        self.assertEqual(self.request(), (400, {"error": "invalid event"}))
        step.side_effect = RuntimeError("internal details")
        self.assertEqual(self.request(), (500, {"error": "Game step failed"}))
        step.side_effect = None
        step.return_value = {"raw": {"joy": float("inf")}}
        self.assertEqual(self.request(), (500, {"error": "Invalid game state"}))
