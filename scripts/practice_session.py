"""Explicit, manual practice on the existing question bank. No recording or delivery."""

import json
import re
import secrets
import sqlite3
import time
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from scripts import practice_history as history
from scripts import questions
from scripts.practice_report import daily
from scripts.practice_review import unique_fields
from src.web_assets import SECURITY_HEADERS, PanelFiles

ASSETS = Path(__file__).resolve().parents[1] / "mock/report"
MAX_BODY = 512 * 1024
IDLE_SECONDS = 2 * 60 * 60


def _turn(turn):
    """Bind each attempt to the server's bank. Never accept a target from the tab."""
    history.fields(turn, "id at answered_at disposition change", "transcript verified")
    qid = turn["id"]
    if not isinstance(qid, str) or not re.fullmatch(r"[0-9]{3}", qid):
        raise ValueError("Choose a practice question")
    item = questions.choose(qid)
    decision, change = turn["disposition"], turn["change"]
    answered = turn["answered_at"]
    scoring = "transcript" in turn or "verified" in turn
    if scoring and (
        decision not in ("keep", "revise")
        or answered is None
        or turn.get("verified") is not True
        or not isinstance(turn.get("transcript"), str)
        or not 1 <= len(turn["transcript"].strip()) <= 1000
    ):
        raise ValueError("Only send a verified transcript for a retained answer")
    revision = {
        "revision_id": "bank",
        "source_ref": "bank/" + qid,
        "kind": "scripted",
        "reference": item["answer"],
        "reviewed": scoring,
    }
    record = {
        "question_id": qid,
        "at": turn["at"],
        "disposition": decision,
        "revisions": [revision],
        "attempts": [],
        "changes": [],
    }
    if answered is not None:
        attempt = {"attempt_id": qid, "at": answered, "revision_id": "bank"}
        if scoring:
            attempt.update(reliable=True, transcript=turn["transcript"])
        record["attempts"].append(attempt)
    if change is not None:
        history.fields(change, "kind at reason")
        discard = change["kind"] == "scrap"
        if decision != ("scrap" if discard else "revise"):
            raise ValueError("Question change and decision disagree")
        # Change requests annotate the question and never mutate the question bank.
        if not discard:
            record["revisions"].append(
                {
                    "revision_id": "requested",
                    "kind": "scripted",
                    "source_ref": f"bank/{qid}/request",
                }
            )
        record["changes"].append(
            dict(
                change,
                event_id=qid,
                old_revision="bank",
                new_revision=None if discard else "requested",
            )
        )
    return record


def save(directory, data):
    """One atomic save and PDF export for an explicitly reviewed practice form."""
    history.fields(
        data,
        "session_id started_at stopped_at timezone timing_reviewed intervals turns",
    )
    if not isinstance(data["session_id"], str) or not re.fullmatch(
        r"practice-[a-f0-9]{32}", data["session_id"]
    ):
        raise ValueError("Invalid practice session ID")
    turns = data["turns"]
    if not isinstance(turns, list) or not 1 <= len(turns) <= len(questions.BANK):
        raise ValueError("Review at least one practice question")
    rows = [_turn(t) for t in turns]
    if len({q["question_id"] for q in rows}) != len(rows):
        raise ValueError("Each prompt can appear only once per session")
    record = dict(data, mode="practice", scenario_id="question-bank", questions=rows)
    del record["turns"]
    reviewed = history.prepare(record)
    day = date.fromisoformat(reviewed[1]["session_days"][-1]["day"])
    path, _ = daily(directory, day, reviewed=reviewed)
    return path


class SessionServer(ThreadingHTTPServer):
    # Browsers preconnect several sockets before the first page load.
    request_queue_size = 32
    daemon_threads = True

    def get_request(self):
        sock, peer = super().get_request()
        sock.settimeout(15)
        return sock, peer


def web_server(directory):
    files = PanelFiles(ASSETS)
    token = secrets.token_urlsafe(32)
    bank = [
        {key: question[key] for key in ("id", "topic", "question", "answer")}
        for question in questions.BANK
    ]

    class Practice(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, status=200, pdf=None):
            if pdf is None:
                body = json.dumps(body).encode()
            self.send_response(status)
            for key, value in SECURITY_HEADERS.items():
                self.send_header(key, value)
            self.send_header(
                "Content-Type", "application/pdf" if pdf else "application/json"
            )
            self.send_header("Content-Length", str(len(body)))
            if pdf:
                self.send_header("Content-Disposition", f'inline; filename="{pdf}"')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.send_error(403)
            if not files.serve(self):
                self.send_error(404)

        def do_POST(self):
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin") != f"http://{host}"
                or not secrets.compare_digest(
                    self.headers.get("X-Practice-Key", "").encode(), token.encode()
                )
            ):
                return self.send_error(403)
            if self.path not in ("/bank", "/report"):
                return self.send_error(404)
            if self.headers.get_content_type() != "application/json":
                return self.send_error(415)
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            if not 0 < size <= MAX_BODY:
                return self.send_error(413)
            self.server.last_use = time.monotonic()
            try:
                data = json.loads(
                    self.rfile.read(size), object_pairs_hook=unique_fields
                )
                if self.path == "/bank":
                    history.fields(data, "")
                    return self.reply(bank)
                path = save(directory, data)
                content = path.read_bytes()
            except (
                UnicodeError,
                json.JSONDecodeError,
                TypeError,
                RecursionError,
                OverflowError,
            ):
                return self.reply(
                    {"error": "Check the session data and intervals."}, 400
                )
            except ValueError as exc:
                return self.reply({"error": str(exc)}, 400)
            except (sqlite3.Error, OSError):
                return self.reply(
                    {"error": "Local report unavailable. Check storage."}, 503
                )
            self.reply(content, pdf=path.name)

    server = SessionServer(("127.0.0.1", 0), Practice)
    host = f"127.0.0.1:{server.server_port}"
    server.url = f"http://{host}/#{token}"
    server.last_use = time.monotonic()
    return server


def run(directory, launch_browser):
    with web_server(directory) as server:
        print(server.url, flush=True)
        if launch_browser:
            webbrowser.open(server.url)
        server.timeout = 2
        try:
            while time.monotonic() - server.last_use < IDLE_SECONDS:
                server.handle_request()
        except KeyboardInterrupt:
            pass
