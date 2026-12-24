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

    def test_loud_spill_requires_speaker_overlap_and_a_recent_question(self):
        from src.endpoint import RATE, Captions

        prompt = "What does accuracy measure?"
        spill = "Once done, accuracy measure."

        def run(text, overlap, delay=RATE * 8):
            log = []
            c = Captions(lambda role, line, **meta: log.append(line))
            c.add(0, prompt, 120)
            c.advance(delay)
            c.add(1, text, 110, overlap=overlap)
            c.finish()
            return log

        self.assertEqual(run(spill, True), [prompt])
        self.assertEqual(run(spill, False), [prompt, spill])
        self.assertEqual(run(spill, True, RATE * 13), [prompt, spill])
        for reply in [
            "Candidate, define accuracy measure.",
            "No, this accuracy measure.",
            "Accuracy counts all correct predictions.",
            "What is the accuracy measure?",
            "What does accuracy cost?",
        ]:
            self.assertEqual(run(reply, True), [prompt, reply])

    def test_mic_echo_timing_is_independent_of_frame_size(self):
        from src.endpoint import RATE, Captions

        prompt = "What does accuracy measure?"
        answer = "The fraction of predictions that are correct."
        for boundary in (640, 65536):
            with self.subTest(boundary=boundary):
                seen = []
                c = Captions(lambda role, txt, log=seen, **kw: log.append((role, txt)))
                c.add(0, prompt, 80)
                c.advance(RATE * 9)
                c.add(1, "Once done, accuracy measure.", 80, overlap=True)
                c.advance(boundary)
                c.advance(65536)
                c.add(1, answer, 80)
                c.finish()
                self.assertEqual(seen, [("INTERVIEWER", prompt), ("YOU", answer)])

    def test_question_spill_preserves_all_practice_answers(self):
        from scripts.questions import BANK
        from src.endpoint import question_spill

        for item in BANK:
            self.assertFalse(
                question_spill(item["answer"], item["question"]), item["id"]
            )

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

    def test_overlap_tracks_voiced_blocks_and_resets_between_segments(self):
        from src.endpoint import BLOCK

        mic = Segment(pause=2)
        loud = struct.pack("<h", 2000) * BLOCK
        quiet = bytes(2 * BLOCK)
        list(mic.push(quiet * 4, speaker=True))
        self.assertFalse(mic.over_speakers)
        list(mic.push(loud * 3, speaker=True))
        list(mic.push(loud))
        self.assertTrue(mic.over_speakers)
        completed = mic.push(quiet * 2)
        self.assertGreater(len(next(completed)), 0)
        self.assertTrue(mic.over_speakers)
        self.assertEqual(list(completed), [])
        self.assertFalse(mic.over_speakers)
        list(mic.push(loud * 3, speaker=True))
        list(mic.push(loud * 8))
        self.assertFalse(mic.over_speakers)
