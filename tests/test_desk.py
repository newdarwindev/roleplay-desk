import io
import os
import struct
import tempfile
import unittest
from pathlib import Path

from src import desk
from src.endpoint import Roles, Segment, read_frames


class TestDesk(unittest.TestCase):
    def test_split(self):
        frames = struct.pack("<BI", 1, 2) + b"ab"
        self.assertEqual(list(read_frames(io.BytesIO(frames * 2))), [(1, b"ab")] * 2)

    def test_invalid(self):
        for item in [
            b"x",
            struct.pack("<BI", 3, 0),
            struct.pack("<BI", 0, 1),
            struct.pack("<BI", 0, 2),
        ]:
            with self.assertRaises(ValueError):
                list(read_frames(io.BytesIO(item)))

    def test_labels(self):
        r = Roles()
        self.assertEqual(r.classify(1, "Hello"), "YOU")
        self.assertEqual(r.classify(0, "Question"), "INTERVIEWER")
        self.assertEqual(r.classify(1, "Interviewer. Hello"), "INTERVIEWER")
        self.assertEqual(r.classify(1, "Follow up"), "INTERVIEWER")
        self.assertEqual(r.classify(1, "Candidate, yes"), "YOU")

    def test_silence_and_speech(self):
        s = Segment()
        self.assertFalse(list(s.push(bytes(32000))))
        self.assertFalse(list(s.push(b"\x00\x10" * 8000)))
        self.assertEqual(len(list(s.push(bytes(32000)))), 1)
        self.assertFalse(list(s.finish()))

    def test_display(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                self.assertIn("Standing by", desk.render())
                Path("active").write_text("demo")
                root = Path("sessions/demo")
                root.mkdir(parents=True)
                (root / "events.jsonl").write_text(
                    '{"role":"YOU","at":0,"text":"Test"}\n{'
                )
                with self.assertRaises(ValueError):
                    desk.submit("stale", "not for this session")
                desk.submit("demo", "• First\n• Second")
                view = desk.render()
                self.assertIn("First", view)
                self.assertIn("Test", view)
                self.assertNotIn("\033", desk.clean("x\033[0m"))
            finally:
                os.chdir(old)


class TestEcho(unittest.TestCase):
    def test_echo_and_response(self):
        from src.endpoint import RATE, Captions

        log = []
        c = Captions(lambda role, text, **kwargs: log.append(role))
        c.add(1, "What would you check first", 30)
        c.add(0, "What would you check first?", 30)
        c.advance(RATE)
        c.add(1, "I would check slow traces.", 30)
        c.finish()
        self.assertEqual(log, ["INTERVIEWER", "YOU"])

    def test_samples(self):
        from src.endpoint import SAMPLE_REPLIES

        r = Roles()
        for line in SAMPLE_REPLIES:
            self.assertEqual(r.classify(0, line), "SAMPLE")
            self.assertEqual(r.classify(1, line), "YOU")


class SpeakerTest(unittest.TestCase):
    def test_weak_echo_loud_interruption_and_recovery(self):
        from src.endpoint import SpeakerGate

        gate = SpeakerGate()
        loud = struct.pack("<h", 1200) * 320
        quiet = struct.pack("<h", 100) * 320
        self.assertEqual(gate.filter(1, quiet), quiet)
        self.assertEqual(gate.filter(0, loud), loud)
        self.assertEqual(gate.filter(1, quiet), bytes(640))
        self.assertEqual(gate.filter(1, loud), loud)
        for _ in range(14):
            gate.filter(1, quiet)
        self.assertEqual(gate.filter(1, quiet), quiet)
