import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src import desk
from src.endpoint import SAMPLE_REPLIES, plausible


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

    def test_problem_memory_and_reset(self):
        from src import logbook

        self.entry("INTERVIEWER", "Original", 2)
        desk.submit("demo", "Original example", "2")
        logbook.answer(self.root, "2", "Original example", "codex")
        for i in range(12):
            self.entry("YOU", f"Follow up {i}", i + 3)
        self.entry("INTERVIEWER", "Can it be faster?", 15)
        state = desk.context(local=True)
        self.assertEqual(state["response"]["phase"], "retained")
        self.assertEqual(state["response"]["text"], "Original example")
        self.assertEqual(len(state["recent"]), 8)
        self.assertEqual(len(desk.problem_context("demo")["turns"]), 15)
        result = desk.reset_problem("demo", 1, question="15", origin="codex")
        self.assertEqual(result["question_at"], "15~2")
        self.assertEqual(
            [x["text"] for x in desk.problem_context("demo")["turns"]],
            ["Can it be faster?"],
        )
        with self.assertRaises(ValueError):
            desk.submit("demo", "Stale", "15")
        with self.assertRaises(ValueError):
            desk.reset_problem("demo", 1)
        desk.submit("demo", "New example", "15~2")
        self.assertEqual(desk.context()["response"]["text"], "New example")
        desk.reset_problem("demo", 2)
        self.assertFalse(desk.problem_context("demo")["turns"])
        self.assertFalse(desk.context(local=True)["response"])
        self.assertFalse(desk.context()["question_at"])
        self.assertIn("Original", self.root.joinpath("events.jsonl").read_text())

    def test_interviewee_progress_is_local(self):
        from src import endpoint

        self.entry("INTERVIEWER", "What is precision?", 2)
        desk.submit("demo", "I count true positives.", "2")
        progress = endpoint.MicProgress(self.root)
        progress.reset("2")
        captions = endpoint.Captions(lambda *_a, **_k: None)
        captions.add(0, "What is precision?", 80)
        for text in ["What is precision?", "What is", "Interviewer. I count"]:
            progress.show(text, captions, 45)
            self.assertNotIn("partial", desk.context(local=True))
        progress.show("I count", captions, 37)
        self.assertEqual(desk.context(local=True)["partial"]["text"], "I count")
        self.assertNotIn("partial", desk.context())
        progress.reset()
        with self.root.joinpath("events.jsonl").open("a") as f:
            for role, source in [("YOU", 0), ("SAMPLE", 0), ("YOU", 1)]:
                print(
                    json.dumps(
                        {"at": 3, "role": role, "text": "I count", "source": source}
                    ),
                    file=f,
                )
        self.assertEqual(desk.context(local=True)["spoken"], "I count")
        self.entry("INTERVIEWER", "Next", 4)
        desk.submit("demo", "New", "4")
        self.assertFalse(desk.context(local=True)["spoken"])

    def test_speaker_overlap_does_not_highlight_an_echo(self):
        from src import endpoint

        progress = endpoint.MicProgress(self.root)
        progress.reset("2")
        captions = endpoint.Captions(lambda *_a, **_k: None)
        captions.add(0, "What does accuracy measure?", 80)
        captions.advance(endpoint.RATE * 8)
        progress.show("Once done accuracy measure", captions, 35, overlap=True)
        self.assertFalse(progress.file.exists())
        progress.show(
            "Correct predictions divided by all predictions", captions, 35, overlap=True
        )
        self.assertTrue(progress.file.is_file())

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

    def test_diagnostic_subtitles_match_speaker_classification(self):
        text = (Path(__file__).resolve().parents[1] / "mock/app.js").read_text()
        for sentence in SAMPLE_REPLIES:
            self.assertIn(json.dumps(sentence), text)
            self.assertNotRegex(sentence, r"(?i)\b(i|me|my|mine|we|our|ours)\b")

    def test_canned_speech_expands_abbreviations_and_uses_readable_lists(self):
        from scripts.questions import BANK

        self.assertIn("receiver operating characteristic", BANK[8]["answer"].lower())
        self.assertIn("identifier three", BANK[16]["answer"].lower())
        self.assertIn("8-bit unicode transformation format", BANK[56]["answer"].lower())
        self.assertIn("unicode normalization form c", BANK[58]["answer"].lower())
        for item in BANK:
            with self.subTest(question=item["id"]):
                answer = item["answer"]
                prose = item["prose"]
                self.assertLessEqual(len(answer.split()), 26)
                self.assertTrue(answer[:1].isupper())
                plain_prose = re.sub(r"[*`]", "", prose)
                self.assertTrue(plain_prose.removeprefix("- ")[:1].isupper())
                self.assertNotEqual(len(re.findall(r"(?m)^- ", prose)), 1)
                self.assertNotRegex(
                    answer + " " + prose,
                    r"(?i)\b(?:ROC|IDs?|UTF-8|NFC)\b",
                )
                speech_text = re.sub(r"(?m)^\s*[-*]\s+", "", prose)
                speech_text = speech_text.replace("*", "").replace("`", "")
                speech_text = " ".join(speech_text.split())
                self.assertEqual(speech_text, answer)
                for line in prose.splitlines():
                    if line.startswith("- "):
                        fragment = re.sub(r"^\*+", "", line[2:])
                        if fragment.endswith("."):
                            self.assertTrue(fragment[:1].isupper(), fragment)
                        else:
                            self.assertTrue(fragment[:1].islower(), fragment)
                self.assertNotRegex(
                    answer,
                    r"(?i)\b(?:log|exp|avg|std|gpu|cpu|api|ml|ai|auc|bleu|bpe|kv|ppl)\b",
                )
                self.assertNotRegex(
                    answer,
                    r"(?i)\b(?:i|me|my|mine|we|our|ours)\b",
                )
