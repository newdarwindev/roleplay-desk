"""Loopback practice API checks with temporary synthetic history."""

import base64
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

from scripts.practice import web_server


class ServerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.server = web_server(self.root)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)
        url = urlsplit(self.server.url)
        self.auth = {
            "X-Practice-Key": url.fragment,
            "Origin": f"http://{url.netloc}",
            "Content-Type": "application/json",
        }

    def fetch(self, path, body=None, change=None, expected=200):
        client = HTTPConnection(*self.server.server_address, timeout=4)
        headers = self.auth.copy() if body is not None else {}
        headers.update(change or {})
        if isinstance(body, dict):
            body = json.dumps(body)
        try:
            client.request(
                "GET" if body is None else "POST", path, body=body, headers=headers
            )
            response = client.getresponse()
            content = response.read()
            self.assertEqual(response.status, expected)
            self.assertNotIn(self.auth["X-Practice-Key"].encode(), content)
            return response.headers, content
        finally:
            client.close()

    @staticmethod
    def report_payload():
        return {
            "id": "ai-system-design",
            "revision": 1,
            "session_id": "library-0123456789abcdef0123456789abcdef",
            "timezone": "UTC",
            "started_at": "2026-12-26T10:00:00Z",
            "stopped_at": "2026-12-26T10:02:00Z",
            "timing_reviewed": True,
            "intervals": [["interviewer", 0, 20], ["candidate", 15, 55]],
            "turns": [
                {
                    "index": 0,
                    "part": 0,
                    "at": 1,
                    "answered_at": 15,
                    "disposition": "keep",
                    "change": None,
                }
            ],
        }

    def test_catalog_and_catalog_database_are_generic_and_separate(self):
        catalog = json.loads(self.fetch("/catalog", {})[1])
        self.assertTrue(catalog["reports"])
        self.assertEqual(
            [item["id"] for item in catalog["entries"]], ["ai-system-design"]
        )
        self.assertTrue((self.root / "scenarios.sqlite3").is_file())
        self.assertFalse((self.root / "library.sqlite3").exists())

    def test_loopback_api_requires_token_and_same_origin(self):
        for path in ("/catalog", "/compose", "/insights"):
            self.fetch(path, {}, {"X-Practice-Key": "wrong"}, expected=403)
            self.fetch(path, {}, {"Origin": "https://example.invalid"}, expected=403)
        self.fetch("/scenario", {"id": "../scenario"}, expected=400)
        self.fetch("/citation", {}, expected=404)
        self.fetch("/library.sqlite3", expected=404)
        self.fetch("/scenarios.sqlite3", expected=404)

    def test_report_saves_only_reviewed_local_summary(self):
        response = json.loads(self.fetch("/report", self.report_payload())[1])
        self.assertEqual(set(response), {"pdf", "content"})
        content = base64.b64decode(response["content"], validate=True)
        self.assertTrue(content.startswith(b"%PDF-"))
        report_root = self.root / "Reports"
        self.assertEqual((report_root / response["pdf"]).read_bytes(), content)
        with closing(sqlite3.connect(report_root / "practice.sqlite3")) as db:
            self.assertEqual(
                db.execute(
                    "SELECT mode, scenario_id, elapsed_seconds, active_seconds, speaking_seconds FROM sessions"
                ).fetchone(),
                ("practice", "ai-system-design", 120, 55, 40),
            )
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_report_rejects_unreviewed_timing_without_creating_history(self):
        payload = self.report_payload() | {"timing_reviewed": False}
        self.fetch("/report", payload, expected=400)
        self.assertFalse((self.root / "Reports").exists())


if __name__ == "__main__":
    unittest.main()
