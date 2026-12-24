"""Run the two-question browser against the real preflight controller in fixtures."""

import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import preflight as gate


def main():
    with tempfile.TemporaryDirectory(prefix="roleplay-linked-mock-") as temp:
        home = Path(temp)
        biography = (
            "Fixture biography. Owned a synthetic release rehearsal and measured "
            "rollback readiness with a local test report."
        )
        check = gate.Longer(
            {
                "fictional": False,
                "resume": biography,
                "highlight": "Owned a synthetic release rehearsal",
                "candidate": {
                    "fictional": False,
                    "filename": "fixture-biography.txt",
                    "name": "Sample Candidate",
                    "title": "Test Engineer",
                    "contacts": [],
                    "experience": [
                        {
                            "company": "Synthetic Lab",
                            "title": "Test Engineer",
                            "start": "2024",
                            "end": "Present",
                        }
                    ],
                },
            }
        )
        state = {
            "session": "linked-fixture",
            "question_at": "",
            "response": {
                "phase": "ready",
                "text": "Fixture response shown to operator",
            },
        }
        event_file = None

        def fixture_command(action, *args, **kwargs):
            assert action == "context", action
            return json.dumps(state)

        def fixture_start():
            check.sid = "linked-fixture"
            folder = home / check.sid
            folder.mkdir(parents=True, exist_ok=True)
            nonlocal event_file
            event_file = folder / "captions.jsonl"
            event_file.write_text("")
            check.phase = "listening"

        check.run = fixture_start
        with (
            patch.object(gate, "HOME", home),
            patch.object(gate, "command", side_effect=fixture_command),
            gate.web_server(check) as server,
        ):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as pw:
                    chrome = (
                        shutil.which("chromium")
                        or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
                    )
                    browser = pw.chromium.launch(
                        executable_path=chrome if Path(chrome).is_file() else None,
                        headless=True,
                        args=["--mute-audio"],
                    )
                    page = browser.new_page(viewport={"width": 1280, "height": 800})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.route(
                        "**/*",
                        lambda route: (
                            route.continue_()
                            if route.request.url.startswith("http://127.0.0.1:")
                            else route.abort()
                        ),
                    )
                    page.add_init_script(
                        """window.Audio = function(src) {
                          const audio = {src, onended: null, onerror: null,
                            play() { setTimeout(() => audio.onended?.(), 0); return Promise.resolve(); },
                            pause() {}};
                          return audio;
                        };"""
                    )
                    try:
                        page.goto(f"http://127.0.0.1:{server.server_port}/")
                        expect(page.locator("#line")).to_have_text("Backend engineer")
                        page.click("#begin")
                        expect(page.locator("#line")).to_contain_text(
                            "all the old fields still exist"
                        )
                        expect(page.locator("#speaker")).to_contain_text("SPEAK NOW")
                        expect(page.locator("#solution")).to_be_visible()
                        expect(page.locator("#given")).to_contain_text(
                            "old_fields = {'id', 'name'}"
                        )

                        page.locator("#solution").fill(
                            "result = old_fields == new_fields"
                        )
                        page.click("#begin")
                        expect(page.locator("#hint")).to_contain_text(
                            "Assign result a subset test"
                        )
                        assert check.turn == 0

                        state.update(
                            question_at="101",
                            response={
                                "phase": "ready",
                                "text": "Operator fixture for first check",
                            },
                        )
                        event_file.write_text(
                            "".join(
                                json.dumps(row) + "\n"
                                for row in (
                                    {
                                        "role": "INTERVIEWER",
                                        "source": 0,
                                        "at": 101,
                                        "text": "At Northwind, a database change could break older clients.",
                                    },
                                    {
                                        "role": "YOU",
                                        "source": 1,
                                        "at": 102,
                                        "text": "I would test a missing field and expect the check to fail.",
                                    },
                                )
                            )
                        )
                        page.locator("#solution").fill(
                            "result = old_fields <= new_fields"
                        )
                        page.click("#begin")
                        expect(page.locator("#line")).to_contain_text(
                            "Now change the check to count missing fields"
                        )
                        expect(page.locator("#solution")).to_have_value(
                            "result = old_fields <= new_fields"
                        )

                        page.click("#begin")
                        expect(page.locator("#hint")).to_contain_text(
                            "Change the code meaningfully"
                        )
                        assert check.turn == 1
                        page.locator("#solution").fill("result = len(old_fields)")
                        page.click("#begin")
                        expect(page.locator("#hint")).to_contain_text(
                            "Assign result the length of the set"
                        )
                        assert check.turn == 1

                        state.update(
                            question_at="201",
                            response={
                                "phase": "ready",
                                "text": "Operator fixture for second check",
                            },
                        )
                        with event_file.open("a") as events:
                            for row in (
                                {
                                    "role": "INTERVIEWER",
                                    "source": 0,
                                    "at": 201,
                                    "text": "In the résumé example, how did you measure the result?",
                                },
                                {
                                    "role": "YOU",
                                    "source": 1,
                                    "at": 202,
                                    "text": "I owned the fixture and measured rollback readiness.",
                                },
                            ):
                                events.write(json.dumps(row) + "\n")
                        page.locator("#solution").fill(
                            "result = len(old_fields - new_fields)"
                        )
                        page.click("#begin")
                        expect(page.locator("#state")).to_have_text("SAVING")
                        assert check.turn == 2
                        assert check.previous is None
                        assert not errors, errors
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join(timeout=2)
    print("Linked longer mock passed with fixture controller and operator state.")


if __name__ == "__main__":
    main()
