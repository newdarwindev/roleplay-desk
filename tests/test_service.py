"""Use a real loopback TLS server and a short-lived test worker. Never open a real mic."""

import io
import json
import os
import queue
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import browser_link, client, companion, relay
from src import browser_views, controls, desk, service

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

    def web(self, route, token="", info=None, expected=200, **additional):
        native = self.connect()
        headers = {"Host": browser_views.HOST, **additional}
        if token:
            headers.update(
                {
                    "X-Desk-View": token,
                    "Content-Type": "application/json",
                    "Origin": browser_views.ORIGIN,
                    **additional,
                }
            )
        native.http.request(
            "POST" if token else "GET",
            route,
            body=json.dumps(info or {}).encode() if token else None,
            headers=headers,
        )
        response = native.http.getresponse()
        payload = response.read()
        self.assertEqual(response.status, expected)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        return json.loads(payload) if token else payload

    def test_direct_web_origin_starts_unpaired_and_retires_with_its_mac(self):
        self.assertIn(b"Roleplay Desk", self.web("/"))
        self.web("/", Host="localhost", expected=404)
        self.web("/server.pem", expected=404)
        messages = []
        bridge = companion.Bridge(
            self.home, lambda **event: messages.append(event), self.connect
        )
        link = browser_link.BrowserLink(bridge, self.connect)
        self.addCleanup(link.expire)
        address = link.url()
        self.assertTrue(address.startswith("https://roleplay-desk.local:47652/#"))
        invite = address.split("#")[1]
        self.web("/desk/claim", invite, Origin="https://wrong.invalid", expected=403)
        token = self.web("/desk/claim", invite)["view"]
        self.assertNotIn(token, address)
        self.web("/desk/claim", invite, expected=410)
        self.assertEqual(self.web("/desk/view", token)["session"], "")
        marker = self.session.start("paired-mac")
        end = time.monotonic() + 4
        while not Path("sessions/paired-mac/events.jsonl").is_file():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        self.assertNotIn(marker["key"], address)
        link.poll()
        self.assertFalse(self.web("/desk/view", token)["session"])
        path = self.home / ".connection.json"
        path.write_text(json.dumps(marker))
        link.poll()
        self.session.answer("2", "An example", "ready")
        code = next(iter(controls.presets()))
        controls.publish(
            desk.context(local=True), [{"language": "python", "code": code}], False, {}
        )
        view = self.web("/desk/view", token)
        self.assertEqual(view["session"], marker["session"])
        self.assertNotIn(marker["key"], json.dumps(view))
        self.assertNotIn(link.owner, json.dumps(view))
        ref = {"revision": view["revision"], "index": 0}
        self.web("/desk/copy", token, {**ref, "code": "untrusted"}, expected=400)
        self.web("/v1/answer", token, expected=403)
        self.web("/desk/view", token, Authorization="Bearer " + token, expected=403)
        self.web("/desk/view", token, Host="wrong.invalid", expected=403)
        self.web("/desk/view", token, Origin="null", expected=403)
        finished = threading.Event()
        worker = threading.Thread(target=link.watch, args=(finished,), daemon=True)
        worker.start()
        try:
            self.assertTrue(self.web("/desk/select", token, ref))
            self.assertEqual(self.web("/desk/copy", token, ref), "Copied")
            self.assertEqual([m["copy"] for m in messages if "copy" in m], [code])
            changed = {**ref, "revision": "f" * 64}
            self.assertEqual(self.web("/desk/copy", token, changed), "Example changed")
            self.assertTrue(
                self.web("/desk/reset", token, {"session": "paired-mac", "number": 1})
            )
            self.assertEqual(self.web("/desk/view", token)["problem"]["number"], 2)
        finally:
            finished.set()
            worker.join(timeout=1)
        path.unlink()
        self.session.stop()
        self.web("/desk/view", token, expected=410)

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

    def test_large_audio_is_lossless_and_replayed_once(self):
        self.assertFalse(self.session.audio_deflate)
        start = self.session.start("packed")
        self.assertEqual(set(start), {"key", "session"})
        self.assertTrue(self.session.audio_deflate)
        self.assertEqual(service.MAX_BATCH, client.MAX_WIRE_AUDIO)
        self.assertEqual(service.MAX_PCM_AUDIO, client.MAX_PCM_AUDIO)
        data = b"".join(
            struct.pack("<BI", n % 2, size) + bytes(size)
            for n, size in enumerate([65530, 65532] * 4)
        )
        self.assertEqual(len(data), service.MAX_PCM_AUDIO)
        sent = len(zlib.compress(data, 1))
        self.assertLess(sent, service.MAX_BATCH)
        self.session.headers["X-Backlog-Bytes"] = "196608"
        self.session.audio(data)
        network = self.control.current.network
        self.assertEqual(network.bytes, sent)
        self.assertEqual(network.pcm_size, len(data))
        self.assertEqual(network.state["backlog"], 196608)
        # A lost acknowledgement must not double-count the replay.
        self.session.http.close()
        self.session.number = 0
        self.session.audio(data)
        self.session.headers["X-Backlog-Bytes"] = "0"
        self.session.audio(FRAME)
        self.session.audio(b"")
        self.assertEqual(network.bytes, sent + len(FRAME))
        self.session.stop()
        final = json.loads(network.file.read_text())
        self.assertEqual(final["backlog"], 0)
        self.assertEqual(final["size"], sent + len(FRAME))
        self.assertEqual(final["pcm_size"], len(data) + len(FRAME))
        self.assertFalse(self.session.audio_deflate)
        self.assertEqual(Path("sessions/packed/frames").read_bytes(), data + FRAME)

    def test_retry_carries_the_original_audio_and_current_retry_count(self):
        self.session.start("retry")
        data = struct.pack("<BI", 1, 640) + bytes(640)
        send = self.session.http.request
        attempts = []

        def first_connection_reset(method, path, body, headers):
            attempts.append((body, headers["X-Retries"], headers["X-Sequence"]))
            if len(attempts) == 1:
                raise ConnectionResetError("interrupted before send")
            return send(method, path, body=body, headers=headers)

        with patch.object(self.session.http, "request", first_connection_reset):
            self.session.audio(data)
        self.assertEqual(
            attempts, [(zlib.compress(data, 1), str(i), "0") for i in range(2)]
        )
        self.assertEqual(self.control.current.network.state["retries"], 1)
        self.session.stop()
        self.assertEqual(Path("sessions/retry/frames").read_bytes(), data)

    def test_slow_panel_start_retries_the_same_take_before_audio(self):
        self.control.panel = Mock(
            side_effect=[subprocess.TimeoutExpired("panel", 7), None]
        )
        with patch.object(
            client.secrets, "token_urlsafe", wraps=client.secrets.token_urlsafe
        ) as token:
            self.session.start("slow-panel")
            # One request nonce and one worker key, even across a retry.
            self.assertEqual(token.call_count, 2)
        self.assertEqual(self.control.panel.call_count, 2)
        self.session.audio(FRAME)
        self.assertEqual(self.session.stop()["exit"], 0)
        self.assertEqual(Path("sessions/slow-panel/frames").read_bytes(), FRAME)

    def test_backpressure_retries_only_unaccepted_audio(self):
        self.session.start("busy")
        pending = self.control.current.pending
        put = pending.put_nowait
        attempts = []

        def slow(packet):
            attempts.append(packet)
            if len(attempts) <= 3:
                raise queue.Full
            put(packet)

        with patch.object(pending, "put_nowait", side_effect=slow):
            self.session.audio(FRAME)
        self.assertEqual(attempts, [FRAME] * 4)
        self.assertEqual(self.control.current.network.state["retries"], 3)
        self.assertEqual(self.session.number, 1)
        self.session.audio(FRAME * 2)
        self.assertEqual(self.session.stop()["exit"], 0)
        self.assertEqual(Path("sessions/busy/frames").read_bytes(), FRAME * 3)

    def test_backpressure_has_a_limit_and_does_not_acknowledge(self):
        self.session.start("blocked")
        pending = self.control.current.pending
        with (
            patch.object(pending, "put_nowait", side_effect=queue.Full) as attempt,
            patch.object(client.time, "sleep") as sleep,
            self.assertRaisesRegex(client.Unavailable, "Recognizer busy"),
        ):
            self.session.audio(FRAME)
        self.assertGreater(attempt.call_count, 1)
        self.assertLessEqual(sum(c.args[0] for c in sleep.call_args_list), 8)
        self.assertEqual(self.session.number, 0)
        self.assertEqual(self.control.current.number, 0)
        self.session.stop()
        self.assertEqual(Path("sessions/blocked/frames").read_bytes(), b"")

    def test_legacy_audio_fallback_and_local_size_limits(self):
        request = self.session.request

        def legacy(action, data=None):
            reply = request(action, data)
            reply.pop("audio_deflate", None)
            return reply

        with patch.object(self.session, "request", side_effect=legacy):
            self.session.start("legacy")
        self.assertFalse(self.session.audio_deflate)
        data = FRAME * 1000
        self.session.audio(data)
        self.assertEqual(self.control.current.network.bytes, len(data))
        with self.assertRaises(ValueError):
            self.session.audio(bytes(service.MAX_BATCH + 1))
        self.session.audio_deflate = True
        with self.assertRaises(ValueError):
            self.session.audio(bytes(service.MAX_PCM_AUDIO + 1))
        with self.assertRaises(ValueError):
            self.session.audio(os.urandom(service.MAX_BATCH + 1024))
        self.session.stop()
        self.assertEqual(Path("sessions/legacy/frames").read_bytes(), data)

    def test_bad_encodings_do_not_advance_audio_or_affect_other_routes(self):
        self.session.start("bounds")
        self.session.audio_deflate = False
        self.session.headers["Content-Encoding"] = "deflate"
        compressed = zlib.compress(FRAME)
        for invalid in [
            b"invalid",
            compressed[:-1],
            compressed + b"trailing",
            compressed * 2,
            zlib.compress(bytes(service.MAX_PCM_AUDIO + 1)),
            zlib.compress(b"broken frame"),
        ]:
            with self.assertRaises(client.Unavailable):
                self.session.audio(invalid)
        with self.assertRaises(client.Unavailable):
            self.session.request("context")
        self.session.headers["Content-Encoding"] = "unknown"
        with self.assertRaises(client.Unavailable):
            self.session.audio(FRAME)
        self.assertEqual(self.control.current.number, 0)
        self.assertEqual(self.control.current.network.bytes, 0)
        del self.session.headers["Content-Encoding"]
        self.session.audio(FRAME)
        self.session.stop()
        self.assertEqual(Path("sessions/bounds/frames").read_bytes(), FRAME)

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
