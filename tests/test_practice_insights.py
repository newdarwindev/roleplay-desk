"""Read-only dashboard projection over synthetic local practice records."""

import base64
import hashlib
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scripts import practice_form, practice_history, practice_insights, practice_report
from src.practice_library import Library

DAY = date(2026, 12, 26)


class PracticeInsightsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.library = Library(self.root / "library")

    def rated_practice(self):
        entry = self.library.scenario({"id": "ai-system-design", "revision": 1})
        return {
            "id": entry["id"],
            "revision": entry["revision"],
            "session_id": "library-0123456789abcdef0123456789abcdef",
            "timezone": "UTC",
            "started_at": "2026-12-26T10:00:00Z",
            "stopped_at": "2026-12-26T10:02:00Z",
            "timing_reviewed": True,
            "intervals": [["candidate", 0, 110]],
            "turns": [
                {
                    "index": 0,
                    "part": 0,
                    "at": 1,
                    "answered_at": 15,
                    "disposition": "keep",
                    "change": None,
                    "rubric_result": "partial",
                },
                {
                    "index": 0,
                    "part": 1,
                    "at": 60,
                    "answered_at": 90,
                    "disposition": "keep",
                    "change": None,
                    "rubric_result": "met",
                },
            ],
        }

    def test_trend_has_seven_consecutive_days_and_distinguishes_empty_from_zero(self):
        practice_form.save(self.library, self.rated_practice())
        result = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        self.assertEqual(
            [point["day"] for point in result["trend"]],
            [
                "2026-12-20",
                "2026-12-21",
                "2026-12-22",
                "2026-12-23",
                "2026-12-24",
                "2026-12-25",
                "2026-12-26",
            ],
        )
        self.assertFalse(result["trend"][0]["available"])
        self.assertIsNone(result["trend"][0]["sessions"])
        self.assertTrue(result["trend"][-1]["available"])
        self.assertEqual(result["trend"][-1]["sessions"], 1)
        self.assertEqual(
            result["trend"][-1]["rubric"], {"met": 1, "partial": 1, "unmet": 0}
        )

    def test_exact_starter_mapping_reports_all_rating_counts_by_topic(self):
        practice_form.save(self.library, self.rated_practice())
        result = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        self.assertEqual(
            result["weak_topics"],
            [
                {
                    "scenario": "ai-system-design",
                    "revision": 1,
                    "question_id": "q1",
                    "topic": "Retrieval and ingestion",
                    "met": 1,
                    "partial": 1,
                    "unmet": 0,
                    "rated": 2,
                }
            ],
        )
        self.assertEqual(result["unmapped_ratings"], 0)

    def test_verified_custom_edition_maps_only_its_exact_question(self):
        entry = self.library.scenario({"id": "ai-system-design", "revision": 1})
        entry["id"] = "custom-scenario"
        entry["title"] = "Custom scenario"
        entry["questions"][0]["topic"] = "Custom recovery boundary"
        with self.library.connection(write=True) as db:
            db.execute(
                "INSERT INTO revisions VALUES (?, ?, ?)",
                (entry["id"], entry["revision"], json.dumps(entry)),
            )
        data = self.rated_practice()
        data["id"] = entry["id"]
        data["revision"] = entry["revision"]
        data["session_id"] = "library-1123456789abcdef0123456789abcdef"
        practice_form.save(self.library, data)
        result = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        self.assertEqual(result["weak_topics"][0]["topic"], "Custom recovery boundary")
        self.assertEqual(result["weak_topics"][0]["scenario"], "custom-scenario")

    def test_present_session_with_no_ratings_returns_zero_not_missing(self):
        data = self.rated_practice()
        for turn in data["turns"]:
            turn.pop("rubric_result")
        practice_form.save(self.library, data)
        result = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        point = result["trend"][-1]
        self.assertTrue(point["available"])
        self.assertEqual(point["rubric"], {"met": 0, "partial": 0, "unmet": 0})

    def test_design_v1_rating_without_matching_library_source_stays_aggregate_only(
        self,
    ):
        report_root = self.root / "library" / "Reports"
        practice_report.ingest(
            report_root, self.root, Path("tests/practice_rubric.json").read_bytes()
        )
        result = practice_insights.insights(self.library, {"day": "2026-12-27"})
        self.assertEqual(result["trend"][-1]["rubric"]["partial"], 1)
        self.assertEqual(result["weak_topics"], [])
        self.assertEqual(result["unmapped_ratings"], 1)

    def test_verified_design_v1_source_maps_to_exact_library_question(self):
        record = json.loads(Path("tests/practice_rubric.json").read_text())
        record["session_id"] = "verified-design-review"
        record["scenario_id"] = "ai-system-design"
        question = record["questions"][0]
        question["question_id"] = "q1"
        question["revisions"][0]["source_ref"] = "library/ai-system-design/r1/q1"
        question["attempts"][0]["attempt_id"] = "starter-q1-attempt"
        report_root = self.root / "library" / "Reports"
        practice_report.ingest(report_root, self.root, json.dumps(record).encode())
        result = practice_insights.insights(self.library, {"day": "2026-12-27"})
        self.assertEqual(result["weak_topics"][0]["topic"], "Retrieval and ingestion")
        self.assertEqual(result["weak_topics"][0]["partial"], 1)
        self.assertEqual(result["unmapped_ratings"], 0)

    def test_source_must_match_scenario_question_and_exact_available_edition(self):
        root = self.root / "library" / "Reports"
        for index, (qid, revision, source) in enumerate(
            (
                ("q1", "r1", "library/other-scenario/r1/q1"),
                ("q1", "r1", "library/ai-system-design/r1/q2"),
                ("q1", "r1", "library/ai-system-design/r2/q1"),
                ("q1", "r2", "library/ai-system-design/r2/q1"),
                ("q7", "r1", "library/ai-system-design/r1/q7"),
            )
        ):
            record = json.loads(Path("tests/practice_rubric.json").read_text())
            record.update(
                session_id=f"missing-edition-{index}", scenario_id="ai-system-design"
            )
            question = record["questions"][0]
            question["question_id"] = qid
            question["revisions"][0].update(source_ref=source, revision_id=revision)
            question["attempts"][0]["revision_id"] = revision
            practice_report.ingest(root, self.root, json.dumps(record).encode())
        result = practice_insights.insights(self.library, {})
        self.assertEqual(result["weak_topics"], [])
        self.assertEqual(result["unmapped_ratings"], 5)
        self.assertEqual(result["trend"][-1]["rubric"]["partial"], 5)

    def test_reads_only_the_requested_day_and_rechecks_on_open(self):
        root = self.root / "library" / "Reports"
        first, _ = practice_report.daily(root, DAY, "UTC")
        practice_report.daily(root, date(2026, 12, 27))
        with patch.object(
            practice_insights, "_verified_pdf", wraps=practice_insights._verified_pdf
        ) as verify:
            selected = practice_insights.insights(
                self.library, {"day": DAY.isoformat()}
            )
            self.assertTrue(selected["revisions"][0]["verified"])
            verify.assert_called_once()
            self.assertEqual(verify.call_args.args[1]["file_ref"], first.name)
        first.write_bytes(b"%PDF-1.7\\nchanged after listing\\n%%EOF")
        with self.assertRaisesRegex(ValueError, "failed verification"):
            practice_insights.open_pdf(
                self.library, {"day": DAY.isoformat(), "revision": 1}
            )

    def test_initialized_history_without_sessions_has_no_ratings_or_exports(self):
        with practice_history.database(self.root / "library" / "Reports"):
            pass
        empty = practice_insights.insights(self.library, {})
        self.assertEqual(empty["days"], [])
        self.assertTrue(all(point["rubric"]["met"] is None for point in empty["trend"]))
        self.assertEqual(empty["revisions"], [])

    def test_imported_practice_day_is_selectable_without_a_saved_pdf(self):
        report_root = self.root / "library" / "Reports"
        practice_report.ingest(
            report_root,
            self.root,
            Path("tests/practice_rubric.json").read_bytes(),
        )
        result = practice_insights.insights(self.library, {})
        self.assertEqual(result["day"], "2026-12-27")
        self.assertEqual(result["days"], ["2026-12-27"])
        self.assertEqual(result["revisions"], [])

    def test_non_practice_report_modes_remain_in_day_options(self):
        record = {
            "mode": "longer",
            "session_id": "longer-session",
            "scenario_id": "sample",
            "timezone": "UTC",
            "started_at": "2026-12-25T10:00:00Z",
            "stopped_at": "2026-12-25T10:05:00Z",
            "timing_reviewed": True,
            "intervals": [],
            "questions": [],
        }
        prepared = practice_history.prepare(record)
        report_root = self.root / "library" / "Reports"
        with practice_history.database(report_root) as db:
            practice_history.store_session(db, prepared)
        result = practice_insights.insights(self.library, {})
        self.assertEqual(result["day"], "2026-12-25")
        self.assertEqual(result["days"], ["2026-12-25"])

    def test_early_calendar_date_cannot_underflow_the_week(self):
        for data in ({"day": "0001-01-01"}, {"day": "0001-01-06"}):
            with (
                self.subTest(data=data),
                self.assertRaisesRegex(ValueError, "on or after 0001-01-07"),
            ):
                practice_insights.insights(self.library, data)

    def test_report_revisions_include_original_and_open_only_verified_bytes(self):
        report_root = self.root / "library" / "Reports"
        original, _ = practice_report.daily(report_root, DAY, "UTC")
        practice_form.save(self.library, self.rated_practice())
        later, _ = practice_report.daily(report_root, DAY)
        self.assertNotEqual(original, later)

        before = hashlib.sha256(
            (report_root / "practice.sqlite3").read_bytes()
        ).hexdigest()
        result = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        self.assertEqual(result["days"], ["2026-12-26"])
        revisions = result["revisions"]
        self.assertEqual([row["revision"] for row in revisions], [1, 2])
        self.assertTrue(revisions[0]["original"])
        self.assertTrue(all(row["verified"] for row in revisions))

        response = practice_insights.open_pdf(
            self.library, {"day": DAY.isoformat(), "revision": 1}
        )
        self.assertEqual(response["pdf"], original.name)
        self.assertEqual(base64.b64decode(response["content"]), original.read_bytes())
        after = hashlib.sha256(
            (report_root / "practice.sqlite3").read_bytes()
        ).hexdigest()
        self.assertEqual(before, after)

    def test_corrupt_and_symlinked_pdf_revisions_are_not_opened(self):
        report_root = self.root / "library" / "Reports"
        report_root.mkdir(mode=0o700, parents=True)
        path, _ = practice_report.daily(report_root, DAY, "UTC")
        path.write_bytes(b"not the saved PDF")
        response = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        self.assertFalse(response["revisions"][0]["verified"])
        with self.assertRaisesRegex(ValueError, "failed verification"):
            practice_insights.open_pdf(
                self.library, {"day": DAY.isoformat(), "revision": 1}
            )

        path.unlink()
        path.symlink_to(self.root / "outside.pdf")
        response = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        self.assertFalse(response["revisions"][0]["verified"])

    def test_missing_history_returns_unavailable_points_without_creating_files(self):
        result = practice_insights.insights(self.library, {"day": DAY.isoformat()})
        self.assertEqual(len(result["trend"]), 7)
        self.assertTrue(all(point["sessions"] is None for point in result["trend"]))
        self.assertFalse((self.root / "library" / "Reports").exists())

    def test_pdf_selector_rejects_traversal_and_non_integer_revision(self):
        for data in (
            {"day": "../x", "revision": 1},
            {"day": DAY.isoformat(), "revision": True},
            {"day": DAY.isoformat(), "revision": 0},
            {"day": DAY.isoformat(), "revision": 1, "file": "../x"},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                practice_insights.open_pdf(self.library, data)


if __name__ == "__main__":
    unittest.main()
