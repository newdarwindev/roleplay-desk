"""Synthetic checks for optional manual rubric ratings in library reports."""

import base64
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts import practice_form
from scripts import practice_history as history
from src.practice_library import Library


class PracticeFormRubricTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.library = Library(self.root / "library")
        self.entry = self.library.scenario({"id": "ai-system-design", "revision": 1})

    def turn(self, index, part, at, answered_at, **optional):
        return {
            "index": index,
            "part": part,
            "at": at,
            "answered_at": answered_at,
            "disposition": "keep",
            "change": None,
            **optional,
        }

    def payload(self, turns):
        return {
            "id": self.entry["id"],
            "revision": self.entry["revision"],
            "session_id": "library-0123456789abcdef0123456789abcdef",
            "timezone": "UTC",
            "started_at": "2026-12-26T10:00:00Z",
            "stopped_at": "2026-12-26T10:02:00Z",
            "timing_reviewed": True,
            "intervals": [["candidate", 0, 110]],
            "turns": turns,
        }

    def test_ratings_are_versioned_persisted_as_free_form_and_rendered(self):
        turns = [
            self.turn(0, 0, 1, 15, rubric_result="met"),
            self.turn(0, 1, 60, 90, rubric_result="partial"),
        ]
        payload = self.payload(turns)
        first = practice_form.save(self.library, payload)
        repeated = practice_form.save(self.library, payload)
        self.assertEqual(repeated, first)

        report_root = self.root / "library" / "Reports"
        pdf = report_root / first["pdf"]
        content = base64.b64decode(first["content"], validate=True)
        self.assertEqual(pdf.read_bytes(), content)
        self.assertTrue(content.startswith(b"%PDF-"))
        with history.database(report_root) as db:
            rows = db.execute(
                """SELECT q.question_id, qr.rubric_version, a.rubric_result,
                          a.scorable, a.exclusion, a.wer
                   FROM questions q
                   JOIN question_revisions qr USING(input_id, question_id)
                   JOIN attempts a USING(input_id, question_id, revision_id)
                   ORDER BY q.question_id"""
            ).fetchall()
            self.assertEqual(
                [tuple(row) for row in rows],
                [
                    ("q1", rows[0][1], "met", 0, "free_form", None),
                    ("q1-follow-1", rows[1][1], "partial", 0, "free_form", None),
                ],
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM sessions").fetchone()[0], 1
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM attempts").fetchone()[0], 2
            )
            data = history.snapshot(db, date(2026, 12, 26))
            evidence = {row["question_id"]: row for row in data["evidence"]["attempts"]}
            self.assertEqual(evidence["q1"]["rubric_result"], "met")
            self.assertEqual(evidence["q1-follow-1"]["rubric_result"], "partial")

        versions = {row["question_id"]: row["rubric_version"] for row in rows}
        self.assertTrue(all(len(version) <= 64 for version in versions.values()))
        self.assertTrue(
            all(
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", version)
                for version in versions.values()
            )
        )
        self.assertNotEqual(versions["q1"], versions["q1-follow-1"])
        rebuilt = [practice_form._turn(self.entry, turn) for turn in turns]
        self.assertEqual(
            [question["revisions"][0]["rubric_version"] for question in rebuilt],
            [versions["q1"], versions["q1-follow-1"]],
        )

        if shutil.which("pdftotext"):
            text = subprocess.check_output(["pdftotext", str(pdf), "-"], text=True)
            self.assertIn("Rubric rating met", text)
            self.assertIn("Rubric rating partial", text)
            self.assertIn("Free-form", text)
            self.assertIn("WER", text)
            self.assertIn("N/A", text)

    def test_omitted_or_cleared_rating_creates_no_rubric_metadata(self):
        turns = [
            self.turn(0, 0, 1, 15),
            self.turn(0, 1, 60, 90),
        ]
        result = practice_form.save(self.library, self.payload(turns))
        self.assertTrue(base64.b64decode(result["content"]).startswith(b"%PDF-"))
        with history.database(self.root / "library" / "Reports") as db:
            rows = db.execute(
                """SELECT qr.rubric_version, a.rubric_result
                   FROM question_revisions qr JOIN attempts a
                   USING(input_id, question_id, revision_id)"""
            ).fetchall()
            self.assertEqual([tuple(row) for row in rows], [(None, None), (None, None)])

    def test_rejects_invalid_or_ineligible_ratings_and_forged_versions(self):
        valid = self.turn(0, 0, 1, 15, rubric_result="met")
        for bad in (
            {"rubric_result": ""},
            {"rubric_result": None},
            {"rubric_result": "great"},
            {"rubric_result": 1},
            {"rubric_version": "rubric-client-choice"},
            {"answered_at": None},
            {"disposition": "scrap"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                practice_form._turn(self.entry, valid | bad)


if __name__ == "__main__":
    unittest.main()
