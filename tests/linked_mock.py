"""Run both paths in a browser using a private controller and fictional events."""

import json
import os
import shutil
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import preflight as gate

FIRST = "result = old_fields <= new_fields"
SECOND = "result = len(old_fields - new_fields)"
GIVEN = "old_fields = {'id', 'name'}\nnew_fields = {'id', 'status'}\n"


@contextmanager
def practice(browser, home, *, video_dir=None):
    check = gate.Longer(
        {
            "fictional": False,
            "resume": "Fixture biography. Owned a synthetic release rehearsal and measured rollback readiness.",
            "highlight": "Owned a synthetic release rehearsal",
            "candidate": {
                "fictional": False,
                "filename": "fixture-biography.txt",
                "name": "Sample Candidate",
                "title": "Test Engineer",
                "contacts": [],
                "experience": [],
            },
        }
    )
    state = {"session": "linked-fixture", "question_at": "", "response": {}}
    events = home / state["session"] / "captions.jsonl"

    def fixture_command(action, *args, **kwargs):
        assert action == "context", action
        return json.dumps(state)

    def fixture_start():
        check.sid = state["session"]
        events.parent.mkdir(parents=True, exist_ok=True)
        events.write_text("")
        check.phase = "listening"

    def reply(turn, *, spoken=True):
        at = 101 + 100 * turn
        prompt = [
            "At Northwind, a database change could break older clients.",
            "In the résumé example, how did you measure the result?",
        ][turn]
        code = GIVEN + [FIRST, SECOND][turn] + "\nprint(result)"
        state.update(
            question_at=str(at),
            response={
                "phase": "ready",
                "text": 'The fixture is ready.\n\n```python ["result"]\n'
                + code
                + "\n```",
            },
        )
        with events.open("a") as out:
            print(
                json.dumps(
                    {"role": "INTERVIEWER", "source": 0, "at": at, "text": prompt}
                ),
                file=out,
            )
            if spoken:
                text = [
                    "The missing field should fail the check.",
                    "The rehearsal measured rollback readiness.",
                ][turn]
                print(
                    json.dumps(
                        {"role": "YOU", "source": 1, "at": at + 1, "text": text}
                    ),
                    file=out,
                )
        return code

    check.run = fixture_start
    with (
        patch.object(gate, "HOME", home),
        patch.object(gate, "command", side_effect=fixture_command),
        gate.web_server(check) as server,
    ):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        viewport = {"width": 1280, "height": 720 if video_dir else 800}
        capture = (
            {"record_video_dir": str(video_dir), "record_video_size": viewport}
            if video_dir
            else {}
        )
        page = browser.new_page(viewport=viewport, **capture)
        errors, bodies = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        base = f"http://127.0.0.1:{server.server_port}/"

        def route_request(route):
            request = route.request
            if not request.url.startswith(base):
                return route.abort()
            if request.method == "POST":
                bodies.append((request.url[len(base) :], request.post_data))
            return route.continue_()

        page.route("**/*", route_request)
        page.add_init_script(
            """window.Audio = function(src) {
              return {src, onended:null, onerror:null,
                play() { setTimeout(() => this.onended?.(), 0); return Promise.resolve(); },
                pause() {}};
            };
            // Never use the host clipboard in this test.
            Object.defineProperty(navigator, 'clipboard', {
              value: {writeText: async text => {window.fixtureCopy = text;}}
            });"""
        )
        try:
            page.goto(base)
            expect(page.locator("#line")).to_have_text("Backend engineer")
            expect(page.locator("#skip-code")).to_be_hidden()
            page.click("#begin")
            expect(page.locator("#line")).to_contain_text(
                "all the old fields still exist"
            )
            expect(page.locator("#speaker")).to_contain_text("SPEAK NOW")
            expect(page.locator("#solution")).to_be_visible()
            expect(page.locator("#given")).to_contain_text(
                "old_fields = {'id', 'name'}"
            )
            expect(page.locator("#skip-code")).to_have_text(
                "Next question without code"
            )
            expect(page.locator("#time-left")).to_be_visible()
            yield page, check, reply, bodies
            assert not errors, errors
        finally:
            page.close()
            server.shutdown()
            thread.join(timeout=2)


