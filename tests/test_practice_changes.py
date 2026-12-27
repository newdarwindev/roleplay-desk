"""Fictional reports and explicit review of individual saved requests."""

import base64
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from scripts import practice_form as form
from scripts import practice_history as history
from scripts.practice_report import daily
from src.practice_library import Library
from tests.practice_week import session, week


class RequestTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "Practice"
        self.root = self.home / "Reports"
        self.library = Library(self.home)
        self.original = self.scenario(1)

    def scenario(self, revision):
        return self.library.scenario({"id": "ai-system-design", "revision": revision})

    def save(self, ordinal=1, kind="wording", *, part=0, revision=1):
        sid = f"library-{ordinal:032x}"
        turn = {
            "index": 0,
            "part": part,
            "at": 1,
            "answered_at": 10,
            "disposition": "scrap" if kind == "scrap" else "revise",
            "change": {
                "kind": kind,
                "reason": "Use a fictional parts catalog.",
                "at": 40,
            },
        }
        if kind != "scrap":
            turn["rubric_result"] = "met"
        data = {
            "id": self.original["id"],
            "revision": revision,
            "session_id": sid,
            "timezone": "UTC",
            "started_at": "2026-12-26T12:00:00Z",
            "stopped_at": "2026-12-26T12:01:00Z",
            "timing_reviewed": True,
            "intervals": [["candidate", 10, 35]],
            "turns": [turn],
        }
        form.save(self.library, data)
        return {
            "session_id": sid,
            "question_id": "q1" + (f"-follow-{part}" if part else ""),
        }

    def send(self, ref):
        return form.send_change(self.library, ref)["id"]

    def decision(self, sid, action, **edits):
        return self.library.review(dict(suggestion=sid, action=action, **edits))

    def approve(self, sid, revision=1, part=0):
        return self.decision(
            sid,
            "edit",
            revision=revision,
            part=part,
            prompt=f"How would you check catalog revision {revision}?",
            answer="Check each retrieved passage against its version.",
        )

    def refresh(self, sid):
        result = form.refresh(self.library, {"suggestion": sid})
        path = self.root / result["pdf"]
        self.assertEqual(
            path.read_bytes(), base64.b64decode(result["content"], validate=True)
        )
        return path

    def changes(self):
        with history.database(self.root) as db:
            row = db.execute(
                "SELECT metrics_json FROM daily_reports ORDER BY report_revision DESC LIMIT 1"
            ).fetchone()
            return json.loads(row[0])["evidence"]["changes"]

    def test_opt_in_idempotence_approval_and_immutable_reports(self):
        ref = self.save()
        self.assertEqual(self.library.queue(), [])
        self.assertNotIn("review", self.changes()[0])
        (original_pdf,) = self.root.glob("*.pdf")
        before = original_pdf.read_bytes()
        with ThreadPoolExecutor(max_workers=3) as pool:
            ids = list(pool.map(self.send, [ref] * 3))
        sid = ids[0]
        self.assertEqual(ids, [sid] * 3)
        (item,) = Library(self.home).queue()
        self.assertEqual(item["question"], self.original["questions"][0]["prompt"])
        self.assertEqual(item["rationale"], "Use a fictional parts catalog.")
        self.assertNotIn("signature", item["edit"])
        self.assertIsNone(item["result_revision"])
        requested_pdf = self.refresh(sid)
        self.assertNotEqual(original_pdf, requested_pdf)
        self.assertEqual(self.changes()[0]["review"]["status"], "pending")
        self.assertIsNone(self.changes()[0]["review"]["result_revision"])
        request_bytes = requested_pdf.read_bytes()
        self.assertEqual(self.approve(sid)["revision"], 2)
        self.assertEqual(self.send(ref), sid)
        self.assertEqual(self.scenario(1), self.original)
        current = self.scenario(2)
        self.assertEqual(current["questions"][1:], self.original["questions"][1:])
        self.assertTrue(current["questions"][0]["edited"])
        self.assertNotIn("sketch", current["questions"][0])
        self.assertEqual(self.library.catalog()["pending"], 0)
        resolved = self.refresh(sid)
        self.assertEqual(self.refresh(sid), resolved)
        self.assertEqual(len(list(self.root.glob("*.pdf"))), 3)
        self.assertEqual(original_pdf.read_bytes(), before)
        self.assertEqual(requested_pdf.read_bytes(), request_bytes)
        (event,) = self.changes()
        self.assertEqual(
            (event["old_revision"], event["new_revision"]), ("r1", "requested")
        )
        self.assertEqual(event["review"]["result_revision"], 2)
        self.assertTrue(event["review"]["decided_at"])
        with history.database(self.root) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM sessions").fetchone()[0], 1
            )
            self.assertEqual(
                tuple(db.execute("SELECT rubric_result, wer FROM attempts").fetchone()),
                ("met", None),
            )
        if shutil.which("pdftotext"):

            def text(path):
                return subprocess.check_output(["pdftotext", str(path), "-"], text=True)

            self.assertIn("Pending", text(requested_pdf))
            self.assertIn("Approved", text(resolved))
            self.assertIn("r1 to r2", text(resolved))
            self.assertNotIn("Approved", text(original_pdf))
            self.assertNotIn(current["questions"][0]["prompt"], text(resolved))

    def test_combined_day_keeps_the_reading_guide_with_its_changes(self):
        day = date(2026, 12, 26)
        record = week()[-1] | {"timezone": "UTC"}
        daily(self.root, day, reviewed=history.prepare(record))
        sid = self.send(self.save())
        self.approve(sid)
        pdf = self.refresh(sid)
        with history.database(self.root) as db:
            result = history.snapshot(db, day)["days"][-1]
            self.assertEqual(result["accuracy"], 15 / 16)
            self.assertEqual(result["wer"], 2 / 16)
        if shutil.which("pdftotext"):
            pages = (
                subprocess.check_output(
                    ["pdftotext", "-layout", str(pdf), "-"], text=True
                )
                .strip()
                .split("\f")
            )
            self.assertIn("Reading the evidence", pages[-1])
            self.assertIn("Requested changes", pages[-1])
            self.assertIn("Approved", "".join(pages))
            self.assertIn("Rubric rating met", "".join(pages))

    def test_two_edits_and_stale_review_do_not_overwrite_each_other(self):
        first = self.send(self.save())
        second = self.send(self.save(2, kind="difficulty"))
        self.approve(first)
        original_edit = self.scenario(2)
        with self.assertRaisesRegex(ValueError, "newer"):
            self.approve(second)
        pending = self.library.queue()[0]
        self.assertEqual(pending["edit"]["revision"], 2)
        self.assertEqual(
            pending["edit"]["targets"][0]["prompt"],
            original_edit["questions"][0]["prompt"],
        )
        self.approve(second, revision=2)
        self.assertEqual(self.scenario(2), original_edit)
        self.assertNotEqual(
            self.scenario(3)["questions"][0]["prompt"],
            original_edit["questions"][0]["prompt"],
        )
        self.refresh(first)
        self.assertEqual(
            {r["review"]["result_revision"] for r in self.changes()}, {2, 3}
        )
        with self.assertRaises(ValueError):
            self.approve(first, revision=3)

    def test_history_only_export_preserves_the_last_saved_review(self):
        day = date(2026, 12, 26)
        sid = self.send(self.save())
        pending = self.refresh(sid)
        self.approve(sid)
        # The current review supersedes the pending snapshot.
        approved, data = daily(self.root, day)
        self.assertNotEqual(approved, pending)
        self.assertEqual(data["evidence"]["changes"][0]["review"]["status"], "approved")
        # A separate client with just the report history must not downgrade it.
        self.library.path.rename(self.home / "offline.sqlite3")
        self.assertEqual(daily(self.root, day), (approved, data))
        extra = session() | {"timezone": "UTC"}
        expanded, combined = daily(self.root, day, reviewed=history.prepare(extra))
        self.assertNotEqual(expanded, approved)
        self.assertEqual(combined["evidence"]["changes"], data["evidence"]["changes"])
        self.assertEqual(combined["days"][-1]["ref_words"], 10)

    def test_existing_library_without_request_links_and_nonoriginal_path(self):
        day = date(2026, 12, 26)
        ref = self.save()
        (original,) = self.root.glob("*.pdf")
        before = original.read_bytes()
        # Simulate an older library that predates the link table.
        with self.library.connection(write=True) as db:
            db.execute("DROP TABLE report_requests")
        self.assertEqual(daily(self.root, day)[0], original)
        self.assertNotIn("review", self.changes()[0])
        self.library = Library(self.home)
        self.assertEqual(self.library.queue(), [])
        self.assertEqual(self.send(ref), 1)
        path = self.library.path
        moved = path.rename(self.home / "moved.sqlite3")
        path.symlink_to(moved)
        with self.assertRaisesRegex(ValueError, "original local practice library"):
            daily(self.root, day)
        self.assertEqual(list(self.root.glob("*.pdf")), [original])
        self.assertEqual(original.read_bytes(), before)

    def test_follow_up_restricted_to_target_and_ordinary_suggestions_separate(self):
        ref = self.save(kind="follow_up")
        sid = self.send(ref)
        self.assertEqual(
            [t["part"] for t in self.library.queue()[0]["edit"]["targets"]], [1, 2]
        )
        normal = self.library.suggest(
            {
                "id": self.original["id"],
                "revision": 1,
                "index": 0,
                "part": 0,
                "request": "Another exercise",
            }
        )["id"]
        with self.assertRaises(ValueError):
            self.approve(sid, part=0)
        with self.assertRaises(ValueError):
            self.approve(normal)
        with self.assertRaises(ValueError):
            self.decision(sid, "merge", target=normal)
        with self.assertRaises(ValueError):
            self.decision(sid, "new")
        self.approve(sid, part=2)
        old, new = self.original["questions"][0], self.scenario(2)["questions"][0]
        self.assertEqual(old["prompt"], new["prompt"])
        self.assertEqual(old["followUps"][0], new["followUps"][0])
        self.assertNotEqual(old["followUps"][1], new["followUps"][1])
        self.refresh(sid)
        self.assertEqual(self.changes()[0]["review"]["edited_part"], 2)

    def test_merge_defer_and_reject_preserve_sources_without_approving(self):
        first, second, third = [self.send(self.save(i, part=1)) for i in (1, 2, 3)]
        self.decision(first, "merge", target=second)
        self.decision(second, "merge", target=third)
        self.decision(third, "defer")
        self.refresh(first)
        self.assertEqual({r["review"]["status"] for r in self.changes()}, {"deferred"})
        self.decision(third, "reject")
        self.refresh(second)
        for change in self.changes():
            review = change["review"]
            self.assertEqual((review["owner"], review["status"]), (third, "rejected"))
            self.assertIsNone(review["result_revision"])
        with self.assertRaises(ValueError):
            self.scenario(2)

    def test_discard_does_not_restore_score_or_delete_stock(self):
        sid = self.send(self.save(kind="scrap", part=2))
        with self.assertRaises(ValueError):
            self.approve(sid, part=1)
        self.approve(sid, part=2)
        self.refresh(sid)
        self.assertEqual(self.scenario(1), self.original)
        with history.database(self.root) as db:
            day = history.snapshot(db, date(2026, 12, 26))["days"][-1]
            self.assertEqual(day["discarded_questions"], 1)
            self.assertEqual(day["active_seconds"], 25)
            self.assertIsNone(day["accuracy"])

    def test_change_difficulty_with_reviewed_answer_and_rubric(self):
        sid = self.send(self.save(kind="difficulty"))
        target = self.original["questions"][0]
        edit = {
            "revision": 1,
            "part": 0,
            "prompt": target["prompt"],
            "answer": "Explain the cache invalidation rule and one failure mode.",
        }
        with self.assertRaises(ValueError):
            self.decision(sid, "edit", **edit, rubric=["Incomplete"])
        with self.assertRaises(ValueError):
            self.decision(sid, "edit", **(edit | {"answer": target["answer"]}))
        rubric = ["Defines the rule", "Explains a failure mode"]
        self.decision(sid, "edit", **edit, rubric=rubric)
        new = self.scenario(2)["questions"][0]
        self.assertEqual(
            (new["prompt"], new["answer"]), (edit["prompt"], edit["answer"])
        )
        self.assertEqual(new["rubric"], rubric)
        self.save(2, revision=2)
        with history.database(self.root) as db:
            versions = db.execute(
                "SELECT DISTINCT rubric_version FROM question_revisions WHERE rubric_version IS NOT NULL"
            ).fetchall()
            self.assertEqual(len(versions), 2)

    def correct(self, ref):
        update = session()
        update.update(
            session_id=ref["session_id"],
            timezone="UTC",
            correction={"replaces": 1, "reason": "Correct session selection."},
        )
        daily(self.root, date(2026, 12, 26), reviewed=history.prepare(update))

    def test_outdated_source_cannot_be_approved(self):
        ref = self.save()
        sid = self.send(ref)
        other = self.send(self.save(2))
        self.correct(ref)
        for source, target in [(sid, other), (other, sid)]:
            with self.assertRaisesRegex(ValueError, "source report changed"):
                self.decision(source, "merge", target=target)
        with self.assertRaisesRegex(ValueError, "source report changed"):
            self.approve(sid)
        self.assertEqual(self.decision(sid, "reject")["status"], "rejected")
        with self.assertRaises(ValueError):
            self.scenario(2)

    def test_earlier_unmarked_edit_never_displays_the_bundled_outline(self):
        old = self.scenario(1)
        old["revision"] = 2
        old["questions"][0]["answer"] = "Earlier fictional example."
        with self.library.connection(write=True) as db:
            db.execute(
                "INSERT INTO revisions VALUES (?, ?, ?)",
                (old["id"], 2, json.dumps(old)),
            )
        shown = self.scenario(2)
        self.assertTrue(shown["questions"][0]["edited"])
        self.assertNotIn("sketch", shown["questions"][0])
        self.assertEqual(shown["questions"][1:], self.original["questions"][1:])
        with self.library.connection() as db:
            self.assertEqual(self.library.lookup(db, old), old)

    def test_corrections_do_not_inherit_a_previous_approval(self):
        ref = self.save()
        sid = self.send(ref)
        self.approve(sid)
        self.refresh(sid)
        self.correct(ref)
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            self.refresh(sid)
        with self.assertRaises(ValueError):
            self.send(ref)
        self.assertEqual(self.changes(), [])

    def test_retry_after_failure_has_no_orphan_and_no_unreviewed_fields(self):
        ref = self.save()
        for replacement in [
            {"question_id": "q2"},
            {"question_id": 3},
            {"session_id": "live"},
            {"reason": "Injected"},
            {"question_id": "q1-follow-0"},
        ]:
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                self.send(ref | replacement)
        with self.library.connection() as db:
            db.execute(
                "CREATE TRIGGER fail BEFORE INSERT ON report_requests BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.send(ref)
        self.assertEqual(self.library.queue(), [])
        with self.library.connection() as db:
            db.execute("DROP TRIGGER fail")
        self.assertEqual(self.send(ref), 1)
        with self.library.connection() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
