import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src import desk
from src.endpoint import plausible


class OperatorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("active").write_text("demo")
        self.root = Path("sessions/demo")
        self.root.mkdir(parents=True)
        self.entry("STATUS", "Listening · CUDA", 1)

    def entry(self, role, text, at):
        with (self.root / "events.jsonl").open("a") as f:
            print(json.dumps({"role": role, "text": text, "at": at}), file=f)

    def test_progress(self):
        self.assertIn("READY FOR QUESTION", desk.render())
        self.entry("INTERVIEWER", "Why?", 2)
        self.assertIn("WAITING FOR CODEX", desk.render())

        def lines():
            self.assertEqual(desk.context()["response"]["phase"], "waiting")
            yield "• First\n"
            self.assertIn("STREAMING FROM CODEX", desk.render())
            self.assertIn("First", desk.render())
            yield "• Second\n"
            yield ".\n"

        desk.stream("demo", "2", lines())
        self.assertIn("RESPONSE READY", desk.render())
        self.assertEqual(desk.context()["response"]["text"], "• First\n• Second")
        self.entry("YOU", "Answer", 3)
        with patch.object(desk.shutil, "get_terminal_size", return_value=(140, 40)):
            view = desk.render()
            self.assertIn("\033]66;s=2;• Second", view)
            self.assertNotIn("\033]66;s=2;Why?", view)
        self.entry("INTERVIEWER", "And?", 4)
        self.assertNotIn("First", desk.render())
        with self.assertRaises(ValueError):
            desk.submit("demo", "Late", "2")
        self.entry("STATUS", "Session ended", 5)
        with self.assertRaises(ValueError):
            desk.submit("demo", "Late", "4")

    def test_midstream_change(self):
        self.entry("INTERVIEWER", "First", 2)

        def lines():
            yield "one"
            self.entry("INTERVIEWER", "Second", 3)
            yield "two"

        with self.assertRaises(ValueError):
            desk.stream("demo", "2", lines())
        self.assertFalse(desk.context()["response"])

    def test_interrupted(self):
        self.entry("INTERVIEWER", "First", 2)
        with self.assertRaises(ValueError):
            desk.stream("demo", "2", ["partial"])
        self.assertIn("RESPONSE INTERRUPTED", desk.render())
        audio = self.root / "audio.json"
        audio.write_text(json.dumps({"at": time.time() - 10, "state": "Listening"}))
        self.assertIn("AUDIO INTERRUPTED", desk.render())
        audio.write_text(
            json.dumps({"at": time.time(), "state": "Mic speech detected"})
        )
        self.assertIn("Mic speech detected", desk.render())

    def test_repetition(self):
        self.assertFalse(plausible("I am going to " + "make a motion to " * 12))
        self.assertTrue(plausible("I'd pause the rollout and check errors."))
