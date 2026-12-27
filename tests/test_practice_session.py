"""Local browser practice accepts only a reviewed, explicitly selected session."""

import json
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from scripts import practice_session as session
from scripts.questions import BANK


def review():
    return {
        "session_id": "practice-" + "a" * 32,
        "timezone": "Asia/Tbilisi",
        "started_at": "2026-12-25T23:59:15+04:00",
        "stopped_at": "2026-12-26T00:02:30+04:00",
        "timing_reviewed": True,
        "intervals": [["interviewer", 1, 12], ["candidate", 30, 90], ["pause", 40, 50]],
        "turns": [
            {
                "id": "001",
                "at": 0,
                "answered_at": 30,
                "disposition": "keep",
                "change": None,
                "verified": True,
                "transcript": BANK[0]["answer"] + " extra",
            },
            {
                "id": "002",
                "at": 95,
                "answered_at": None,
                "disposition": "revise",
                "change": {
                    "at": 100,
                    "kind": "difficulty",
                    "reason": "Increase difficulty.",
                },
            },
            {
                "id": "003",
                "at": 105,
                "answered_at": 120,
                "disposition": "scrap",
                "change": {"at": 145, "kind": "scrap", "reason": "Already covered."},
            },
        ],
    }


class FormTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "reports"

    def test_requires_specific_review_and_no_take_or_other_fields(self):
        payload = review()
        for extra in (
            {"session_id": "20261224-120000-123"},
            {"session_id": 1},
            {"timing_reviewed": 1},
            {"mode": "short"},
            {"mode": "real"},
            {"turns": [payload["turns"][0]] * 2},
            {"turns": []},
            {"correction": {"replaces": 1}},
        ):
            with self.subTest(field=list(extra)), self.assertRaises(ValueError):
                session.save(self.folder, payload | extra)
        self.assertFalse(self.folder.exists())

    def test_no_user_supplied_targets_or_unverified_transcripts(self):
        for extra in (
            {"id": None},
            {"id": "000"},
            {"id": "001/../002"},
            {"reference": "Injected target"},
            {"verified": False},
            {"transcript": None},
            {"transcript": " "},
            {"transcript": "x" * 1001},
            {"disposition": "scrap"},
            {"answered_at": None},
            {"change": {"at": 35, "kind": "wording", "reason": "Shorten."}},
        ):
            data = review()
            data["turns"][0].update(extra)
            with self.subTest(field=list(extra)), self.assertRaises(ValueError):
                session.save(self.folder, data)
        self.assertFalse(self.folder.exists())

    def test_private_idempotent_save_opens_last_date_without_storing_speech(self):
        data = review()
        old = deepcopy(data)
        path = session.save(self.folder, data)
        self.assertEqual(data, old)
        self.assertEqual(path.name, "practice-2026-12-26-r001.pdf")
        self.assertEqual(path, session.save(self.folder, old))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with session.history.database(self.folder) as db:
            self.assertEqual(
                db.execute("select count(*) from sessions").fetchone()[0], 1
            )
            attempts = db.execute(
                "select * from attempts order by attempt_id"
            ).fetchall()
            self.assertEqual([a["scorable"] for a in attempts], [1, 0])
            self.assertEqual(attempts[0]["wer"], 0.1)
            self.assertEqual(attempts[1]["exclusion"], "discarded")
            self.assertEqual(
                [
                    r[0]
                    for r in db.execute(
                        "select speaking_seconds from session_days order by day"
                    )
                ],
                [10, 40],
            )
            self.assertNotIn(BANK[0]["answer"], "\n".join(db.iterdump()))

    def test_request_is_not_a_completed_edit_even_across_midnight(self):
        data = review()
        data["turns"][0].update(
            disposition="revise",
            change={"at": 70, "kind": "wording", "reason": "Use shorter wording."},
        )
        pdf = session.save(self.folder, data)
        self.assertEqual(session.save(self.folder, data), pdf)
        earlier, first = session.daily(self.folder, date(2026, 12, 25))
        self.assertEqual(first["evidence"]["questions"][0]["request_from"], "bank")
        self.assertEqual(first["days"][-1]["changes"]["wording"], 0)
        with session.history.database(self.folder) as db:
            day = session.history.snapshot(db, date(2026, 12, 26))
            markers = {
                row["question_id"]: row.get("request_from")
                for row in day["evidence"]["questions"]
            }
            self.assertEqual(markers, {"001": "bank", "002": "bank", "003": None})
            self.assertEqual(day["days"][-1]["changes"]["wording"], 1)
            self.assertEqual(day["week"]["scored"], 1)
        if shutil.which("pdftotext"):
            for path in (earlier, pdf):
                text = subprocess.check_output(["pdftotext", str(path), "-"], text=True)
                self.assertIn("Requested", text)
                self.assertNotIn("Revised", text)
            self.assertIn("bank (request)", text)
            self.assertNotIn("bank to requested", text)


class BrowserServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "reports"
        server = session.web_server(self.folder)
        self.addCleanup(server.server_close)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        self.origin, self.key = server.url.split("/#")
        self.assertTrue(self.origin.startswith("http://127.0.0.1:"))

    def call(self, path="/report", data=None, **headers):
        options = {
            "Origin": self.origin,
            "X-Practice-Key": self.key,
            "Content-Type": "application/json",
        }
        request = Request(self.origin + path, data=data, headers=options | headers)
        try:
            response = urlopen(request, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.headers, response.read()

    def test_static_assets_and_question_bank_only_before_save(self):
        for path in ("/", "/report.css", "/report.js"):
            code, headers, body = self.call(path)
            self.assertEqual(code, 200)
            self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn(self.key.encode(), body)
        self.assertEqual(self.call("/practice.sqlite3")[0], 404)
        self.assertEqual(self.call("/report")[0], 404)
        self.assertEqual(self.call("/", Host="invalid.local")[0], 403)
        code, _, body = self.call("/bank", b"{}")
        self.assertEqual(code, 200)
        bank = json.loads(body)
        self.assertEqual(len(bank), 100)
        self.assertEqual(set(bank[0]), {"id", "answer", "topic", "question"})
        self.assertFalse(self.folder.exists())

    def test_browser_checks_before_storage(self):
        cases = [
            ("/report", b"{}", {"Host": "invalid.local"}, 403),
            ("/report", b"{}", {"Origin": "null"}, 403),
            ("/report", b"{}", {"X-Practice-Key": ""}, 403),
            ("/report", b"{}", {"Content-Type": "text/plain"}, 415),
            ("/report", b"", {}, 413),
            ("/other", b"{}", {}, 404),
            ("/report", b"not json", {}, 400),
            ("/report", b'{"a":1,"a":1}', {}, 400),
            ("/bank", b'{"mode":"real"}', {}, 400),
            ("/report", b"[]", {}, 400),
        ]
        for path, data, headers, expected in cases:
            with self.subTest(path=path, status=expected):
                self.assertEqual(self.call(path, data, **headers)[0], expected)
        self.assertFalse(self.folder.exists())

    def test_serves_only_the_pdf_created_for_this_review(self):
        data = json.dumps(review()).encode()
        with patch.object(
            session, "save", side_effect=sqlite3.Error("private details")
        ):
            code, _, msg = self.call(data=data)
        self.assertEqual(code, 503)
        self.assertNotIn(b"private details", msg)
        code, headers, body = self.call(data=data)
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Type"], "application/pdf")
        self.assertTrue(body.startswith(b"%PDF-"))
        self.assertEqual(
            body, (self.folder / "practice-2026-12-26-r001.pdf").read_bytes()
        )
        self.assertEqual(self.call("/practice-2026-12-26-r001.pdf")[0], 404)
