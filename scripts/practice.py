"""An isolated loopback practice library. Does not import the recording controller."""

import argparse
import json
import os
import secrets
import sqlite3
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.practice_library import Library, require
from src.web_assets import SECURITY_HEADERS, LocalAssetServer, PanelFiles

DEFAULT_HOME = Path.home() / "Library/Application Support/Roleplay Desk/Practice"
IDLE_SECONDS = 2 * 60 * 60


def web_server(directory, *, question_ratings=False):
    library = Library(directory)
    root = Path(__file__).resolve().parents[1]
    files = PanelFiles(root / "mock/practice")
    # The answer window has its own entry point, with no launch key, controller
    # or recording client. Share only the panel's dependency-free renderer.
    files.paths.update({"display.html", "display.css", "display.js"})
    layout_script = root / "panel" / "answer-layout.js"

    def report(data):
        # Normal practice never opens a reporting database or loads the renderer.
        from scripts.practice_form import save

        turns = data.get("turns")
        if not question_ratings and isinstance(turns, list):
            require(
                not any(isinstance(t, dict) and "rubric_result" in t for t in turns),
                "Use a reviewed import for design-v1 ratings.",
            )
        return save(library, data)

    def submit_change(data):
        from scripts.practice_form import send_change

        return send_change(library, data)

    def list_changes(data):
        from scripts.practice_form import saved_changes

        return saved_changes(library, data)

    def review_report(data):
        from scripts.practice_form import refresh

        return refresh(library, data)

    def progress(data):
        from scripts.practice_insights import insights

        return insights(library, data)

    def saved_pdf(data):
        from scripts.practice_insights import open_pdf

        return open_pdf(library, data)

    # A library-only package may omit the optional reporting modules.
    reports = Path(__file__).with_name("practice_form.py").is_file()
    actions = {
        "/catalog": lambda data: dict(
            library.catalog(),
            reports=reports,
            question_ratings=reports and question_ratings,
        ),
        "/scenario": library.scenario,
        "/compose": library.compose,
        "/suggest": library.suggest,
        "/queue": lambda _: library.queue(),
        "/review": library.review,
    }
    if reports:
        actions["/report"] = report
        actions["/insights"] = progress
        actions["/saved-pdf"] = saved_pdf
        actions["/saved-changes"] = list_changes
        actions["/send-change"] = submit_change
        actions["/review-report"] = review_report
    token = secrets.token_urlsafe(32)

    class Practice(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def end_headers(self):
            self.send_header(
                "Permissions-Policy",
                "microphone=(), camera=(), display-capture=(), geolocation=()",
            )
            super().end_headers()

        def reply(self, data, code=200, mime="application/json"):
            headers = SECURITY_HEADERS.copy()
            if mime == "application/json":
                data = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.send_error(403)
            if self.path == "/answer-layout.js":
                if layout_script.is_symlink() or not layout_script.is_file():
                    return self.send_error(404)
                return self.reply(layout_script.read_bytes(), mime="text/javascript")
            if not files.serve(self):
                self.send_error(404)

        def do_POST(self):
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or not secrets.compare_digest(
                    self.headers.get("X-Practice-Key", "").encode(), token.encode()
                )
            ):
                return self.send_error(403)
            if self.path not in actions:
                return self.send_error(404)
            if self.headers.get_content_type() != "application/json":
                return self.send_error(415)
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            if not 0 < size <= 65536:
                return self.send_error(413)
            self.server.last_use = time.monotonic()
            try:
                data = json.loads(self.rfile.read(size))
                require(isinstance(data, dict), "Expected a JSON object.")
                result = actions[self.path](data)
            except (UnicodeError, json.JSONDecodeError, RecursionError):
                return self.reply({"error": "Invalid JSON."}, 400)
            except ValueError as exc:
                return self.reply({"error": str(exc)}, 400)
            except (sqlite3.Error, OSError):
                return self.reply(
                    {"error": "Local storage is unavailable. Try again."}, 503
                )
            self.reply(result)

    server = LocalAssetServer(Practice)
    host = server.host
    server.url = f"http://{host}/#{token}"
    server.last_use = time.monotonic()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--open", action="store_true", help="Open the local practice tab"
    )
    parser.add_argument(
        "--question-ratings",
        action="store_true",
        help="Allow question-specific ratings during the review before saving a PDF.",
    )
    args = parser.parse_args()
    os.umask(0o077)
    with web_server(DEFAULT_HOME, question_ratings=args.question_ratings) as server:
        print(server.url, flush=True)
        if args.open:
            webbrowser.open(server.url)
        server.timeout = 2
        try:
            while time.monotonic() - server.last_use < IDLE_SECONDS:
                server.handle_request()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
