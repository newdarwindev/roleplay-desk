import json
import os
import re
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from scripts import questions
from scripts.preflight import PROFILE
from src import logbook, telemetry
from src.profile_schema import profile


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.data = {**PROFILE, "mode": "short", "question_id": "004"}
        self.root = Path("sessions/test")
        self.root.mkdir(parents=True)

    def test_no_media_or_full_documents(self):
        logbook.start("test", self.data, time.time())
        self.assertEqual(logbook.page(0)["items"], [])
        (self.root / "events.jsonl").write_text(
            '{"role":"INTERVIEWER","text":"Hello?","at":1,"secret":"omit"}\n'
            + '{"role":"YOU","text":"Hello","at":2}\n{"partial":'
        )
        (self.root / "example.jpg").write_text("not interview text")
        logbook.answer(self.root, "1", "Good morning", "codex")
        logbook.save("test", self.root, final=True)
        self.assertEqual(
            logbook.page(0)["items"][0]["name"], PROFILE["candidate"]["name"]
        )
        result = logbook.get("test")
        self.assertEqual(result["profile"], profile(self.data))
        self.assertEqual(
            [e["text"] for e in result["turns"]], ["Hello?", "Hello", "Good morning"]
        )
        self.assertNotIn("turns", logbook.get("test", summary=True))
        self.assertNotIn("resume", result["profile"])
        self.assertNotIn("secret", json.dumps(result))
        self.assertNotIn("not interview text", json.dumps(result))
        self.assertEqual(Path("history.sqlite3").stat().st_mode & 0o777, 0o600)
        with sqlite3.connect("history.sqlite3") as db:
            row = db.execute(
                "SELECT typeof(interview_json),typeof(context_json) FROM interviews"
            ).fetchone()
            self.assertEqual(row, ("text", "text"))
        db.close()

    def test_recovery_and_pages(self):
        self.assertEqual(logbook.page(0)["items"], [])
        for n in range(7):
            logbook.start("take-" + str(n), self.data, n)
        logbook.recover()
        self.assertEqual(logbook.page(0)["items"][0]["session"], "take-6")
        self.assertTrue(logbook.page(0)["more"])
        self.assertFalse(logbook.page(6)["more"])
        self.assertIsNone(logbook.get("unknown"))
        with self.assertRaises(ValueError):
            logbook.page(-1)

    def test_profile_constraints(self):
        for field, value in [
            ("filename", "/Users/private/CV.pdf"),
            ("title", "bad\nvalue"),
            ("contacts", "invalid"),
            ("fictional", False),
        ]:
            candidate = PROFILE["candidate"] | {field: value}
            with self.assertRaises(ValueError):
                profile(self.data | {"candidate": candidate})
        for mode in ["longer", "real", "unknown"]:
            with self.assertRaises(ValueError):
                profile(self.data | {"mode": mode})
        record = profile(self.data | {"private": "omit"})
        self.assertNotIn("private", record)
        self.assertNotIn("job_description", record)

    def test_status_shape(self):
        telemetry.report(self.root, "drive", "busy", 12000)
        event = telemetry.report(self.root, "drive", "done")
        self.assertEqual(event["count"], 1)
        self.assertEqual(event["size"], 12000)
        self.assertLessEqual(event["start"], event["at"])
        for job, phase, size in [
            ("other", "busy", 0),
            ("drive", "fake", 0),
            ("drive", "done", -1),
        ]:
            with self.assertRaises(ValueError):
                telemetry.report(self.root, job, phase, size)


class BankTest(unittest.TestCase):
    def test_exact_bank(self):
        data = questions.BANK
        self.assertEqual([q["id"] for q in data], [f"{n:03d}" for n in range(1, 101)])
        for key in ("answer", "question"):
            self.assertEqual(len({q[key] for q in data}), 100)
        topics = {q["topic"] for q in data}
        self.assertEqual(len(topics), 5)
        clips = Path(__file__).resolve().parents[1] / "mock/audio/short"
        self.assertEqual({f.stem for f in clips.glob("*.mp3")}, {q["id"] for q in data})
        for topic in topics:
            self.assertEqual(sum(q["topic"] == topic for q in data), 20)
        self.assertEqual(sum(q["detail"].startswith("$$") for q in data), 80)
        for item in data:
            self.assertEqual(questions.choose(item["id"]), item)
            spoken = item["prose"].replace("*", "").replace("`", "")
            spoken = " ".join(re.sub(r"(?m)^\s*[-+]\s+", "", spoken).split())
            self.assertEqual(spoken, item["answer"])
            self.assertNotRegex(spoken, r"(?i)\b(i|me|my|mine|we|our|ours)\b")
            self.assertIn("**", item["prose"])
            self.assertIn("*", item["prose"].replace("**", ""))
            self.assertLessEqual(len(spoken.split()), 26)
            self.assertIn(item["prose"], questions.response(item))
            if item["detail"].startswith("```"):
                self.assertIn("O(", item["cost"])
                self.assertIn(item["cost"], questions.response(item))
            self.assertGreater((clips / (item["id"] + ".mp3")).stat().st_size, 4000)
            question = {
                "role": "INTERVIEWER",
                "source": 0,
                "text": item["question"],
                "at": 1,
            }
            answer = {"role": "YOU", "source": 1, "text": item["answer"], "at": 2}
            self.assertTrue(questions.heard([question, answer], item), item["id"])
            self.assertFalse(questions.heard([question, answer | {"at": 0}], item))
        for invalid in ("", "1", "000", "101", "../"):
            with self.assertRaises(ValueError):
                questions.choose(invalid)

    def test_spoken_answers_do_not_echo_the_prompt(self):
        # The question stays in the transcript. Speech should lead with the
        # explanation, including any necessary assumptions in that sentence.
        for item in questions.BANK:
            with self.subTest(question=item["id"]):
                spoken = item["answer"].strip()
                self.assertNotIn(
                    questions.normalized(item["question"]),
                    questions.normalized(spoken),
                )
                self.assertNotRegex(
                    spoken,
                    r"(?i)^(?:so[, ]+)?(?:you(?:'re|’re| are) asking|you asked|"
                    r"the question (?:is|asks)|to (?:repeat|restate|paraphrase)\b|"
                    r"to answer (?:your|the) question|the interviewer asks)",
                )
                self.assertNotIn("?", spoken)
                self.assertTrue(spoken.endswith("."), spoken)

    def test_fragments_and_similar_prompts(self):
        partial = {
            "role": "INTERVIEWER",
            "source": 0,
            "text": "How do you measure padding waste?",
            "at": 1,
        }
        end = partial | {"at": 2, "text": "In a batch."}
        item = questions.choose("048")
        self.assertIsNone(questions.question([partial], item))
        self.assertEqual(questions.question([partial, end], item), end)
        one, two = questions.BANK[62:64]
        self.assertIsNone(
            questions.question([partial | {"text": one["question"]}], two)
        )
