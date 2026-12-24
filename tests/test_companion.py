"""Exercise the local Mac view without opening a device, external page or session."""

import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from scripts import companion
from scripts.questions import BANK, response


class Fictional:
    def __init__(self):
        self.http = Mock()
        self.sid = "demo"
        self.allowed = True
        self.mode = "short"
        self.receipt = {}
        self.number = 1
        self.item = BANK[16]
        self.calls = []
        self.now = time.time()

    def request(self, path, info=None):
        self.calls.append((path, info))
        if path == "execute":
            self.receipt = {"id": info["id"], "result": "Opened on Strix"}
            return {"queued": info["id"]}
        if path == "reset":
            self.number += 1
            return {}
        assert path == "panel"
        program = self.item["detail"].split("\n", 1)[1][:-3]
        return {
            "session": self.sid,
            "status": "Listening · CPU",
            "mode": self.mode,
            "question_at": str(self.now - 4),
            "started": self.now - 42,
            "audio": {"at": time.time(), "state": "Listening"},
            "network": {
                "start": self.now - 42,
                "at": time.time(),
                "rtt_ms": 5,
                "mac_cpu": 78,
                "mac_rss": 114972,
                "bps": 64000,
                "size": 2380000,
                "packets": 1200,
            },
            "processes": {
                "at": time.time(),
                "panel": {"cpu": 2.3, "rss": 89210},
                "service": {"cpu": 1.8, "rss": 61432},
                "speech": {"cpu": 47, "rss": 471336},
            },
            "presence": {"codex": [time.time()], "upload": []},
            "recent": [
                {
                    "role": "INTERVIEWER",
                    "at": self.now - 4,
                    "text": self.item["question"],
                    "ms": 126,
                }
            ],
            "response": {
                "phase": "ready",
                "origin": "mock",
                "text": response(self.item),
                "at": self.now - 3,
                "first": self.now - 3,
            }
            if self.number == 1
            else {},
            "problem": {
                "number": self.number,
                "can_reset": self.number == 1,
                "questions": int(self.number == 1),
            },
            "examples": [
                {"code": program, "language": "python", "allowed": self.allowed}
            ]
            if self.number == 1
            else [],
            "revision": "v" + str(self.number),
            "receipt": self.receipt,
        }


class LoopbackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.link = self.root / ".connection.json"
        self.api = Fictional()
        self.out = []
        self.view = companion.Bridge(
            self.root, lambda **obj: self.out.append(obj), lambda _: self.api
        )
        self.server = companion.LocalServer(self.view)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(
            target=self.server.serve_forever, args=(0.03,), daemon=True
        )
        self.thread.start()
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.token = self.view.issue()
        self.headers = {
            "Origin": "http://" + self.server.host,
            "X-Desk-View": self.token,
        }

    def read(self, path, data=None, headers=None, status=200):
        conn = http.client.HTTPConnection(self.server.host, timeout=5)
        try:
            conn.request(
                "GET" if data is None else "POST",
                path,
                None if data is None else json.dumps(data).encode(),
                headers if headers is not None else self.headers,
            )
            reply = conn.getresponse()
            self.assertEqual(reply.status, status)
            self.assertEqual(reply.getheader("Cache-Control"), "no-store")
            body = reply.read()
            return (
                json.loads(body)
                if reply.getheader("Content-Type") == "application/json"
                else body
            )
        finally:
            conn.close()

    def link_mac(self):
        self.link.write_text(
            json.dumps({"session": self.api.sid, "key": "private-fixture-material"})
        )

    def test_scope(self):
        self.assertFalse(self.read("/view", {})["session"])
        self.assertFalse(self.api.calls)
        self.link_mac()
        frame = self.read("/view", {})
        self.assertTrue(frame["companion"])
        self.assertNotIn("private-fixture-material", json.dumps(frame))
        self.assertNotIn("profile", frame)
        self.assertEqual(self.read("/copy", {"revision": "v1", "index": 0}), "Copied")
        self.assertEqual(
            self.out[-1], {"copy": frame["examples"][0]["code"], "slips": True}
        )
        self.assertEqual(
            self.read("/run", {"revision": "v1", "index": 0}), "Opened on Strix"
        )
        issued = next(info for path, info in self.api.calls if path == "execute")
        self.assertEqual(set(issued), {"id", "index", "revision"})
        self.assertTrue(self.read("/reset", {"session": "demo", "number": 1}))
        self.assertEqual(self.out[-1], {"clear": True})
        self.assertFalse(self.read("/reset", {"session": "demo", "number": 1}))
        self.assertEqual(
            self.read("/copy", {"revision": "v1", "index": 0}), "Example changed"
        )
        self.link.unlink()
        self.read("/view", {}, status=410)
        self.api.sid = "other"
        self.link_mac()
        self.read("/view", {}, status=410)
        self.assertEqual(
            self.view.operate("view", self.view.issue())["session"], "other"
        )

    def test_only_local_assets(self):
        self.assertIn(b"panel.js", self.read("/"))
        self.assertIn(b"renderDesk", self.read("/panel.js"))
        for path in (
            "/../VERSION",
            "/server.pem",
            "/scripts/client.py",
            "/node_modules",
            "/index.html?x",
        ):
            self.read(path, status=404)
        self.read("/", headers={"Host": "elsewhere.invalid"}, status=404)
        self.read("/view", {}, headers={}, status=403)
        self.read(
            "/view",
            {},
            headers={**self.headers, "Origin": "https://different.invalid"},
            status=403,
        )
        self.read(
            "/view", {}, headers={**self.headers, "X-Desk-View": "a" * 43}, status=410
        )
        self.read("/answer", {}, status=403)
        self.read("/view", ["not a mapping"], status=400)
        self.read("/view", {"data": "x" * 600}, status=400)

    def test_copy_and_execution_limits(self):
        self.link_mac()
        self.api.mode = "real"
        self.api.allowed = False
        info = {"revision": "v1", "index": 0}
        self.assertTrue(self.read("/select", info))
        self.assertEqual(self.view.operate("copy"), "Copied")
        self.assertFalse(self.out[-1]["slips"])
        self.assertIn("Allow Mac", self.view.execute())
        for index in (-1, False, 1):
            self.assertEqual(
                self.read("/copy", {**info, "index": index}), "No complete example"
            )
        self.assertFalse(any(path == "execute" for path, _ in self.api.calls))
        self.assertEqual(len(self.out), 1)
        self.view.clients[self.token] = ("demo", time.monotonic() - 1801)
        self.read("/view", {}, status=410)
