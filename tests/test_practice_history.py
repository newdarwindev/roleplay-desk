"""Practice-only ingestion and SQL rollups, using fictional sessions."""

import json
import tempfile
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path

from scripts import practice_history as history
from scripts import practice_report as reports
from tests.practice_week import TARGET, reply, request, script, session, week

DAY = date(2026, 12, 26)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "Reports"
        self.home = Path(folder.name) / "Movies"

    def ingest(self, data):
        return reports.ingest(self.root, self.home, json.dumps(data).encode())

    def snapshot(self, day=DAY):
        with history.database(self.root) as db:
            return history.snapshot(db, day)

    def test_synthetic_week_has_known_weighted_daily_and_weekly_results(self):
        self.ingest(week())
        report = self.snapshot()
        days, total = report["days"], report["week"]
        self.assertEqual(
            [r["active_seconds"] / 60 for r in days], [20, 32, 0, 45, 28, 39, 47]
        )
        self.assertEqual([r["correct"] for r in days], [7, 8, 0, 8, 7, 9, 15])
        self.assertIsNone(days[2]["accuracy"])
        self.assertIsNone(days[2]["wer"])
        self.assertAlmostEqual(days[-2]["accuracy"], 0.9)
        today = days[-1]
        self.assertEqual(
            [today[k] for k in history.TIMES], [52 * 60, 47 * 60, 34 * 60 + 15]
        )
        self.assertEqual(today["retained_questions"], 3)
        self.assertEqual(today["discarded_questions"], 1)
        self.assertEqual(today["retained_attempts"], 4)
        self.assertEqual(today["discarded_attempts"], 1)
        self.assertEqual(today["excluded"], 3)
        self.assertEqual(today["scored"], 2)
        self.assertEqual(
            today["exclusions"],
            {"discarded": 1, "free_form": 1, "missing_transcript": 1},
        )
        self.assertEqual(
            today["changes"],
            {"wording": 1, "difficulty": 1, "follow_up": 1, "scrap": 1},
        )
        self.assertEqual([today[k] for k in history.COUNTS], [16, 15, 1, 0, 1])
        self.assertEqual(today["accuracy"], 15 / 16)
        self.assertEqual(today["wer"], 2 / 16)
        self.assertEqual(total["sessions"], 6)
        self.assertEqual(total["active_seconds"], 211 * 60)
        self.assertEqual(total["speaking_seconds"], 9135)
        self.assertEqual(total["accuracy"], 54 / 66)
        self.assertEqual(total["wer"], 13 / 66)
        self.assertEqual(total["excluded"], 3)
        self.assertEqual(len(report["evidence"]["changes"]), 4)

    def test_reviewed_revision_named_requested_is_not_a_form_placeholder(self):
        record = session()
        question = record["questions"][0]
        question.update(
            disposition="revise",
            changes=[request("edit", 120, "wording", "v1", "requested", "Clarify.")],
        )
        revision = script("requested")
        revision["source_ref"] = "lesson/v1/request"
        question["revisions"].append(revision)
        self.ingest(record)
        row = self.snapshot()["evidence"]["questions"][0]
        self.assertEqual(row["final_revision"], "requested")
        self.assertNotIn("request_from", row)

    def test_revisions_preserve_original_and_exclude_all_scrapped_attempts(self):
        record = week()[-1]
        self.ingest(record)
        with history.database(self.root) as db:
            attempts = db.execute(
                "SELECT revision_id,correct,ref_words,insertions FROM attempts WHERE question_id='cache' ORDER BY attempted_at"
            )
            self.assertEqual(
                list(map(tuple, attempts)), [("v1", 9, 10, 0), ("v2", 6, 6, 1)]
            )
            event = db.execute(
                "SELECT old_revision,new_revision,disposition,reason,requested_at FROM change_events WHERE event_id='rewrite'"
            ).fetchone()
            self.assertEqual(
                tuple(event),
                (
                    "v1",
                    "v2",
                    "revise",
                    "Focus on the cost of retries.",
                    "2026-12-26T12:59:00+00:00",
                ),
            )
            self.assertEqual(
                db.execute(
                    "SELECT rubric_result FROM attempts WHERE attempt_id='discussion'"
                ).fetchone()[0],
                "partial",
            )
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        question = record["questions"][0]
        question["disposition"] = "scrap"
        question["changes"].append(
            request("reject", 1100, "scrap", "v2", None, "Remove this topic.")
        )
        record["correction"] = {
            "replaces": 1,
            "reason": "Apply final question decision",
        }
        self.assertEqual(self.ingest(record), {"demo-26": 2})
        day = self.snapshot()["days"][-1]
        self.assertEqual(day["active_seconds"], 47 * 60)
        self.assertEqual(day["ref_words"], 0)
        self.assertEqual(day["discarded_attempts"], 3)
        self.assertEqual(day["discarded_questions"], 2)
        self.assertIsNone(day["accuracy"])
        self.assertIsNone(day["wer"])
        with history.database(self.root) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM sessions").fetchone()[0], 2
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM current_sessions").fetchone()[0], 1
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM attempts WHERE scorable").fetchone()[
                    0
                ],
                2,
            )
            self.assertEqual(
                db.execute("SELECT correction_reason FROM current_sessions").fetchone()[
                    0
                ],
                "Apply final question decision",
            )

    def test_missing_uncertain_free_form_and_unreviewed_are_unscored(self):
        row = session()
        q = row["questions"][0]
        q["attempts"] = [
            reply("missing", None),
            reply("uncertain", TARGET) | {"reliable": False, "confidence": 0.2},
            {
                "attempt_id": "unknown",
                "revision_id": "v1",
                "transcript": TARGET,
                "at": 15,
            },
        ]
        row["questions"].extend(
            [
                dict(
                    q,
                    question_id="unreviewed",
                    revisions=[script("v1") | {"reviewed": False}],
                    attempts=[reply("unchecked", TARGET)],
                ),
                dict(
                    q,
                    question_id="unscripted",
                    revisions=[script("v1", None)],
                    attempts=[reply("noscript", TARGET)],
                ),
                dict(
                    q,
                    question_id="free",
                    revisions=[
                        {"revision_id": "v1", "kind": "free-form", "source_ref": "case"}
                    ],
                    attempts=[reply("free", TARGET)],
                ),
            ]
        )
        self.ingest(row)
        data = self.snapshot()
        self.assertEqual(
            data["days"][-1]["exclusions"],
            {
                "missing_transcript": 1,
                "unreliable_transcript": 2,
                "unreviewed_reference": 1,
                "missing_reference": 1,
                "free_form": 1,
            },
        )
        for a in data["evidence"]["attempts"]:
            for key in (*history.COUNTS, "accuracy", "wer"):
                self.assertIsNone(a[key])
        self.assertIsNone(data["week"]["wer"])
        self.assertIsNone(data["week"]["accuracy"])

    def test_reimport_order_and_identical_duplicate_ids_do_not_change_totals(self):
        record = week()[-1]
        self.ingest(record)
        expected = self.snapshot()
        record["intervals"] *= 2
        record["intervals"].reverse()
        record["questions"].reverse()
        for question in record["questions"]:
            for k in ("revisions", "attempts", "changes"):
                question.setdefault(k, []).reverse()
                question[k] *= 2
        record["questions"] *= 2
        self.assertEqual(self.ingest([record, record]), {"demo-26": 1})
        self.assertEqual(self.snapshot(), expected)
        other = deepcopy(record)
        other["questions"][-1] = deepcopy(other["questions"][-1])
        other["questions"][-1]["attempts"].append(reply("extra", TARGET))
        with self.assertRaisesRegex(ValueError, "Conflicting duplicate"):
            self.ingest(other)
        self.assertEqual(self.snapshot(), expected)

    def test_replacement_is_explicit_and_stale_writes_roll_back_the_whole_batch(self):
        first = session()
        self.ingest(first)
        revised = session(errors=2)
        with self.assertRaisesRegex(ValueError, "correction"):
            self.ingest([session(day=25), revised])
        self.assertEqual(self.snapshot()["week"]["sessions"], 1)
        revised["correction"] = {
            "replaces": 1,
            "reason": "Checked recognition manually",
        }
        self.assertEqual(self.ingest(revised), {"demo-26": 2})
        self.assertEqual(self.ingest(revised), {"demo-26": 2})
        with self.assertRaisesRegex(ValueError, "latest revision"):
            self.ingest(first | {"correction": revised["correction"]})
        with self.assertRaisesRegex(ValueError, "missing session"):
            self.ingest(session(day=20) | {"correction": revised["correction"]})
        self.assertEqual(self.snapshot()["week"]["correct"], 8)

    def test_one_zone_per_history_and_exact_midnight_split(self):
        record = session()
        record.update(
            started_at="2026-12-25T19:58:00Z",
            stopped_at="2026-12-25T20:02:00+00:00",
            intervals=[
                ["interviewer", 0, 90],
                ["candidate", 60, 240],
                ["pause", 110, 130],
            ],
        )
        record["questions"][0]["attempts"].append(reply("second", TARGET, 120))
        self.ingest(record)
        data = self.snapshot()
        previous, today = data["days"][-2:]
        for day in (previous, today):
            self.assertEqual(day["sessions"], 1)
            self.assertEqual(day["elapsed_seconds"], 120)
            self.assertEqual(day["active_seconds"], 110)
            self.assertEqual(day["retained_questions"], 1)
            self.assertEqual(day["retained_attempts"], 1)
        self.assertEqual(previous["speaking_seconds"], 50)
        self.assertEqual(today["speaking_seconds"], 110)
        self.assertEqual(data["week"]["sessions"], 1)
        self.assertEqual(today["correct"], 10)
        with self.assertRaisesRegex(ValueError, "same IANA"):
            self.ingest(session(day=24) | {"timezone": "UTC"})

    def test_real_unreviewed_and_ambiguous_records_fail_closed(self):
        for bad in [
            {"mode": "real"},
            {"mode": "manual"},
            {"mode": "unknown"},
            {"mode": "short"},
            {"mode": "longer"},
            {"profile": {"mode": "real"}},
            {"timing_reviewed": False},
            {"timing_reviewed": 1},
            {"session_id": "20261226-130000-000"},
            {"session_id": "../bad"},
            {"timezone": "Nowhere/Invalid"},
            {"started_at": "2026-12-26T10:00:00"},
            {"stopped_at": "2026-12-25T10:00:00Z"},
            {"intervals": [["candidate", 0, float("inf")]]},
            {"intervals": [["idle", True, 10]]},
            {"intervals": [["other", 0, 1]]},
            {"correction": {"replaces": 1, "reason": " "}},
        ]:
            with self.subTest(fields=bad), self.assertRaises(ValueError):
                self.ingest(session() | bad)
        for payload in (
            b'{"mode":"real","mode":"practice"}',
            b"[]",
            b"{}",
            b"not json",
        ):
            with self.assertRaises(ValueError):
                reports.ingest(self.root, self.home, payload)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.home.exists())

    def test_rejects_conflicts_and_invalid_revision_chains(self):
        base = week()[-1]
        q = base["questions"][0]
        for problem in (
            {"disposition": "keep"},
            {"disposition": None},
            {"changes": []},
            {"revisions": []},
            {"attempts": [reply("first", "text", 999, "v1")]},
            {"attempts": [reply("first", "text", 1, "v2")]},
            {"attempts": [reply("x", "word", -1)]},
            {"attempts": [reply("x", "word"), reply("x", "changed")]},
            {"attempts": [reply("x", "word") | {"confidence": -1}]},
            {"attempts": [reply("x", "word") | {"rubric_result": "met"}]},
            {"changes": [request("a", 10, "scrap", "v1", "v2", "bad scrap")]},
            {"changes": [request("a", 10, "wording", "v1", "v1", "revision repeats")]},
            {"changes": [request("a", 10, "other", "v1", "v2", "unknown kind")]},
            {"changes": [request("a", 10, "wording", "v1", "v2", "")]},
            {"at": 200},
        ):
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                self.ingest(base | {"questions": [q | problem]})
        self.assertFalse(self.root.exists())

    def test_database_is_private_speech_free_and_distinct_from_the_recorder(self):
        record = session()
        question = record["questions"][0]
        question["attempts"][0]["transcript"] = "SYNTHETIC_SPEECH_MARKER"
        question["revisions"][0]["variants"] = {"cache": ["SYNTHETIC_VARIANT"]}
        self.ingest(record)
        dbpath = self.root / "practice.sqlite3"
        self.assertEqual(dbpath.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertFalse(self.home.exists())
        for text in ("SYNTHETIC_SPEECH_MARKER", "SYNTHETIC_VARIANT", TARGET):
            self.assertNotIn(text.encode(), dbpath.read_bytes())
        with history.database(self.root) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            db.execute("PRAGMA user_version=2")
        with (
            self.assertRaisesRegex(ValueError, "Unsupported"),
            history.database(self.root),
        ):
            self.fail("Unexpected history format")

    def test_overlapping_sessions_keep_elapsed_but_union_practice_after_pauses(self):
        first = session() | {"intervals": [["candidate", 0, 100], ["pause", 45, 65]]}
        second = session() | {
            "session_id": "other",
            "intervals": [["interviewer", 20, 60], ["candidate", 80, 120]],
        }
        self.ingest([first, second])
        total = self.snapshot()["days"][-1]
        self.assertEqual(total["sessions"], 2)
        self.assertEqual(total["elapsed_seconds"], 2 * 52 * 60)
        self.assertEqual(total["active_seconds"], 115)
        self.assertEqual(total["speaking_seconds"], 100)

    def test_transcript_correction_with_identical_counts_still_has_provenance(self):
        original = session()
        a = original["questions"][0]["attempts"][0]
        a["transcript"] = "wrong word"
        self.ingest(original)
        a["transcript"] = "different sound"
        with self.assertRaisesRegex(ValueError, "correction"):
            self.ingest(original)
        original["correction"] = {"replaces": 1, "reason": "Rechecked two words"}
        self.assertEqual(self.ingest(original), {"demo-26": 2})
        with history.database(self.root) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(DISTINCT signature) FROM sessions").fetchone()[
                    0
                ],
                2,
            )
            self.assertEqual(
                db.execute("SELECT COUNT(DISTINCT wer) FROM attempts").fetchone()[0], 1
            )
