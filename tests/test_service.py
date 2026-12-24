"""Use a real loopback TLS server and a short-lived test worker. Never open a real mic."""

import io
import json
import os
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import client, relay
from src import service

WORKER = """
import json,sys
from pathlib import Path
sid=sys.argv[1]
p=Path("sessions")/sid
Path("active").write_text(sid)
with (p/"events.jsonl").open("a",buffering=1) as stream:
    def emit(role,text,at):
        print(json.dumps(dict(role=role,text=text,at=at)),file=stream)
    emit("STATUS","Listening · TEST",1)
    emit("INTERVIEWER","One question?",2)
    (p/"frames").write_bytes(sys.stdin.buffer.read())
    emit("STATUS","Session ended",3)
"""
FRAME = struct.pack("<BI", 1, 4) + b"abcd"


def fake_worker(sid):
    return subprocess.Popen([sys.executable, "-c", WORKER, sid], stdin=subprocess.PIPE)


class TransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.root.cleanup)
        cls.cert = Path(cls.root.name) / "trust.pem"
        subprocess.run(
            ["deploy/certificate.sh", cls.root.name],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        cls.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.tls.load_cert_chain(
            cls.cert.with_name("server.pem"), cls.cert.with_name("server.key")
        )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        self.home = Path(temp.name)
        self.control = service.Controller(worker=fake_worker)
        self.server = service.Server(
            ("127.0.0.1", 0), self.control, "127.0.0.0/8", self.tls
        )
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(
            target=self.server.serve_forever, args=(0.03,), daemon=True
        )
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.session = self.connect()

    def connect(self, key=""):
        c = client.Client(
            key, self.cert, host="localhost", port=self.server.server_port
        )
        self.addCleanup(c.http.close)
        return c

    def test_authenticated_reset_preserves_active_prompt(self):
        self.session.start("reset")
        deadline = time.monotonic() + 3
        while (
            not Path("sessions/reset/events.jsonl").exists()
            or not Path("sessions/reset/events.jsonl").stat().st_size
        ):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.03)
        info = {"number": 1, "question": "2"}
        with self.assertRaises(client.Unavailable):
            self.connect().request("reset", info)
        self.session.answer("2", "Older solution", "ready")
        self.assertEqual(len(self.session.request("problem")["turns"]), 2)
        for _ in range(2):
            updated = self.session.request("reset", info)
            self.assertEqual(updated["question_at"], "2~2")
        self.assertEqual(len(self.session.request("problem")["turns"]), 1)
        with self.assertRaises(client.Unavailable):
            self.session.answer("2", "Wrong problem", "ready")
        self.session.answer("2~2", "New solution", "ready")
        self.assertEqual(
            self.session.request("context")["response"]["text"], "New solution"
        )
        self.assertEqual(self.session.audio(b"")[-1]["role"], "PROBLEM")
        self.session.stop()

    def test_reader_and_delivery_presence(self):
        from src import telemetry

        self.session.start("presence")
        deadline = time.monotonic() + 3
        while not Path("active").exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.03)
        root = Path("sessions/presence")
        info = {"client": "a" * 16, "role": "codex", "online": True}
        with self.assertRaises(client.Unavailable):
            self.connect().request("presence", info)
        for _ in range(2):
            self.session.request("presence", info)
        self.assertEqual(len(self.session.request("context")["presence"]["codex"]), 1)
        self.session.request("presence", dict(info, client="b" * 16))
        self.assertEqual(len(telemetry.presence_summary(root)["codex"]), 2)
        self.session.request("presence", dict(info, online=False))
        with patch.object(telemetry.time, "time", return_value=time.time() + 10):
            self.assertFalse(telemetry.presence_summary(root)["codex"])
        for changes in ({"role": "mac"}, {"client": "x"}, {"online": 1}):
            with self.assertRaises(client.Unavailable):
                self.session.request("presence", dict(info, **changes))
        auth = self.session.stop()["delivery"]
        self.assertFalse(telemetry.presence_summary(root)["codex"])
        post = self.connect(auth["key"])
        with self.assertRaises(client.Unavailable):
            post.request("presence", info)
        post.request("presence", dict(info, role="upload"))
        self.assertEqual(len(telemetry.presence_summary(root)["upload"]), 1)
        with self.assertRaises(client.Unavailable):
            post.request("context")

    def test_session_lifetime_and_recovery(self):
        self.assertFalse(self.session.request("health")["busy"])
        auth = self.session.start("check")
        self.assertTrue(self.session.request("health")["busy"])
        with self.assertRaises(client.Unavailable):
            self.connect().start("overlap")
        with self.assertRaises(client.Unavailable):
            self.connect().request("context")
        with self.assertRaises(client.Unavailable):
            self.session.audio(b"invalid frame")
        self.session.audio(FRAME)
        # An acknowledgement lost in transit may trigger the same sequence twice.
        self.session.number = 0
        self.session.http.close()
        self.session.audio(FRAME)
        self.session.audio(FRAME)
        reply = self.session.stop()
        self.assertEqual(reply["exit"], 0)
        self.assertEqual(reply["events"][-1]["text"], "Session ended")
        self.assertEqual(Path("sessions/check/frames").read_bytes(), FRAME * 2)
        self.assertFalse(self.session.request("health")["busy"])
        with self.assertRaises(client.Unavailable):
            self.session.start("check")
        second = self.connect()
        self.assertNotEqual(second.start("next")["key"], auth["key"])
        with self.assertRaises(client.Unavailable):
            self.connect(auth["key"]).request("stop")
        second.stop()

    def test_expired(self):
        self.control.idle = 0.15
        self.session.start("silent")
        proc = self.control.current.child
        proc.wait(timeout=4)
        self.assertFalse(self.session.request("health")["busy"])
        with self.assertRaises(client.Unavailable):
            self.session.audio(FRAME)

    def test_cli_and_caption_output(self):
        folder = self.home / "operator"
        folder.mkdir()
        link = self.home / ".connection.json"
        frames = relay.queue.Queue()
        with patch.object(relay, "Client", return_value=self.session):
            t = threading.Thread(
                target=relay.transmit, args=(frames, folder), daemon=True
            )
            t.start()
            try:
                frames.put(FRAME)
                until = time.monotonic() + 4
                log = folder / "captions.jsonl"
                while time.monotonic() < until and (
                    not log.exists() or "One question" not in log.read_text()
                ):
                    time.sleep(0.025)
                self.assertTrue(link.is_file())
                self.assertEqual(link.stat().st_mode & 0o777, 0o600)
                key = json.loads(link.read_text())["key"]
                operator = self.connect(key)
                with patch.object(client, "Client", return_value=operator):

                    def run(cmd, body=""):
                        return client.operate(cmd.split(), io.StringIO(body), self.home)

                    self.assertEqual(run("context")["question_at"], "2")
                    run("answer operator 2", "First answer")
                    self.assertEqual(run("context")["response"]["text"], "First answer")
                    run("stream operator 2", "One\nTwo\n.\n")
                    self.assertEqual(run("context")["response"]["text"], "One\nTwo")
                    code = "Example\n\n    a = 1"
                    run("stream operator 2", code + "\n.\n")
                    self.assertEqual(run("context")["response"]["text"], code)
                    with self.assertRaises(client.Unavailable):
                        run("answer operator 1", "Stale")
                    with self.assertRaises(ValueError):
                        run("stream operator 2", "Partial")
                    self.assertEqual(run("context")["response"]["phase"], "interrupted")
            finally:
                frames.put(None)
                t.join(5)
        self.assertFalse(link.exists())
        self.assertNotIn(key, (self.home / ".last-context.json").read_text())
        self.assertEqual(run("context")["status"], "Session ended")
        self.assertEqual(len(log.read_text().splitlines()), 3)

    def test_wrong_certificate_fails(self):
        with tempfile.TemporaryDirectory() as other:
            script = Path(__file__).resolve().parents[1] / "deploy/certificate.sh"
            subprocess.run([str(script), other], check=True, stdout=subprocess.DEVNULL)
            bad = client.Client(
                certificate=Path(other) / "trust.pem",
                host="localhost",
                port=self.server.server_port,
            )
            with self.assertRaises(ssl.SSLCertVerificationError):
                bad.request("health")

    def test_profile_telemetry_preview_and_delivery(self):
        from scripts.preflight import PROFILE
        from src import logbook, telemetry

        self.session.start("session")
        limit = time.monotonic() + 5
        while time.monotonic() < limit and not self.session.audio(b""):
            time.sleep(0.02)
        data = PROFILE | {"mode": "short", "question_id": "001"}
        self.assertTrue(self.session.request("profile", data)["saved"])
        self.assertTrue(self.session.request("profile", data)["saved"])
        with self.assertRaises(client.Unavailable):
            self.session.request("profile", data | {"question_id": "099"})
        self.session.report("screenshot", "busy")
        with self.assertRaises(client.Unavailable):
            self.session.request("preview", b"not a jpeg")
        preview = b"\xff\xd8\xffpreview\xff\xd9"
        self.assertEqual(self.session.request("preview", preview)["frame"], 1)
        self.session.report("screenshot", "done", len(preview))
        directory = telemetry.preview_path("session")
        self.assertEqual((directory / "000001.jpg").read_bytes(), preview)
        self.session.answer("2", "Standby", "ready")
        context = self.session.request("context")
        self.assertNotIn("candidate", context)
        self.assertEqual(context["activity"]["screenshot"]["size"], len(preview))
        result = self.session.stop()
        self.assertFalse(directory.exists())
        self.assertIn(
            "Standby", [event["text"] for event in logbook.get("session")["turns"]]
        )
        post = self.connect(result["delivery"]["key"])
        post.report("drive", "busy", 8000)
        self.assertEqual(post.report("drive", "done")["size"], 8000)
        with self.assertRaises(client.Unavailable):
            post.request("context")
        with self.assertRaises(client.Unavailable):
            post.report("screen", "busy")
        self.session.start("new-session")
        with self.assertRaises(client.Unavailable):
            post.report("slack", "done")
        self.session.stop()

    def test_mac_only_references_a_current_approved_example_once(self):
        from src import controls, desk, telemetry

        self.session.start("controls")
        deadline = time.monotonic() + 4
        while not self.session.audio(b""):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        self.session.answer("2", "Example", "ready")
        state = desk.context(local=True)
        samples = [
            {"code": next(iter(controls.presets())), "language": "python"},
            {"code": "print('custom')\n", "language": "python"},
        ]
        controls.publish(state, samples, False, {})
        panel = self.session.request("panel")
        self.assertEqual([row["allowed"] for row in panel["examples"]], [True, False])
        self.assertNotIn("examples", self.session.request("context"))
        self.assertNotIn("key", panel)
        action = {"revision": panel["revision"], "index": 0, "id": "a" * 32}
        for path in ["panel", "execute"]:
            with self.assertRaises(client.Unavailable):
                self.connect().request(path, action)
        for invalid in [
            {"index": False},
            {"index": -1},
            {"index": 2},
            {"index": 1},
            {"code": "anything"},
            {"id": ""},
            {"revision": "wrong"},
        ]:
            with self.assertRaises(client.Unavailable):
                self.session.request("execute", {**action, **invalid})
        self.assertEqual(
            self.session.request("execute", action), {"queued": action["id"]}
        )
        self.assertEqual(controls.receive(state)["index"], 0)
        self.session.request("execute", action)
        self.assertIsNone(controls.receive(state))
        controls.publish(
            state, samples, True, {"id": action["id"], "result": "Opened on Strix"}
        )
        self.assertEqual(self.session.request("panel")["receipt"]["id"], action["id"])
        second = {**action, "id": "b" * 32, "index": 1}
        self.session.request("execute", second)
        with self.assertRaises(client.Unavailable):
            self.session.request("execute", {**action, "id": "c" * 32})
        self.session.answer("2", "Replacement", "ready")
        self.assertIsNone(controls.receive(desk.context(local=True)))
        self.assertFalse(self.session.request("panel")["examples"])
        with self.assertRaises(client.Unavailable):
            self.session.request("execute", {**action, "id": "d" * 32})
        state = desk.context(local=True)
        controls.publish(state, samples, True, {})
        with patch("src.controls.time.monotonic", return_value=time.monotonic() + 10):
            self.assertFalse(controls.snapshot(state)["examples"])
        controls.publish(state, samples, True, {})
        self.session.request("reset", {"number": 1})
        self.assertFalse(self.session.request("panel")["examples"])
        result = self.session.stop()
        controls.publish(state, samples, True, {})  # Delayed render from before stop.
        self.assertFalse(telemetry.preview_path("controls").exists())
        delivery = self.connect(result["delivery"]["key"])
        for endpoint in ("panel", "execute"):
            with self.assertRaises(client.Unavailable):
                delivery.request(endpoint, action)