def typed(page, check, reply, bodies, checkpoint=None):
    field = page.locator("#solution")
    hint = page.locator("#hint")

    def pause(name):
        if checkpoint:
            checkpoint(page, name)

    pause("first-question")
    field.fill("result = old_fields == new_fields")
    page.click("#begin")
    expect(hint).to_contain_text("Assign result a subset test")
    assert check.turn == 0
    pause("feedback")
    first = reply(0)
    field.fill("")
    field.press("Control+Alt+c")
    expect(page.locator("#edit-feedback")).to_contain_text("Copied")
    assert page.evaluate("window.fixtureCopy") == first
    expect(field).to_have_value("")
    field.press("Control+Alt+n")
    expect(field).to_have_value("old_fields")
    field.press("Control+Alt+n")
    expect(field).to_have_value("old_fields =")
    field.select_text()
    field.press("Control+Alt+v")
    expect(field).to_have_value(first)
    pause("first-answer")
    page.click("#begin")
    expect(page.locator("#line")).to_contain_text(
        "Now change the check to count missing fields"
    )
    expect(page.locator("#skip-code")).to_have_text("Finish without code")
    expect(field).to_have_value(first)
    pause("follow-up")
    page.click("#begin")
    expect(hint).to_contain_text("Change the code meaningfully")
    assert check.turn == 1
    field.fill("result = len(old_fields)")
    page.click("#begin")
    expect(hint).to_contain_text("Assign result the length of the set")
    assert check.turn == 1
    # A second-turn request must never insert the previous turn's reply.
    page.click("#insert-example")
    expect(page.locator("#edit-feedback")).to_contain_text("Wait for the current")
    expect(field).to_have_value("result = len(old_fields)")
    second = reply(1)
    field.fill(first)
    field.select_text()
    field.press("Control+Alt+m")
    expect(page.locator("#edit-feedback")).to_contain_text("steps left")
    for _ in range(20):
        if field.input_value() == second:
            break
        field.press("Control+Alt+m")
    expect(field).to_have_value(second)
    pause("final-answer")
    assert check.turn == 1
    page.click("#begin")
    expect(page.locator("#state")).to_have_text("SAVING")
    expect(page.locator("#skip-code")).to_be_hidden()
    assert check.turn == 2 and check.previous is None
    assert check.turn_types == ["code", "code"]
    assert all(not data for action, data in bodies if action == "example")
    pause("submitted")


def spoken(page, check, reply, bodies):
    field = page.locator("#solution")
    skip = page.locator("#skip-code")
    private_draft = "keep this invalid draft in the editor"
    field.fill(private_draft)
    skip.click()
    expect(page.locator("#hint")).to_contain_text("Waiting for the spoken")
    assert check.turn == 0
    reply(0)
    skip.click()
    expect(page.locator("#mode")).to_have_text("QUESTION 02 / 02")
    expect(skip).to_have_text("Finish without code")
    expect(skip).to_be_enabled()
    assert check.turn_types == ["spoken"]
    field.fill("")
    second = reply(1)
    page.click("#insert-example")
    expect(field).to_have_value(second)
    field.fill("")
    skip.click()
    expect(page.locator("#state")).to_have_text("SAVING")
    expect(skip).to_be_hidden()
    expect(page.locator("#time-left")).to_be_hidden()
    assert check.turn_types == ["spoken", "spoken"]
    assert [json.loads(data) for path, data in bodies if path == "advance"] == [
        {"turn": i, "skip_code": True} for i in [0, 0, 1]
    ]
    assert private_draft not in str(bodies)


def layouts_and_cancel(page, check, reply, bodies):
    field = page.locator("#solution")
    field.fill("unsent text")
    # Do not take over normal copy, paste or unrelated key presses.
    for key in ["c", "v"]:
        assert field.evaluate(
            """(el, key) => el.dispatchEvent(new KeyboardEvent(
          'keydown',{code:'Key'+key.toUpperCase(),key,metaKey:true,bubbles:true,cancelable:true}))""",
            key,
        )
    assert not any(action == "example" for action, _ in bodies)
    expect(field).to_have_value("unsent text")
    field.fill("")
    page.locator("#hint").click()
    for width, height in [(1280, 800), (1024, 720), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for control in ["#begin", "#skip-code", "#insert-example", "#cancel"]:
            box = page.locator(control).bounding_box()
            assert box and 0 <= box["x"] <= width - box["width"] + 1, box
        if os.getenv("DESK_LAYOUT_DIR"):
            page.screenshot(
                path=str(Path(os.environ["DESK_LAYOUT_DIR"]) / f"practice-{width}.png"),
                full_page=True,
            )
    page.click("#cancel")
    expect(page.locator("#skip-code")).to_be_hidden()
    expect(page.locator("#answer-box")).to_be_hidden()
    assert check.cancelled.is_set() and check.turn == 0


def interrupted(page, check, reply, bodies):
    page.locator("#solution").fill("draft that should stay in the editor")
    check.issue = "connection"
    check.phase = "failed"
    expect(page.locator("#line")).to_have_text(
        "Strix captions unavailable", timeout=3000
    )
    expect(page.locator("#answer-box")).to_be_hidden()
    expect(page.locator("#time-left")).to_be_hidden()
    expect(page.locator("#solution")).to_have_value("")
    assert not any(action == "advance" for action, _ in bodies)


def reload_while_recording(page, check, reply, bodies):
    page.reload()
    expect(page.locator("#line")).to_have_text("Recording in progress", timeout=3000)
    expect(page.locator("#cancel")).to_be_visible()
    expect(page.locator("#begin")).to_be_hidden()
    page.click("#cancel")
    expect(page.locator("#state")).to_have_text("NOT PASSED")
    assert check.cancelled.is_set()
    assert [action for action, _ in bodies].count("start") == 1


def main():
    with (
        tempfile.TemporaryDirectory(prefix="roleplay-linked-mock-") as temp,
        sync_playwright() as pw,
    ):
        chrome = (
            shutil.which("chromium")
            or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        )
        browser = pw.chromium.launch(
            executable_path=chrome if Path(chrome).is_file() else None,
            headless=True,
            args=["--mute-audio"],
        )
        try:
            for scenario in (
                typed,
                spoken,
                layouts_and_cancel,
                interrupted,
                reload_while_recording,
            ):
                with practice(browser, Path(temp) / scenario.__name__) as test:
                    scenario(*test)
                print("Linked longer mock passed:", scenario.__name__)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
