"""关系域记忆审计 / 纠错接口测试。

只在本机回环地址起一个短命 HTTP 服务，不连接任何外部服务。
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer

from dashboard import server
from engine import (
    EmotionalState, EmotionEngine, MemoryStore, Personality,
    SensitizationStore,
)
from memory import MemoryService, RelationshipMemoryStore


def make_engine() -> EmotionEngine:
    return EmotionEngine(
        state=EmotionalState(),
        personality=Personality(),
        memory=MemoryStore(),
        scars=SensitizationStore(),
    )


class MemoryApiTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "memory.db")
        self.service = MemoryService(RelationshipMemoryStore(self.db_path))
        self.old_state = dict(server._state)
        server._state.update({
            "engine": make_engine(),
            "appraise_fn": None,
            "char_id": "furina",
            "char_name": "芙宁娜",
            "memory_id": "furina",
            "user_id": "alice",
            "memory_service": self.service,
            "memory_db_path": self.db_path,
            "memory_last_error": "",
            "history": [],
            "custom_desc": "",
        })
        self.true_id = self.service.store.upsert_fact(
            "furina", "alice", "boundary.吓我", "不要吓我", "boundary",
        )
        self.false_id = self.service.store.upsert_fact(
            "furina", "alice", "preference.dislike.你", "不喜欢你",
            "preference",
        )
        self.service.store.update_relationship_summary(
            "furina", "alice", force=True,
        )
        self.httpd = HTTPServer(("127.0.0.1", 0), server.DashboardHandler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.server_close()
        server._state.clear()
        server._state.update(self.old_state)
        self.service.store.close()
        self.tmp.cleanup()

    def _request(self, method, path, payload=None):
        holder = {}

        def run():
            data = None
            headers = {}
            if payload is not None:
                data = json.dumps(payload).encode("utf-8")
                headers["Content-Type"] = "application/json"
            request = urllib.request.Request(
                self.base + path, data=data, headers=headers, method=method,
            )
            try:
                with urllib.request.urlopen(request, timeout=5) as resp:
                    body = resp.read().decode("utf-8")
                    holder["status"] = resp.status
                    holder["body"] = body
            except urllib.error.HTTPError as exc:
                try:
                    holder["status"] = exc.code
                    holder["body"] = exc.read().decode("utf-8")
                finally:
                    exc.close()

        client = threading.Thread(target=run, daemon=True)
        client.start()
        self.httpd.handle_request()
        client.join(timeout=5)
        body = holder.get("body", "")
        if body.lstrip().startswith(("{", "[")):
            return holder.get("status"), json.loads(body)
        return holder.get("status"), body

    def test_memory_audit_marks_unusable_legacy_fact(self):
        status, data = self._request("GET", "/api/memory")

        self.assertEqual(status, 200)
        self.assertEqual(data["character_id"], "furina")
        self.assertEqual(data["user_id"], "alice")
        facts = {fact["id"]: fact for fact in data["facts"]}
        self.assertTrue(facts[self.true_id]["usable"])
        self.assertFalse(facts[self.false_id]["usable"])
        self.assertEqual(data["stats"]["facts"], 2)
        self.assertIn("summary", data)

    def test_forget_fact_soft_deletes_and_refreshes_audit(self):
        status, data = self._request(
            "POST", "/api/memory/forget",
            {"kind": "fact", "id": self.false_id},
        )

        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["removed"])
        facts = {fact["id"]: fact for fact in data["facts"]}
        self.assertEqual(facts[self.false_id]["status"], "deleted")
        self.assertFalse(facts[self.false_id]["usable"])
        self.assertEqual(facts[self.true_id]["status"], "active")

    def test_forget_rejects_unknown_kind(self):
        status, data = self._request(
            "POST", "/api/memory/forget",
            {"kind": "everything", "id": self.true_id},
        )

        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        active = self.service.store.get_facts("furina", "alice")
        self.assertIn(self.true_id, [fact.id for fact in active])

    def test_memory_page_is_served(self):
        status, body = self._request("GET", "/memory")

        self.assertEqual(status, 200)
        self.assertIn("关系域记忆", body)
        self.assertIn("/api/memory/forget", body)


if __name__ == "__main__":
    unittest.main()
