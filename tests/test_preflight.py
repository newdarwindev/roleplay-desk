import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import call, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from scripts import preflight as gate

ITEM = gate.BANK[0]
CANDIDATE = {
    "filename": "test-fixture.txt",
    "fictional": False,
    "name": "Fixture Candidate",
    "title": "Developer",
    "contacts": [],
    "experience": [
        {
            "company": "Fixture Lab",
            "title": "Developer",
            "start": "2024",
            "end": "Present",
        }
    ],
}
VACANCY = {
    "fictional": False,
    "company": "Test employer",
    "title": "Engineer",
    "summary": "Build analytical data pipelines.",
}
QUESTION = {
    "role": "INTERVIEWER",
    "source": 0,
    "at": 4,
    "text": ITEM["question"],
}
REPLY = {"role": "YOU", "source": 1, "at": 9, "text": ITEM["answer"]}
SID = "20261224-000000-001"


def longer_candidate():
    return {
        "fictional": False,
        "resume": "Test fixture. Improved the staging deployment process on a test service.",
        "highlight": "Improved the staging deployment process",
        "candidate": CANDIDATE,
    }


class PreflightTest(unittest.TestCase):
    def test_one_live_reply(self):
        self.assertTrue(gate.heard([QUESTION, REPLY]))
        for events in (
            [],
            [QUESTION],
            [REPLY, QUESTION | {"at": 10}],
            [QUESTION, REPLY | {"source": 0}],
            [QUESTION, REPLY | {"text": "I think"}],
        ):
            self.assertFalse(gate.heard(events))
        for bad in (
            [QUESTION, REPLY | {"role": "SAMPLE"}],
            [QUESTION, QUESTION, REPLY],
        ):
            with self.assertRaises(ValueError):
                gate.heard(bad)

    def test_context(self):
        for ctx in [
            gate.PROFILE,
            gate.PROFILE | {"fictional": False},
            {"fictional": False, "resume": "Worked on real systems"},
            {"fictional": False, "job_description": "Build software for clients"},
        ]:
            with self.assertRaises(ValueError):
                gate.validate_context(ctx)

    def test_delivery_and_single_use(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(gate, "HOME", Path(temp)),
            patch.object(gate, "state", return_value=("Ready", SID)),
            patch.object(gate, "start", return_value="test") as launch,
        ):
            folder = Path(temp) / SID
            folder.mkdir()
            (Path(temp) / ".latest-check").write_text(SID)
            clip = folder / f"Roleplay-{SID}.mp4"
            clip.write_bytes(b"test")
            record = {
                "session": SID,
                "targets": ["drive", "slack"],
                "phase": "captured",
                "transport": "https",
                "mode": "short",
                "sha256": gate.digest(clip),
            }
            gate.save(folder / "check.json", record)
            ctx = {
                "fictional": False,
                "resume": "Example engineering experience for testing",
                "job_description": "Example systems role for testing",
                "targets": record["targets"],
                "site": "https://interview.example.org/start",
                "user_opened": True,
                "candidate": CANDIDATE,
                "vacancy": VACANCY,
            }
            with self.assertRaises(ValueError):
                gate.real(SID, ctx)
            proof = {
                "reviewed": True,
                "session": SID,
                "drive_url": "https://drive.google.com/file/d/test",
                "sha256": gate.digest(clip),
                "slack_readback": True,
                "slack_url": "https://test.slack.com/archives/C123/p123",
            }
            for field in proof:
                with self.assertRaises(ValueError):
                    gate.confirm(SID, {k: v for k, v in proof.items() if k != field})
            gate.confirm(SID, proof)
            for change in (
                {"user_opened": False},
                {"site": ""},
                {"site": "https://localhost"},
            ):
                with self.assertRaises(ValueError):
                    gate.real(SID, ctx | change)
            saved = json.loads((folder / "check.json").read_text())
            for change in ({"mode": "longer"}, {"transport": None}):
                gate.save(folder / "check.json", saved | change)
                with self.assertRaises(ValueError):
                    gate.real(SID, ctx)
            gate.save(folder / "check.json", saved)
            with self.assertRaises(ValueError):
                gate.real(SID, ctx | {"targets": ["local"]})
            with (
                patch.object(gate, "state", return_value=("Ready", "other")),
                self.assertRaises(ValueError),
            ):
                gate.real(SID, ctx)
            clip.write_bytes(b"replaced")
            with self.assertRaises(ValueError):
                gate.real(SID, ctx)
            clip.write_bytes(b"test")
            launch.assert_not_called()
            with (
                patch.object(
                    gate, "rows", return_value=[{"role": "STATUS", "text": "Listening"}]
                ),
                patch.object(gate, "send_profile") as delivered,
            ):
                gate.real(SID, ctx)
                delivered.assert_called_once_with(
                    "test", {"mode": "real", "candidate": CANDIDATE, "vacancy": VACANCY}
                )
            with self.assertRaises(FileExistsError):
                gate.real(SID, ctx)
            launch.assert_called_once()
            self.assertEqual((folder / "used").read_text(), "test")
            self.assertNotIn(ctx["resume"], (folder / "check.json").read_text())

    def test_mock_profile(self):
        for key in ("resume", "job_description"):
            self.assertTrue(gate.PROFILE[key])
        self.assertTrue(gate.PROFILE["fictional"])
        with patch.dict(gate.PROFILE, {"resume": ""}), self.assertRaises(ValueError):
            gate.Check(["drive", "slack"])


class ControllerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.folder = home / SID
        self.folder.mkdir()
        self.latest = home / ".latest-check"
        self.latest.write_text("older")
        self.clip = self.folder / f"Roleplay-{SID}.mp4"
        self.clip.write_bytes(b"sample")
        self.status = home / "status.log"
        self.status.write_text(f"starting Starting\ntake {SID}\nphase REC\nlog other\n")
        self.events = self.folder / "captions.jsonl"
        self.log = self.folder / "relay.log"
        self.log.write_text(
            "monitor sources\nsource 1 ready\ntransport https\ndropped 0\nendpoint exit 0\n"
        )
        self.record = self.folder / "check.json"
        self.write_rows(QUESTION, REPLY)

        def stub(name, *args, **kwargs):
            target = patch.object(gate, name, *args, **kwargs)
            self.addCleanup(target.stop)
            return target.start()

        stub("HOME", home)
        self.new_take = gate.start
        stub("start", return_value=SID)
        self.command = stub("command", side_effect=self.handle)
        self.check = gate.Check(["drive", "slack"], "001")
        self.check.played.set()

    def write_rows(self, *turns):
        status = {"role": "STATUS", "text": "Listening · CUDA"}
        events = [status, *turns, status | {"text": "Session ended"}]
        self.events.write_text("".join(json.dumps(row) + "\n" for row in events))

    def handle(self, action, *args, **kwargs):
        if action == "stop":
            self.status.write_text(f"take {SID}\nphase Ready\n")
        if action == "profile":
            return json.dumps({"session": SID, "mode": "short", "saved": True})
        if action == "context":
            return json.dumps(
                {
                    "session": SID,
                    "question_at": "4",
                    "response": {"phase": "ready", "text": gate.response(ITEM)},
                    "display": {
                        "question": "4",
                        "phase": "ready",
                        "detail": "math",
                        "math": True,
                        "profile": True,
                    },
                }
            )

    def test_source_marker_is_authoritative_when_relay_supports_it(self):
        self.status.write_text(
            f"take {SID}\nchannel 1 AudioStreamBasicDescription(x)\nphase REC\n"
        )
        self.log.write_text("monitor sources\nsource 0 ready\n")
        self.assertFalse(gate.mic_ready(SID))
        self.log.write_text("monitor sources\nsource 1 ready\n")
        self.assertTrue(gate.mic_ready(SID))

    def test_legacy_mic_callback_must_belong_to_this_take(self):
        self.log.write_text("transport https\n")
        old = "20261224-000000-000"
        callback = "channel 1 AudioStreamBasicDescription(x)\n"
        self.status.write_text(f"take {old}\n{callback}take {SID}\nphase REC\n")
        self.assertFalse(gate.mic_ready(SID))
        self.assertFalse(gate.mic_ready(old))
        for tail in (callback + "phase REC\n", "phase REC\n" + callback):
            self.status.write_text(f"take {SID}\n{tail}")
            self.assertTrue(gate.mic_ready(SID))
            self.status.write_text(f"take {SID}\n{tail}relay disconnected\n")
            self.assertFalse(gate.mic_ready(SID))

    def test_no_live_microphone_stops_before_playing_question(self):
        self.log.write_text("monitor sources\nsource 0 ready\n")
        with (
            patch.object(gate.time, "monotonic", side_effect=[0, 0, 0, 0, 7]),
            patch.object(gate.time, "sleep"),
        ):
            self.check.run()
        self.assertEqual(
            self.check.public_status(), {"phase": "failed", "issue": "mic"}
        )
        self.command.assert_called_once_with("stop")
        self.assertFalse(self.record.exists())
        self.assertEqual(self.latest.read_text(), "")

    def test_permission_error_is_specific_to_this_start(self):
        self.status.write_text("prior Recording permissions required\nphase Ready\n")

        def refused(_action):
            with self.status.open("a") as log:
                log.write(
                    "phase Starting\nerror Recording permissions required\nphase Ready\n"
                )

        self.command.side_effect = refused
        with patch.object(gate, "start", self.new_take):
            self.check.run()
        self.assertEqual(
            self.check.public_status(), {"phase": "failed", "issue": "permissions"}
        )
        self.command.assert_called_once_with("start")
        self.assertFalse(self.record.exists())
        self.command.side_effect = lambda _action: None
        with (
            patch.object(gate.time, "monotonic", side_effect=[0, 0, 11]),
            patch.object(gate.time, "sleep"),
            self.assertRaises(gate.PollTimeout),
        ):
            self.new_take()

    def test_unavailable_captions_stop_without_waiting_for_a_question(self):
        self.log.write_text(
            "monitor sources\nHTTPS captions unavailable: startup Unavailable\n"
        )
        self.events.unlink()
        with patch.object(
            gate.time, "sleep", side_effect=AssertionError("late failure")
        ):
            self.check.run()
        self.assertEqual(
            self.check.public_status(), {"phase": "failed", "issue": "connection"}
        )
        self.command.assert_called_once_with("stop")
        self.assertFalse(self.record.exists())

    def test_only_the_completed_log_can_reject_a_partial_summary(self):
        self.log.write_text('transport https\nrelay summary {"failure":')
        self.assertEqual(gate.relay_log(self.folder), ["transport https"])
        with self.assertRaises(gate.RelayInterrupted):
            gate.verify_capture(self.folder)

    def test_failed_or_unacknowledged_stream_cannot_receive_a_receipt(self):
        clean = {
            "endpoint_exit": 0,
            "failure": None,
            "dropped": 0,
            "unacknowledged_bytes": 0,
        }
        for failure in (
            {"endpoint_exit": 1},
            {"failure": "input"},
            {"dropped": 1},
            {"unacknowledged_bytes": 64},
        ):
            self.log.write_text(
                "transport https\ndropped 0\nendpoint exit 0\nrelay summary "
                + json.dumps(clean | failure)
                + "\n"
            )
            with self.assertRaises(gate.RelayInterrupted):
                gate.verify_capture(self.folder)
            self.assertFalse(self.record.exists())

    def test_capture_stops_and_waits_for_evidence(self):
        tracks = [{"codec_type": "video", "width": 1440, "height": 934}]
        with (
            patch.object(
                gate.subprocess,
                "check_output",
                return_value=json.dumps(
                    {"streams": tracks + [{"codec_type": "audio"}] * 2}
                ),
            ),
            patch.object(gate.subprocess, "run") as decode,
        ):
            self.check.run()
        decode.assert_called_once()
        self.assertEqual(self.check.status(), "captured")
        self.assertEqual(self.latest.read_text(), SID)
        self.assertEqual(
            self.command.call_args_list,
            [
                call("profile", SID, content=json.dumps(self.check.meta)),
                call("example", SID, "4", content=gate.response(ITEM)),
                call("context"),
                call("stop"),
            ],
        )
        self.assertEqual(
            json.loads(self.record.read_text())["sha256"], gate.digest(self.clip)
        )
        self.assertNotIn("turn_types", json.loads(self.record.read_text()))

    def run_to_reply_deadline(self, on_stop):
        self.write_rows(QUESTION, REPLY | {"text": "Precision is"})
        original = self.check.poll

        def expire_reply(fn, seconds, reason):
            if self.check.phase == "answer":
                self.assertFalse(fn(gate.rows(self.folder)))
                raise gate.PollTimeout(reason)
            return original(fn, seconds, reason)

        def finish(action, *args, **kwargs):
            result = self.handle(action, *args, **kwargs)
            if action == "stop":
                on_stop()
            return result

        self.command.side_effect = finish
        with (
            patch.object(self.check, "poll", side_effect=expire_reply),
            patch.object(
                gate.subprocess,
                "check_output",
                return_value=json.dumps(
                    {
                        "streams": [
                            {"codec_type": "video", "width": 1440, "height": 934},
                            {"codec_type": "audio"},
                            {"codec_type": "audio"},
                        ]
                    }
                ),
            ),
            patch.object(gate.subprocess, "run"),
        ):
            self.check.run()
        self.command.assert_called_with("stop")

    def test_reply_timer_is_bounded_and_visible_only_while_answering(self):
        self.check.phase = "answer"
        self.check.answer_deadline = 23.4
        with patch.object(gate.time, "monotonic", side_effect=[20.0, 24.0]):
            self.assertEqual(self.check.public_status()["seconds_left"], 4)
            self.assertEqual(self.check.public_status()["seconds_left"], 0)
        self.check.phase = "saving"
        self.assertEqual(self.check.public_status(), {"phase": "saving"})

    def test_last_mic_segment_arrives_on_stop(self):
        self.run_to_reply_deadline(
            lambda: self.write_rows(
                QUESTION,
                REPLY | {"text": "Precision is"},
                REPLY
                | {
                    "at": 10,
                    "text": "the share of predicted positives that are correct.",
                },
            )
        )
        self.assertEqual(self.check.status(), "captured")
        self.assertEqual(self.latest.read_text(), SID)
        self.assertNotIn("links", json.loads(self.record.read_text()))

    def test_incomplete_reply_still_fails_after_stop(self):
        self.run_to_reply_deadline(lambda: None)
        self.assertEqual(
            self.check.public_status(), {"phase": "failed", "issue": "reply"}
        )
        self.assertFalse(self.record.exists())
        self.assertEqual(self.latest.read_text(), "")

    def test_cancel_during_finalization_cannot_save(self):
        def cancel():
            self.write_rows(QUESTION, REPLY)
            self.check.cancelled.set()

        self.run_to_reply_deadline(cancel)
        self.assertEqual(self.check.status(), "failed")
        self.assertFalse(self.record.exists())

    def test_other_take_during_finalization_cannot_save(self):
        def replaced():
            self.write_rows(QUESTION, REPLY)
            self.status.write_text("take 20261224-000000-002\nphase REC\n")

        self.run_to_reply_deadline(replaced)
        self.assertEqual(self.check.status(), "failed")
        self.assertFalse(self.record.exists())

    def test_abort_stops_only_own_capture(self):
        self.check.cancelled.set()
        self.check.run()
        self.assertEqual(self.check.status(), "failed")
        self.command.assert_called_once_with("stop")
        self.assertEqual(self.latest.read_text(), "")
        self.assertFalse(self.record.exists())
        self.command.reset_mock()
        self.status.write_text("take 20261224-000000-002\nstate REC\n")
        self.check.run()
        self.command.assert_not_called()

    def test_scripted_reply_never_completes(self):
        self.write_rows(QUESTION, REPLY | {"role": "SAMPLE", "source": 0})
        self.check.run()
        self.assertEqual(self.check.status(), "failed")
        self.command.assert_called_with("stop")
        self.assertFalse(self.record.exists())

    def test_bad_relay_or_absent_track(self):
        for line in [
            "dropped 1\nendpoint exit 0",
            "dropped 0\nendpoint exit 1",
            "reconnecting\ndropped 0\nendpoint exit 0",
            "dropped 0\nendpoint exit 0\nHTTPS captions unavailable: timeout",
            "dropped 0\nrelay transmission exceeded its 25-second join window\nendpoint exit 0",
        ]:
            self.log.write_text("transport https\n" + line)
            with self.assertRaisesRegex(ValueError, "Relay interrupted"):
                gate.verify_capture(self.folder)
        self.log.write_text("transport https\ndropped 0\nendpoint exit 0")
        with (
            patch.object(
                gate.subprocess, "check_output", return_value='{"streams":[]}'
            ),
            self.assertRaisesRegex(ValueError, "tracks"),
        ):
            gate.verify_capture(self.folder)

    def test_only_requested_destinations(self):
        proof = {"reviewed": True, "session": SID}
        gate.evidence({"session": SID, "targets": ["local"]}, proof)
        with self.assertRaises(ValueError):
            gate.evidence({"session": SID, "targets": ["drive"], "sha256": "a"}, proof)

    def test_reopen_receipt_without_recording(self):
        self.latest.write_text(SID)
        gate.save(
            self.record,
            {
                "session": SID,
                "phase": "captured",
                "transport": "https",
                "mode": "short",
                "targets": ["local"],
                "question_id": "001",
                "sha256": gate.digest(self.clip),
            },
        )
        review = gate.existing_result(SID)
        with gate.web_server(review) as http:
            server = threading.Thread(target=http.serve_forever, args=(0.02,))
            server.start()
            try:
                base = f"http://127.0.0.1:{http.server_port}"

                def fetch(path, *, post=False, origin=None):
                    req = Request(
                        base + path,
                        data=b"" if post else None,
                        headers={"X-Roleplay": "mic", "Origin": origin or base},
                    )
                    with urlopen(req, timeout=2) as response:
                        return response.read()

                for path in (
                    "/",
                    "/style.css",
                    "/mic.js",
                    "/profile.json",
                    "/audio/short/001.mp3",
                ):
                    self.assertTrue(fetch(path))
                with self.assertRaises(HTTPError) as exc:
                    fetch("/check.json")
                self.assertEqual(exc.exception.code, 404)
                self.assertEqual(json.loads(fetch("/status")), {"phase": "captured"})
                with self.assertRaises(HTTPError) as exc:
                    fetch("/start", post=True)
                self.assertEqual(exc.exception.code, 409)
                with self.assertRaises(HTTPError) as exc:
                    fetch("/shown", post=True, origin="https://example.org")
                self.assertEqual(exc.exception.code, 403)
                with self.assertRaises(HTTPError):
                    fetch("/shown", post=True)
                self.assertFalse(review.shown.is_set())
                gate.confirm(SID, {"session": SID, "reviewed": True})
                self.assertEqual(json.loads(fetch("/status")), {"phase": "passed"})
                self.assertFalse(review.shown.is_set())
                self.assertEqual(
                    json.loads(fetch("/shown", post=True)), {"phase": "passed"}
                )
                self.assertTrue(review.shown.is_set())
                self.command.assert_not_called()
            finally:
                http.shutdown()
                server.join(2)

    def test_rec_must_be_a_new_take(self):
        with patch.object(gate, "state", side_effect=[("Ready", "old"), ("REC", SID)]):
            self.assertEqual(self.new_take(), SID)
        self.command.assert_called_once_with("start")
        with (
            patch.object(gate, "state", return_value=("REC", SID)),
            self.assertRaises(ValueError),
        ):
            self.new_take()

    def test_longer_requires_two_separate_turns_and_real_excerpt(self):
        candidate = longer_candidate()
        for bad in (
            gate.PROFILE,
            candidate | {"resume": ""},
            candidate | {"highlight": "Unrelated sample resume excerpt"},
            candidate
            | {
                "resume": gate.PROFILE["resume"],
                "highlight": "Built a tracing dashboard",
            },
        ):
            with self.assertRaises(ValueError):
                gate.Longer(bad)
        check = gate.Longer(candidate)
        self.assertFalse(hasattr(check, "resume"))
        check.phase = "listening"
        check.sid = SID
        first = QUESTION | {"text": "Database change that breaks older clients?"}
        second = QUESTION | {"text": "How did you measure the result?", "at": 11}
        self.events.write_text("")

        def emit(event):
            with self.events.open("a") as out:
                print(json.dumps(event), file=out)

        emit(first)
        initial = "result = old_fields <= new_fields"
        changed = "result = len(old_fields - new_fields)"
        self.assertFalse(check.advance(0, initial))
        emit(REPLY)
        self.assertFalse(check.advance(0, ""))
        self.assertFalse(check.advance(0, changed))
        self.assertFalse(check.advance(False, initial))
        self.assertTrue(check.advance(0, initial))
        self.assertFalse(check.advance(0, initial))
        self.assertFalse(check.advance(1, changed))
        emit(second)
        emit(REPLY | {"at": 15})
        self.assertFalse(
            check.advance(1, changed)
        )  # Old operator response cannot count.
        self.command.side_effect = None
        self.command.return_value = json.dumps(
            {
                "session": SID,
                "question_at": "11",
                "response": {"phase": "ready", "text": "A new response"},
            }
        )
        self.assertFalse(check.advance(1, initial + "  # still the old check"))
        self.assertIn("Change the check", check.reason)
        self.assertFalse(check.advance(1, "result = 1"))
        self.assertTrue(check.advance(1, changed))
        self.assertEqual(check.turn, 2)
        self.assertIsNone(check.previous)
        self.assertFalse(check.advance(1, changed))

    def test_editor_only_returns_the_current_ready_example(self):
        check = gate.Longer(longer_candidate())
        check.sid = SID
        code = "result = old_fields <= new_fields"
        reply = {"phase": "ready", "text": f"```python\n{code}\n```"}
        ctx = {"session": SID, "question_at": "4~1", "response": reply}
        self.command.side_effect = None
        self.command.return_value = json.dumps(ctx)
        self.assertEqual(check.editor_example(), "")
        check.phase = "listening"
        self.assertEqual(check.editor_example(), code)
        for change in (
            {"session": "another"},
            {"question_at": "9"},
            {"status": "Session ended"},
            {"response": reply | {"phase": "streaming"}},
        ):
            with self.subTest(change=change):
                self.command.return_value = json.dumps(ctx | change)
                self.assertEqual(check.editor_example(), "")
        self.command.return_value = json.dumps(ctx)
        check.cancelled.set()
        self.assertEqual(check.editor_example(), "")

    def test_spoken_only_advances_still_require_evidence_and_can_mix_turn_types(self):
        check = gate.Longer(longer_candidate())
        check.phase = "listening"
        check.sid = SID
        first = QUESTION | {"text": "Database change that breaks older clients?"}
        second = QUESTION | {"text": "How did you measure the result?", "at": 11}
        self.events.write_text("")

        def emit(event):
            with self.events.open("a") as out:
                print(json.dumps(event), file=out)

        emit(first)
        self.assertFalse(check.advance(0, skip_code=True))
        emit(REPLY)
        self.command.side_effect = None
        self.command.return_value = json.dumps(
            {
                "session": SID,
                "question_at": "4",
                "response": {"phase": "streaming", "text": "Not complete yet"},
            }
        )
        self.assertFalse(check.advance(0, skip_code=True))
        self.command.return_value = json.dumps(
            {
                "session": "20261224-000000-002",
                "question_at": "4",
                "response": {"phase": "ready", "text": "Wrong take"},
            }
        )
        self.assertFalse(check.advance(0, skip_code=True))
        self.command.return_value = json.dumps(
            {
                "session": SID,
                "question_at": "4",
                "response": {"phase": "ready", "text": "A completed suggestion"},
            }
        )
        self.assertTrue(check.advance(0, skip_code=True))
        self.assertEqual(check.turn_types, ["spoken"])
        self.assertIsNone(check.previous)

        emit(second)
        emit(REPLY | {"at": 15})
        self.command.return_value = json.dumps(
            {
                "session": SID,
                "question_at": "11",
                "response": {"phase": "ready", "text": "A new completed suggestion"},
            }
        )
        self.assertTrue(check.advance(1, "result = len(old_fields - new_fields)"))
        self.assertEqual(check.turn, 2)
        self.assertEqual(check.turn_types, ["spoken", "code"])

    def test_both_spoken_turns_finish_and_are_private_metadata(self):
        check = gate.Longer(longer_candidate())
        check.phase = "listening"
        check.sid = SID
        first = QUESTION | {"text": "Database change that breaks older clients?"}
        second = QUESTION | {"text": "How did you measure the result?", "at": 11}
        self.events.write_text("")

        def finish_turn(question_row, reply, turn):
            with self.events.open("a") as out:
                print(json.dumps(question_row), file=out)
                print(json.dumps(reply), file=out)
            self.command.side_effect = None
            self.command.return_value = json.dumps(
                {
                    "session": SID,
                    "question_at": str(question_row["at"]),
                    "response": {"phase": "ready", "text": "Completed suggestion"},
                }
            )
            self.assertTrue(check.advance(turn, skip_code=True))

        finish_turn(first, REPLY, 0)
        finish_turn(second, REPLY | {"at": 15}, 1)
        self.assertEqual(check.turn_types, ["spoken", "spoken"])

        (self.folder / f"Roleplay-{SID}.mp4").touch()
        with (
            patch.object(gate, "state", return_value=("Ready", SID)),
            patch.object(gate, "verify_capture", return_value="sha256"),
        ):
            check.finalize_capture()
        record = json.loads(self.record.read_text())
        self.assertEqual(record["turn_types"], ["spoken", "spoken"])
        self.assertNotIn("solution", record)
        self.assertNotIn("highlight", record)

    def test_advance_http_contract_rejects_malformed_and_short_requests(self):
        longer = gate.Longer(longer_candidate())
        short = gate.Check(["local"])

        def server_for(check):
            http = gate.web_server(check)
            thread = threading.Thread(target=http.serve_forever, args=(0.02,))
            thread.start()

            def stop():
                http.shutdown()
                thread.join(2)
                http.server_close()

            self.addCleanup(stop)
            return f"http://127.0.0.1:{http.server_port}"

        def post(base, body):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            req = Request(
                base + "/advance",
                data=raw,
                headers={"X-Roleplay": "mic", "Origin": base},
            )
            try:
                with urlopen(req, timeout=2) as response:
                    return response.status, response.read()
            except HTTPError as error:
                return error.code, error.read()

        base = server_for(longer)
        status, payload = post(base, {"turn": 0, "skip_code": True})
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(payload)["accepted"])
        with patch.object(longer, "advance", return_value=True) as advance:
            status, payload = post(base, {"turn": 1, "solution": "typed answer"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["accepted"])
        advance.assert_called_once_with(1, "typed answer")
        for malformed in (
            {"turn": True, "skip_code": True},
            {"turn": 0, "skip_code": False},
            {"turn": 0, "skip_code": True, "solution": "result = 1"},
            {"turn": 0, "skip_code": True, "extra": "value"},
            {"turn": 2, "skip_code": True},
            b"{not json",
        ):
            self.assertEqual(post(base, malformed)[0], 400, malformed)
        self.assertEqual(
            post(server_for(short), {"turn": 0, "skip_code": True})[0], 404
        )

    def test_longer_timeout_includes_saving_margin(self):
        check = gate.Longer(longer_candidate())
        with patch.object(check, "poll") as poll:
            check.interview()
        self.assertEqual(poll.call_args.args[1], 600)
        self.assertGreaterEqual(gate.SERVE_SECONDS, 600 + 45)
