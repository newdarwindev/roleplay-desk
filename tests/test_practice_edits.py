"""Fictional report requests, reviewed revisions and historical PDFs."""

import json
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scripts import practice_form as form
from scripts import practice_history as history
from scripts import practice_report as reports
from src.practice_library import GENERIC, Library


def payload(seq=1, revision=1, kind="wording", index=0, part=0):
    return {
        "id": GENERIC,
        "revision": revision,
        "session_id": f"library-{seq:032x}",
        "timezone": "UTC",
        "started_at": f"2026-12-27T{seq:02d}:00:00Z",
        "stopped_at": f"2026-12-27T{seq:02d}:02:00Z",
        "timing_reviewed": True,
        "intervals": [["interviewer", 0, 20], ["candidate", 20, 70]],
        "turns": [
            {
                "index": index,
                "part": part,
                "at": 1,
                "answered_at": 20,
                "disposition": "scrap" if kind == "scrap" else "revise",
                "change": {
                    "kind": kind,
                    "at": 75,
                    "reason": "Make the failure case explicit.",
                },
            }
        ],
    }


class EditsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = Library(self.root)
        self.reports = self.root / "Reports"

    def save(self, record):
        result = form.save(self.library, record)
        return self.reports / result["pdf"]

    def send(self, record, qid="q1"):
        ref = {"session_id": record["session_id"], "question_id": qid}
        return form.send_change(self.library, ref)["id"]

    def edition(self, number):
        return self.library.scenario({"id": GENERIC, "revision": number})

    def daily(self):
        return reports.daily(self.reports, date(2026, 12, 27))

    def changes(self):
        return self.daily()[1]["evidence"]["changes"]

    def approve(self, sid, prompt, revision=1, part=0):
        return self.library.review(
            {
                "action": "edit",
                "suggestion": sid,
                "revision": revision,
                "part": part,
                "prompt": prompt,
                "answer": "Check every cited document against the edition in the request.",
            }
        )

    def test_saved_days_use_local_request_date_and_show_only_unsent_items(self):
        earlier = payload(1, index=1, part=2)
        later = payload(2, kind="scrap")
        for record in (earlier, later):
            record["timezone"] = "Asia/Tbilisi"
        later["started_at"] = "2026-12-27T20:00:00Z"
        later["stopped_at"] = "2026-12-27T20:02:00Z"
        first, second = self.save(earlier), self.save(later)
        originals = [p.read_bytes() for p in (first, second)]
        with patch("scripts.practice_pdf.render", side_effect=AssertionError):
            current = form.saved_changes(Library(self.root), {})
            self.assertEqual(current["days"], ["2026-12-28", "2026-12-27"])
            self.assertEqual(current["day"], "2026-12-28")
            (item,) = current["items"]
            self.assertEqual(item["request"], "Replace discarded question")
            older = form.saved_changes(self.library, {"day": "2026-12-27"})
            (follow,) = older["items"]
            self.assertEqual(follow["question_id"], "q2-follow-2")
            self.assertEqual(
                follow["question"],
                self.edition(1)["questions"][1]["followUps"][1]["prompt"],
            )
            self.assertEqual(self.library.queue(), [])
            self.send(earlier, follow["question_id"])
            self.assertEqual(
                form.saved_changes(self.library, {})["days"], ["2026-12-28"]
            )
            self.assertEqual(
                form.saved_changes(self.library, {"day": "2026-12-27"})["items"], []
            )
        self.assertEqual([p.read_bytes() for p in (first, second)], originals)

    def test_saved_list_ignores_corrected_unrelated_or_missing_originals(self):
        record = payload()
        self.save(record)
        self.assertEqual(len(form.saved_changes(self.library, {})["items"]), 1)
        saved = (self.reports / "practice.sqlite3").read_bytes()
        for sql in [
            "UPDATE question_revisions SET source_ref='fixture/unrelated'",
            "UPDATE sessions SET session_id='another-practice'",
            "UPDATE sessions SET scenario_id='absent'",
            "UPDATE sessions SET mode='short'",
            "UPDATE sessions SET revision=2",
            "UPDATE change_events SET event_id='other'",
        ]:
            with self.subTest(sql=sql):
                (self.reports / "practice.sqlite3").write_bytes(saved)
                with history.database(self.reports) as db:
                    db.execute(sql)
                self.assertEqual(form.saved_changes(self.library, {})["days"], [])
                with self.assertRaises(ValueError):
                    self.send(record)
        self.assertEqual(self.library.queue(), [])

    def test_restored_report_with_a_decision_cannot_be_queued_a_second_time(self):
        record = payload()
        self.save(record)
        sid = self.send(record)
        self.approve(sid, "How would the index track multiple manuals?")
        self.daily()
        self.assertEqual(self.send(record), sid)
        copy = self.root / "new-home"
        library = Library(copy)
        shutil.copytree(self.reports, copy / "Reports")
        self.assertEqual(form.saved_changes(library, {})["items"], [])
        with self.assertRaisesRegex(ValueError, "already has a saved decision"):
            form.send_change(
                library, {"session_id": record["session_id"], "question_id": "q1"}
            )
        self.assertEqual(library.queue(), [])

    def test_saved_list_rejects_links_to_other_history(self):
        self.save(payload())
        target = self.reports.rename(self.root / "copy")
        self.reports.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "original local"):
            form.saved_changes(self.library, {})

    def test_repeat_edits_track_the_actual_edition_and_never_rewrite_the_first_pdf(
        self,
    ):
        first = payload()
        original = self.save(first)
        initial_bytes = original.read_bytes()
        self.approve(self.send(first), "Which manual should a versioned index cite?")
        second = payload(2, 2, "difficulty")
        self.save(second)
        self.approve(
            self.send(second), "What if the latest manual disappears mid-request?", 2
        )
        pdf, metrics = self.daily()
        changes = metrics["evidence"]["changes"]
        self.assertEqual([c["review"]["result_revision"] for c in changes], [2, 3])
        self.assertEqual([c["old_revision"] for c in changes], ["r1", "r2"])
        self.assertEqual(self.save(first), pdf)
        self.assertEqual(original.read_bytes(), initial_bytes)
        self.assertEqual(
            self.edition(2)["questions"][0]["prompt"],
            "Which manual should a versioned index cite?",
        )
        if shutil.which("pdftotext"):
            text = subprocess.check_output(
                ["pdftotext", "-layout", str(pdf), "-"], text=True
            )
            for label in ("r1 to r2", "r2 to r3", "Make the failure case explicit."):
                self.assertIn(label, text)

    def test_identical_reasons_in_one_session_keep_independent_decisions(self):
        record = payload()
        turn = record["turns"][0]
        # The same prompt number and reason can describe a main question and
        # two separate follow-ups. Send only two, in reverse order.
        for part in (1, 2):
            record["turns"].append(
                dict(
                    turn,
                    part=part,
                    at=75 + part * 10,
                    answered_at=77 + part * 10,
                    change=dict(turn["change"], at=80 + part * 10),
                )
            )
        self.save(record)
        follow = self.send(record, "q1-follow-2")
        main = self.send(record)
        with self.assertRaises(ValueError):
            self.library.review(
                {"action": "merge", "suggestion": follow, "target": main}
            )
        self.library.review({"action": "reject", "suggestion": main})
        self.approve(follow, "What about inconsistent versions?", part=2)
        changes = {c["event_id"]: c for c in self.changes()}
        self.assertNotIn("review", changes["q1-follow-1"])
        self.assertEqual(changes["q1"]["review"]["status"], "rejected")
        self.assertIsNone(changes["q1"]["review"]["result_revision"])
        linked = changes["q1-follow-2"]["review"]
        self.assertEqual(
            (linked["suggestion"], linked["edited_part"], linked["result_revision"]),
            (follow, 2, 2),
        )
        before, after = (self.edition(rev)["questions"][0] for rev in (1, 2))
        self.assertEqual(before["prompt"], after["prompt"])
        self.assertEqual(before["followUps"][0], after["followUps"][0])
        self.assertEqual(
            after["followUps"][1]["prompt"], "What about inconsistent versions?"
        )

    def test_unrelated_suggestions_and_arbitrary_paths_are_rejected(self):
        record = payload()
        self.save(record)
        self.send(record)
        sid = self.library.suggest(
            {
                "id": "ai-system-design",
                "revision": 1,
                "index": 0,
                "part": 0,
                "request": "Fictional variation.",
            }
        )["id"]
        bad = [
            {"action": "merge", "suggestion": 1, "target": sid},
            {"action": "merge", "suggestion": sid, "target": 1},
            {
                "action": "revise",
                "suggestion": 1,
                "id": "ai-system-design",
                "revision": 1,
            },
            {"action": "edit", "suggestion": sid, "id": GENERIC, "revision": 1},
        ]
        for attempt in bad:
            with self.assertRaises(ValueError):
                self.library.review(attempt)
        for attempt in (
            {"suggestion": sid},
            {"suggestion": 1, "path": "../private.pdf"},
        ):
            with self.assertRaises(ValueError):
                form.refresh(self.library, attempt)
        with self.assertRaises(ValueError):
            self.approve(1, self.edition(1)["questions"][0]["prompt"])
        self.assertEqual(self.library.catalog()["pending"], 2)

    def test_atomic_rollback_and_concurrent_retries(self):
        record = payload()
        with (
            patch("scripts.practice_pdf.render", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            self.save(record)
        self.assertEqual(self.library.queue(), [])
        self.assertEqual(list(self.reports.glob("*.pdf")), [])
        with self.assertRaises(ValueError):
            self.send(record)
        with ThreadPoolExecutor(max_workers=3) as pool:
            files = list(pool.map(self.save, [record] * 3))
            self.assertEqual(len(set(files)), 1)
            self.assertEqual(self.library.queue(), [])
            self.assertEqual(list(pool.map(self.send, [record] * 3)), [1, 1, 1])
        self.assertEqual(len(self.library.queue()), 1)
        self.assertEqual(self.changes()[0]["review"]["suggestion"], 1)
        with history.database(self.reports) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM sessions").fetchone()[0], 1
            )
            metrics = db.execute(
                "SELECT metrics_json FROM daily_reports ORDER BY report_revision"
            ).fetchall()
            self.assertEqual(len(metrics), 2)
            self.assertNotIn(
                "review", json.loads(metrics[0][0])["evidence"]["changes"][0]
            )
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        with self.library.connection() as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
