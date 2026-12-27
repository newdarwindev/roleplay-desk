"""Exercise the local CLI, PDF evidence and immutable exports without a live take."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scripts import practice_history as history
from scripts import practice_report as reports
from scripts import practice_review, questions
from tests.practice_week import TARGET, reply, session, week

DAY = date(2026, 12, 26)
DESK = Path(__file__).resolve().parents[1] / "scripts/desk"


class ReportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.root = self.home / "Reports"

    def ingest(self, records):
        return reports.ingest(self.root, self.home, json.dumps(records))

    def command(self, *args, payload=None):
        return subprocess.run(
            [str(DESK), "report", "--directory", str(self.root), *args],
            env={**os.environ, "HOME": str(self.home)},
            input=payload,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        ).stdout.strip()

    def test_pdf_charts_leave_a_gap_and_the_summary_matches_sql(self):
        from scripts import practice_pdf

        self.ingest(week())
        points, segments, bars = [], [], []

        class InspectCanvas(practice_pdf.Canvas):
            def circle(self, x, y, r, **kwargs):
                points.append((x, y))
                return super().circle(x, y, r, **kwargs)

            def line(self, *coords):
                segments.append(coords)
                return super().line(*coords)

            def rect(self, x, y, w, h, **kwargs):
                if w == 8:
                    bars.append(h)
                return super().rect(x, y, w, h, **kwargs)

        with patch.object(practice_pdf, "Canvas", InspectCanvas):
            pdf, data = reports.daily(self.root, DAY)
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF-"))
        self.assertTrue(pdf.read_bytes().rstrip().endswith(b"%%EOF"))
        self.assertEqual(pdf.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(points), 6)
        self.assertEqual(len(segments), 4)
        self.assertNotIn((*points[1], *points[2]), segments)
        self.assertEqual(len(bars), 14)
        self.assertEqual(bars[4:6], [0, 0])
        self.assertAlmostEqual(bars[-2] / bars[0], 47 / 20)
        self.assertAlmostEqual(bars[-1] / bars[-2], 2055 / 2820)
        with history.database(self.root) as db:
            saved = db.execute("SELECT * FROM daily_reports").fetchone()
            self.assertEqual(saved["input_cutoff"], 6)
            self.assertEqual(saved["file_ref"], pdf.name)
            self.assertEqual(
                saved["sha256"], hashlib.sha256(pdf.read_bytes()).hexdigest()
            )
            self.assertEqual(json.loads(saved["metrics_json"]), data)
            self.assertNotIn(TARGET, saved["metrics_json"])
        if shutil.which("pdftotext"):
            text = subprocess.check_output(
                ["pdftotext", "-layout", str(pdf), "-"], text=True
            )
            for label in [
                "Daily practice report",
                "Practice time",
                "Reference-word accuracy",
                "93.8%",
                "12.5%",
                "81.8%",
                "19.7%",
                "Previous day",
                "2 of 4 retained attempts",
                "No transcript",
                "Ask how to measure recovery time.",
            ]:
                self.assertIn(label, text)
            self.assertNotIn(TARGET, text)

    def test_design_rubric_is_reviewed_optional_and_never_a_word_score(self):
        fixture = Path(__file__).with_name("practice_rubric.json")
        record = json.loads(fixture.read_text())
        rated, unrated = record["questions"]
        self.ingest(record)
        pdf, data = reports.daily(self.root, date(2026, 12, 27))
        first, second = data["evidence"]["attempts"]
        self.assertEqual(first["rubric_result"], "partial")
        self.assertEqual(first["rubric_version"], "design-v1")
        self.assertIsNone(second["rubric_result"])
        for attempt in (first, second):
            self.assertEqual(attempt["exclusion"], "free_form")
            for key in ("ref_words", "correct", "accuracy", "wer"):
                self.assertIsNone(attempt[key])
        self.assertEqual(data["week"]["scored"], 0)
        self.assertIsNone(data["week"]["accuracy"])
        if shutil.which("pdftotext"):
            text = subprocess.check_output(
                ["pdftotext", "-layout", str(pdf), "-"], text=True
            )
            self.assertEqual(text.count("Rubric rating"), 1)
            self.assertIn("design-v1", text)
            self.assertIn("partial", text)
        for rating in ("met", "partial", "unmet"):
            rated["attempts"][0]["rubric_result"] = rating
            results = {
                a["attempt_id"]: a["rubric_result"]
                for a in history.prepare(record)[1]["attempts"]
            }
            self.assertEqual(
                results, {"fictional-reviewed": rating, "fictional-unrated": None}
            )
        unrated["attempts"][0]["rubric_result"] = "met"
        with self.assertRaisesRegex(ValueError, "requires a reviewed revision"):
            history.prepare(record)

    def test_reexport_retains_recorded_decisions_only_for_unchanged_events(self):
        # A local reviewer can record a decision on a saved report. A plain
        # re-export has the history but no access to the review application.
        original = week()[-1]
        self.ingest(original)
        with history.database(self.root) as db:
            recorded = history.snapshot(db, DAY)
        event = recorded["evidence"]["changes"][0]
        event["review"] = {
            "suggestion": 3,
            "owner": 4,
            "status": "approved",
            "result_revision": 2,
            "edited_part": 1,
            "decided_at": "2026-12-26 18:00:00",
        }
        with patch.object(history, "snapshot", return_value=recorded):
            first, _ = reports.daily(self.root, DAY)
        before = first.read_bytes()
        self.assertEqual(Path(self.command("daily", DAY.isoformat())), first)

        # Different sessions can reuse the same question and event IDs.
        self.ingest(original | {"session_id": "another-take"})
        expanded, data = reports.daily(self.root, DAY)
        self.assertNotEqual(first, expanded)
        self.assertEqual(
            [c for c in data["evidence"]["changes"] if "review" in c], [event]
        )
        self.assertEqual(data["days"][-1]["correct"], 30)
        if shutil.which("pdftotext"):
            text = subprocess.check_output(["pdftotext", str(expanded), "-"], text=True)
            for label in ("Approved", "#3 via #4", "r1 to r2", "Follow-up 1"):
                self.assertIn(label, text)

        self.ingest(
            original
            | {
                "intervals": [["candidate", 0, 40]],
                "correction": {"replaces": 1, "reason": "Reviewed timing."},
            }
        )
        _, corrected = reports.daily(self.root, DAY)
        self.assertFalse(any("review" in c for c in corrected["evidence"]["changes"]))
        self.assertEqual(first.read_bytes(), before)

    def test_latest_decision_wins_and_different_requests_are_not_matched(self):
        self.ingest(week()[-1])
        with history.database(self.root) as db:
            data = history.snapshot(db, DAY)
        event = data["evidence"]["changes"][0]
        event["review"] = {
            "suggestion": 7,
            "owner": 7,
            "status": "pending",
            "decided_at": None,
        }
        latest = {"metrics_json": history.encode(data)}
        changed = dict(event, reason="Different request")
        del changed["review"]
        event["review"]["status"] = "rejected"
        unreviewed = dict(changed)
        reports._retain_reviews([event, changed], latest)
        self.assertEqual(event["review"]["status"], "rejected")
        self.assertEqual(changed, unreviewed)
        reports._retain_reviews([unreviewed], {"metrics_json": "{}"})
        self.assertNotIn("review", unreviewed)

    def test_daily_idempotency_and_correction_preserve_previous_metrics_and_file(self):
        self.ingest(session())
        first, data = reports.daily(self.root, DAY)
        original = first.read_bytes()
        self.assertEqual(reports.daily(self.root, DAY)[0], first)
        self.ingest(session(day=12))
        self.assertEqual(reports.daily(self.root, DAY)[0], first)
        corrected = session(errors=0) | {
            "correction": {"replaces": 1, "reason": "Verified transcript"}
        }
        self.ingest(corrected)
        second, new_data = reports.daily(self.root, DAY)
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual(data["days"][-1]["accuracy"], 0.9)
        self.assertEqual(new_data["days"][-1]["accuracy"], 1)
        with history.database(self.root) as db:
            rows = list(
                db.execute("SELECT * FROM daily_reports ORDER BY report_revision")
            )
            self.assertEqual([r["report_revision"] for r in rows], [1, 2])
            self.assertEqual([r["input_cutoff"] for r in rows], [1, 3])
            self.assertEqual(json.loads(rows[0]["metrics_json"]), data)
            self.assertEqual(json.loads(rows[1]["metrics_json"]), new_data)
            self.assertEqual(rows[1]["metrics_version"], history.METRICS_VERSION)

    def test_concurrent_daily_export_and_external_file_change(self):
        self.ingest(session())
        with ThreadPoolExecutor(max_workers=3) as executor:
            paths = list(
                executor.map(lambda _: reports.daily(self.root, DAY)[0], range(3))
            )
        self.assertEqual(len(set(paths)), 1)
        paths[0].write_bytes(b"modified externally")
        repaired, _ = reports.daily(self.root, DAY)
        self.assertNotEqual(repaired, paths[0])
        self.assertEqual(paths[0].read_bytes(), b"modified externally")
        self.assertTrue(repaired.read_bytes().startswith(b"%PDF-"))

    def test_failed_render_preserves_history_and_unrelated_files(self):
        self.ingest(session())
        with (
            patch("scripts.practice_pdf.render", side_effect=OSError("render failed")),
            self.assertRaisesRegex(OSError, "render failed"),
        ):
            reports.daily(self.root, DAY)
        self.assertEqual([p.name for p in self.root.iterdir()], ["practice.sqlite3"])
        with history.database(self.root) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM daily_reports").fetchone()[0], 0
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM sessions").fetchone()[0], 1
            )
        existing = self.root / "practice-2026-12-26-r001.pdf"
        existing.write_text("owner file")
        with self.assertRaises(FileExistsError):
            reports.daily(self.root, DAY)
        self.assertEqual(existing.read_text(), "owner file")

    def test_empty_history_and_true_zero_accuracy_are_different(self):
        empty, report = reports.daily(self.root, DAY, "UTC")
        self.assertTrue(empty.is_file())
        self.assertEqual(report["days"][-1]["sessions"], 0)
        self.assertIsNone(report["week"]["accuracy"])
        record = session() | {"timezone": "UTC"}
        record["questions"][0]["attempts"] = [reply("wrong", "Unrelated")]
        self.ingest(record)
        _, data = reports.daily(self.root, DAY)
        self.assertEqual(data["days"][-1]["accuracy"], 0)
        self.assertEqual(data["days"][-1]["wer"], 1)
        self.assertEqual(data["days"][-1]["excluded"], 0)

    def test_wrapping_pagination_and_non_ascii_review_reasons(self):
        record = week()[-1]
        record["questions"][0]["attempts"] = [
            reply(f"answer-{n:03}", TARGET) for n in range(60)
        ]
        record["questions"][0]["changes"][0]["reason"] = (
            "Check the résumé example. " + ("abcdefg" * 30)
        )
        self.ingest(record)
        pdf, _ = reports.daily(self.root, DAY)
        self.assertGreaterEqual(pdf.read_bytes().count(b"/Type /Page\n"), 4)
        if shutil.which("pdftotext"):
            text = subprocess.check_output(
                ["pdftotext", "-layout", str(pdf), "-"], text=True
            )
            self.assertIn("Questions and attempts (continued)", text)
            self.assertIn("answer-059", text)
            self.assertIn("Check the résumé example.", text)

    def test_cli_is_offline_and_never_updates_the_recorder(self):
        self.assertIn("draft", self.command("--help"))
        record = session()
        self.assertEqual(
            json.loads(self.command("import", payload=json.dumps(record))),
            {"demo-26": 1},
        )
        result = json.loads(self.command("daily", str(DAY), "--json"))
        self.assertEqual(result["week"]["correct"], 9)
        self.assertTrue(Path(result["pdf"]).is_file())
        self.assertFalse((self.home / "Movies").exists())
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.command("import", payload=json.dumps(record | {"mode": "real"}))
        self.assertNotIn("Traceback", error.exception.stderr)
        self.assertNotIn(TARGET, error.exception.stderr)
        self.assertEqual(self.command("daily", str(DAY)), result["pdf"])

    def test_command_defaults_to_today_in_history_zone_and_returns_only_totals(self):
        prefix = ["--directory", str(self.root)]
        payload = io.TextIOWrapper(io.BytesIO(json.dumps(session()).encode()))
        with patch("sys.stdin", payload), redirect_stdout(io.StringIO()) as imported:
            reports.main(prefix + ["import"])
        self.assertEqual(json.loads(imported.getvalue()), {"demo-26": 1})
        with (
            patch.object(reports, "datetime") as clock,
            redirect_stdout(io.StringIO()) as output,
        ):
            clock.now.return_value.date.return_value = DAY
            reports.main(prefix + ["daily", "--json"])
            clock.now.assert_called_once_with(history.zone_for("Asia/Tbilisi"))
        result = json.loads(output.getvalue())
        self.assertEqual(set(result), {"pdf", "days", "week"})
        self.assertEqual(result["days"][-1]["day"], DAY.isoformat())
        self.assertNotIn("demo-26", output.getvalue())
        with redirect_stdout(io.StringIO()) as path:
            reports.main(prefix + ["daily", str(DAY)])
        self.assertEqual(path.getvalue().strip(), result["pdf"])

    def test_failed_combined_save_rolls_back_new_session_and_report(self):
        self.ingest(session(day=25))
        with (
            patch("scripts.practice_pdf.render", side_effect=OSError("write failed")),
            self.assertRaisesRegex(OSError, "write failed"),
        ):
            reports.daily(self.root, DAY, reviewed=history.prepare(session()))
        with history.database(self.root) as db:
            self.assertEqual(history.snapshot(db, DAY)["days"][-1]["sessions"], 0)
            self.assertEqual(history.snapshot(db, DAY)["week"]["sessions"], 1)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM daily_reports").fetchone()[0], 0
            )
        self.assertEqual(list(self.root.glob("*.pdf")), [])

    def test_directory_privacy_and_database_symlink_are_enforced(self):
        self.root.mkdir(mode=0o700)
        self.root.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "private"):
            self.ingest(session())
        self.root.chmod(0o700)
        unrelated = self.home / "unrelated"
        unrelated.write_bytes(b"Do not change")
        (self.root / "practice.sqlite3").symlink_to(unrelated)
        with self.assertRaises(OSError):
            self.ingest(session())
        self.assertEqual(unrelated.read_bytes(), b"Do not change")

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools unavailable"
    )
    def test_selected_practice_take_uses_real_dual_track_timing_and_final_captions(
        self,
    ):
        sid = "20261226-235958-000"
        base = self.home / "Movies/Roleplay Desk"
        folder = base / sid
        folder.mkdir(parents=True)
        receipt = {
            "session": sid,
            "mode": "short",
            "phase": "captured",
            "transport": "https",
            "question_id": "001",
        }
        (folder / "check.json").write_text(json.dumps(receipt))
        (base / ".latest-check").write_text("unrelated")
        # Two synthetic test tones, with 1 s and 1.5 s of non-silence. No microphone.
        tracks = []
        for start, end in ((0.2, 1.2), (1.7, 3.2)):
            tracks += [
                "-f",
                "lavfi",
                "-i",
                rf"aevalsrc=if(between(t\,{start}\,{end})\,0.4*sin(2*PI*440*t)\,0):s=16000:d=4",
            ]
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                *tracks,
                "-map",
                "0:a",
                "-map",
                "1:a",
                "-c:a",
                "alac",
                str(folder / "original.mp4"),
            ],
            check=True,
            timeout=20,
        )
        item = questions.choose("001")
        events = [
            {"role": "INTERVIEWER", "source": 0, "at": 1, "text": item["question"]},
            {"role": "YOU", "source": 1, "at": 2, "text": item["answer"], "ms": 99999},
            {"role": "STATUS", "at": 4, "text": "Session ended"},
        ]
        (folder / "captions.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in events)
        )
        original = {p.name: p.read_bytes() for p in folder.iterdir()}
        draft = self.command("draft", sid, "--timezone", "Asia/Tbilisi")
        self.assertNotIn(item["answer"], draft)
        self.assertNotIn(item["question"], draft)
        self.assertFalse(self.root.exists())
        record = json.loads(draft)
        with self.assertRaises(subprocess.CalledProcessError):
            self.command("import", payload=draft)
        record["timing_reviewed"] = True
        q = record["questions"][0]
        q["disposition"] = "keep"
        q["revisions"][0]["reviewed"] = True
        q["attempts"][0]["reliable"] = True
        self.command("import", payload=json.dumps(record))
        with history.database(self.root) as db:
            data = history.snapshot(db, date(2026, 12, 27))
        self.assertEqual(data["week"]["sessions"], 1)
        self.assertAlmostEqual(data["week"]["elapsed_seconds"], 4, places=2)
        self.assertAlmostEqual(data["week"]["active_seconds"], 2.5, places=2)
        self.assertAlmostEqual(data["week"]["speaking_seconds"], 1.5, places=2)
        self.assertAlmostEqual(data["days"][-1]["speaking_seconds"], 1.2, places=2)
        self.assertEqual(data["days"][-2]["accuracy"], 1)
        self.assertIsNone(data["days"][-1]["accuracy"])
        self.assertEqual(original, {p.name: p.read_bytes() for p in folder.iterdir()})
        self.assertEqual((base / ".latest-check").read_text(), "unrelated")

    def test_longer_spoken_or_code_never_becomes_scripted(self):
        sid = "20261226-095555-321"
        folder = self.home / sid
        folder.mkdir()
        (folder / "original.mp4").touch()
        receipt = {
            "session": sid,
            "mode": "longer",
            "phase": "passed",
            "transport": "https",
            "turn_types": ["spoken", "code"],
        }
        (folder / "check.json").write_text(json.dumps(receipt))
        with patch.object(
            practice_review, "_timing", return_value=(100, [["candidate", 10, 60]])
        ):
            record = practice_review.draft(self.home, sid, history.zone_for("UTC"))
        record["timing_reviewed"] = True
        for q in record["questions"]:
            q["disposition"] = "keep"
        self.ingest(record)
        with history.database(self.root) as db:
            today = history.snapshot(db, DAY)["days"][-1]
        self.assertEqual(today["retained_attempts"], 2)
        self.assertEqual(today["exclusions"], {"free_form": 2})
        self.assertIsNone(today["wer"])
        record["questions"][0]["revisions"][0]["kind"] = "scripted"
        with self.assertRaises(ValueError):
            self.ingest(record)
