"""游戏本机接口。状态由游戏携带，服务不保留 NPC 或存档。"""

import argparse
import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from game_api import step

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_BODY = 64 * 1024


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


class GameHandler(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, format, *args):
        # 游戏文本、请求路径与快照都不进入控制台日志。
        pass

    def _reply(self, status, data):
        body = json.dumps(data, allow_nan=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        # 包括不支持的 HTTP 方法在内，客户端始终可读到 JSON 错误。
        self._reply(code, {"error": message or self.responses[code][0]})

    def _allow_local(self):
        host = self.headers.get("Host", "").lower()
        port = self.server.server_port
        if host not in (HOST, "localhost", f"{HOST}:{port}", f"localhost:{port}"):
            return False
        origins = self.headers.get_all("Origin", [])
        return len(self.headers.get_all("Host")) == 1 and (
            not origins or origins == [f"http://{host}"]
        )

    def do_GET(self):
        if not self._allow_local():
            return self.send_error(403)
        if self.path != "/health":
            return self.send_error(404)
        self._reply(200, {"ok": True, "version": 1})

    def do_POST(self):
        if not self._allow_local():
            return self.send_error(403)
        if self.path != "/v1/step":
            return self.send_error(404)
        if (self.headers.get_content_type() != "application/json"
                or len(self.headers.get_all("Content-Type")) != 1):
            return self.send_error(415, "Expected application/json")
        sizes = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(sizes) != 1:
            return self.send_error(400, "Expected one Content-Length")
        if not sizes[0].isascii() or not sizes[0].isdigit():
            return self.send_error(400, "Invalid Content-Length")
        if len(sizes[0]) > 10:
            return self.send_error(413)
        size = int(sizes[0])
        if size > MAX_BODY:
            return self.send_error(413)
        try:
            body = self.rfile.read(size)
            if len(body) != size:
                return self.send_error(400, "Incomplete request body")
            payload = json.loads(body.decode("utf-8"), parse_float=_finite, parse_constant=_finite)
        except TimeoutError:
            return self.send_error(408)
        except (ValueError, RecursionError):
            return self.send_error(400, "Invalid UTF-8 JSON or non-finite number")
        if not isinstance(payload, dict):
            return self.send_error(400, "Expected a JSON object")
        try:
            result = step(payload)
        except ValueError as exc:
            return self.send_error(400, str(exc))
        except Exception:
            return self.send_error(500, "Game step failed")
        try:
            self._reply(200, result)
        except (ValueError, TypeError, RecursionError):
            return self.send_error(500, "Invalid game state")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    with ThreadingHTTPServer((HOST, args.port), GameHandler) as server:
        print(f"Emotion Engine http://{HOST}:{server.server_port}  (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
