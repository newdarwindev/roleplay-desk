"""Real Linux window placement, clipboard and terminal, on a disposable XFCE display."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.questions import BANK, response
from src import examples, logbook, rich_panel, telemetry, workspace


def press_field_key(display, action):
    # A replacement may cause two text change signals. Wait for Desk's
    # acknowledgment, which also verifies the new selection.
    note = display.page.locator("#shortcut-note")
    display.keys_pending()
    note.evaluate("n => n.textContent = ''")
    workspace.read("xdotool", "key", "--clearmodifiers", "ctrl+alt+" + action)
    for _ in range(75):
        display.keys_pending()
        if message := note.text_content():
            return message
        time.sleep(0.04)
    raise RuntimeError("No keyboard acknowledgment")


def field_shortcuts(display):
    """Exercise one-press AT-SPI editing in native GTK controls on Xvfb."""
    with tempfile.TemporaryDirectory(prefix="roleplay-fields-") as temp:
        state = Path(temp) / "fields.json"
        fixture = subprocess.Popen(
            [
                "/usr/bin/python3",
                str(Path(__file__).with_name("desktop_fields.py")),
                str(state),
            ]
        )
        try:
            for _ in range(100):
                if fixture.poll() is not None:
                    raise RuntimeError("GTK field fixture exited")
                if state.exists():
                    break
                time.sleep(0.05)
            if not state.exists():
                raise RuntimeError("GTK field fixture did not start")
            wid = (
                workspace.read(
                    "xdotool",
                    "search",
                    "--sync",  # bounded by workspace.read's subprocess timeout
                    "--onlyvisible",
                    "--name",
                    "Roleplay Desk test fields",
                )
                .strip()
                .splitlines()[-1]
            )

            def focus(x, y):
                workspace.read("xdotool", "windowactivate", "--sync", wid)
                workspace.read(
                    "xdotool",
                    "mousemove",
                    "--window",
                    wid,
                    str(x),
                    str(y),
                    "click",
                    "1",
                )

            def write(action, code, name):
                display.stage(code)
                changes = []
                for _ in range(24):
                    status = press_field_key(display, action)
                    value = json.loads(state.read_text())[name]
                    assert not changes or changes[-1] != value, (status, changes)
                    changes.append(value)
                    if status == "Complete":
                        assert value == code, changes
                        return changes
                    assert status.endswith("left") or status.startswith("Typo"), status
                raise RuntimeError("Edit did not complete")

            focus(100, 30)
            code = "alpha beta gamma delta epsilon"
            typed = write("n", code, "entry")
            assert typed[:2] == ["alpha", "alpha beta"] and len(typed) == 6, typed
            assert typed[3] != "alpha beta gamma delta"
            assert typed[4] == "alpha beta gamma delta"
            focus(100, 30)
            workspace.read("xdotool", "key", "ctrl+a")
            assert write("m", code + "!", "entry") == [code + "!"]
            focus(100, 100)
            write("n", "café 🐈 done", "text")
            for y, name in ((215, "password"), (255, "readonly"), (340, "terminal")):
                focus(100, y)
                display.stage("must not appear")
                before = state.read_text()
                assert "Focus an editable" in press_field_key(display, "n"), name
                assert state.read_text() == before, name
            print(
                "GTK/X11 one-press typing, repair, selected edit, Unicode and protected fields passed"
            )
        finally:
            fixture.terminate()
            fixture.wait(timeout=3)


def browser_fields(pw, display):
    """Exercise the global keys in a real browser outside the Desk window."""
    app = pw.chromium.launch(
        executable_path="/usr/bin/chromium",
        chromium_sandbox=True,
        headless=False,
        args=["--force-renderer-accessibility"],
    )
    try:
        page = app.new_page()
        page.set_content(
            "<title>Linked exercise</title><textarea rows=6 cols=60></textarea>"
            "<input type=password><textarea readonly>Protected</textarea>"
        )
        editor = page.locator("textarea").first
        page.bring_to_front()
        editor.click()
        page.wait_for_timeout(400)

        def stage(source):
            examples.clipboard(source)
            display.stage(source)
            page.wait_for_timeout(60)

        sets = "old_fields = {'id', 'name'}\nnew_fields = {'id', 'status'}\n"
        original = sets + "result = old_fields <= new_fields\nprint(result)\n"
        revised = sets + "result = len(old_fields - new_fields)\nprint(result)\n"
        for action, text in (("n", original), ("m", revised), ("m", "result = 1")):
            stage(text)
            if text == revised:
                editor.select_text()
            for _ in range(80):
                status = press_field_key(display, action)
                if status == "Complete":
                    break
                assert status.endswith("left") or status.startswith("Typo"), (
                    status,
                    editor.input_value(),
                )
            assert status == "Complete", (status, editor.input_value())
            expect(editor).to_have_value(text)
            assert (
                subprocess.check_output(
                    ["xclip", "-selection", "clipboard", "-o"], text=True, timeout=2
                )
                == text
            )

        for control in [page.locator("input"), page.locator("textarea").last]:
            control.click()
            before = control.input_value()
            stage("must not enter")
            assert "Focus an editable" in press_field_key(display, "n")
            expect(control).to_have_value(before)
        print(
            "Browser text entry, retained edit, trailing newline and protected controls passed"
        )
    finally:
        app.close()


def desktop():
    assert os.environ["DISPLAY"] not in (":0", ":0.0")
    target = workspace.ensure()
    assert workspace.ensure() == target == "1"
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        os.chdir(tmp)
        sid = "qa"
        Path("active").write_text(sid)
        root = Path("sessions") / sid
        root.mkdir(parents=True)
        meta = json.loads((ROOT / "mock/profile.json").read_text())
        logbook.start(sid, dict(meta, mode="short", question_id="017"), time.time())
        telemetry.report(root, "resume", "done")
        item = BANK[16]
        at = time.time()
        events = root / "events.jsonl"

        def emit(role, text):
            with events.open("a") as f:
                f.write(json.dumps({"at": at, "role": role, "text": text}) + "\n")

        emit("STATUS", "Listening · TEST")
        emit("INTERVIEWER", item["question"])
        content = response(item)
        rich_panel.desk.submit(sid, content, str(at))
        logbook.answer(root, str(at), content, "mock")
        rich_panel.configure_profile(Path(tmp) / "profile")
        ctx = pw.chromium.launch_persistent_context(
            str(Path(tmp) / "profile"),
            executable_path="/usr/bin/chromium",
            chromium_sandbox=True,
            headless=False,
            no_viewport=True,
            ignore_default_args=["--enable-automation"],
            args=[
                "--app=" + rich_panel.URL,
                "--class=RoleplayDeskDisplay",
                "--window-size=1024,780",
                "--force-renderer-accessibility",
            ],
        )
        try:
            page = next((p for p in ctx.pages if p.url == rich_panel.URL), ctx.pages[0])
            page.wait_for_function(
                "typeof window.renderDesk==='function'", timeout=5000
            )
            page.set_default_timeout(5000)
            keys = rich_panel.shortcut()
            display = rich_panel.Display(page, target, keys)
            display.update()
            window = rich_panel.find_window()
            assert window, workspace.read("wmctrl", "-lpx")
            workspace.move(window[0], target, focus=True)
            workspace.run(
                "/usr/bin/python3", "-B", workspace.__file__, window[0], target
            )
            keys.channel.send(
                json.dumps({"watch": window[0], "desktop": target}).encode()
            )

            def panel_desktop():
                value = workspace.read("xprop", "-id", window[0], "_NET_WM_DESKTOP")
                return int(value.rsplit("=", 1)[-1].strip())

            for _ in range(40):
                if panel_desktop() == int(target):
                    break
                time.sleep(0.05)
            assert panel_desktop() == int(target)
            workspace.run("wmctrl", "-ir", window[0], "-t", "0")
            for _ in range(40):
                if panel_desktop() == int(target):
                    break
                time.sleep(0.05)
            assert panel_desktop() == int(target), (
                "window watcher did not restore the Desk workspace"
            )

            workspace.run("wmctrl", "-s", "0")
            telemetry.write(
                Path("panel-window.json"),
                {"window": window[0], "desktop": target, "pid": os.getpid()},
            )
            workspace.run(
                "/usr/bin/python3", "-B", workspace.__file__, "--activate-panel"
            )
            for _ in range(40):
                active = int(workspace.read("xdotool", "getactivewindow").strip())
                current = workspace.read("xdotool", "get_desktop").strip()
                if active == int(window[0], 16) and current == target:
                    break
                time.sleep(0.05)
            assert active == int(window[0], 16), active
            assert current == target, current
            placement = workspace.read("wmctrl", "-lG")

            def rectangle(wid):
                row = next(
                    line
                    for line in workspace.read("wmctrl", "-lG").splitlines()
                    if line.split()[0] == wid
                )
                return tuple(map(int, row.split()[2:6]))

            x, _y, w, h = rectangle(window[0])
            assert x < 10 and w == 1920 and h == 1080, placement
            assert "_NET_WM_STATE_FULLSCREEN" not in workspace.read(
                "xprop", "-id", window[0], "_NET_WM_STATE"
            )
            extents = workspace.read("xprop", "-id", window[0], "_NET_FRAME_EXTENTS")
            assert "0, 0, 0, 0" in extents, extents
            assert page.evaluate("outerHeight-innerHeight") == 0, "Chromium title bar"
            ack = telemetry.load(root / "display.json")
            assert (
                ack["detail"] == "code" and ack["profile"] and ack["phase"] == "ready"
            ), ack
            page.click('[data-action="copy"]')
            expect(page.locator('[data-action="copy"]')).to_have_text("Copied")
            if os.environ.get("ROLEPLAY_GUIDE"):
                guide = Path(os.environ["ROLEPLAY_GUIDE"])
                guide.mkdir(parents=True, exist_ok=True)
                page.wait_for_timeout(250)
                workspace.run("import", "-window", "root", str(guide / "shortcuts.png"))
            clip = subprocess.check_output(
                ["xclip", "-selection", "clipboard", "-o"], timeout=3, text=True
            )
            assert clip == display.samples[0]["code"]
            workspace.run("xdotool", "key", "ctrl+alt+c")
            page.wait_for_timeout(180)
            display.update()
            assert (
                subprocess.check_output(
                    ["xclip", "-selection", "clipboard", "-o"], timeout=3, text=True
                )
                == display.samples[0]["code"]
            )
            if page.locator(".allow-mac").count():
                page.click(".allow-mac")
                display.update()
                expect(page.locator(".allow-mac")).to_have_attribute(
                    "aria-pressed", "true"
                )
                assert display.enabled
                page.click(".allow-mac")
                display.update()
                expect(page.locator(".allow-mac")).to_have_attribute(
                    "aria-pressed", "false"
                )
                assert not display.enabled
            field_shortcuts(display)
            browser_fields(pw, display)
            expect(page.locator("#shortcut-note")).to_be_visible()
            workspace.run("xdotool", "key", "ctrl+alt+e")
            page.wait_for_timeout(180)
            display.update()
            expect(page.locator("#console-tabs button")).to_have_count(1)
            expect(page.locator("#shortcut-note")).to_be_hidden()
            expect(page.locator("#console-tabs button")).to_have_attribute(
                "data-result", "done"
            )
            expect(page.locator(".xterm-rows")).to_contain_text("{3}")
            assert page.evaluate("""()=>{
                const t=document.getElementById('terminals').getBoundingClientRect();
                const h=document.querySelector("header").getBoundingClientRect();
                const a=document.getElementById('answer').getBoundingClientRect();
                return t.left>=a.right&&t.top>=h.bottom&&t.width>550&&t.right<=innerWidth;
            }""")
            # Capture only this isolated Xvfb fixture, including the real PTY.
            if os.environ.get("ROLEPLAY_GUIDE"):
                page.wait_for_timeout(700)
                workspace.run(
                    "import",
                    "-window",
                    "root",
                    str(Path(os.environ["ROLEPLAY_GUIDE"]) / "terminal.png"),
                )
            page.click('[data-action="run"]')
            expect(page.locator("#console-tabs button")).to_have_count(2)
            expect(page.locator("#console-tabs button").last).to_have_attribute(
                "data-result", "done"
            )
            page.click(".terminal-pane:visible")
            page.keyboard.press("Enter")
            expect(page.locator("#console-tabs button")).to_have_count(1)
            page.click(".terminal-pane:visible")
            workspace.run("xdotool", "key", "ctrl+alt+p")
            for _ in range(35):
                if rich_panel.desk.context()["problem"]["number"] == 2:
                    break
                page.wait_for_timeout(60)
            display.update()
            expect(page.locator("#problem-number")).to_have_text("P2 · 0")
            expect(page.locator("#spoken")).to_have_count(0)
            assert not display.samples
            at2 = time.time()
            with events.open("a") as f:
                print(
                    json.dumps(
                        {"at": at2, "role": "INTERVIEWER", "text": "Next problem?"}
                    ),
                    file=f,
                )
            display.update()
            page.click("#reset-problem")
            page.wait_for_timeout(180)
            display.update()
            expect(page.locator("#problem-number")).to_have_text("P3 · 1")
            assert rich_panel.desk.context()["question_at"] == str(at2) + "~3"
            expect(page.locator("#terminals")).to_be_hidden()
            expect(page.locator("#console-tabs button")).to_have_count(0)
            assert rich_panel.find_window()[1] == target
            emit("YOU", "A live reply")
            emit("STATUS", "Session ended")
            logbook.save(sid, root, final=True)
            display.update()
            page.click("#past")
            expect(page.locator("#details")).to_contain_text(meta["candidate"]["name"])
            page.click(".record")
            expect(page.locator("#answer")).to_contain_text(item["question"])
            page.click("#next-turn")
            expect(page.locator("#answer")).to_contain_text("A live reply")
            page.click("#next-turn")
            expect(page.locator("#answer")).to_contain_text(item["answer"])
            expect(page.locator('[data-action="run"]')).to_be_disabled()
            page.click("#return-live")
            expect(page.locator("#phase")).to_contain_text("Recording stopped")
            print(
                "Native display, dedicated XFCE workspace, clipboard, two isolated PTYs, reset shortcuts, history and read-only playback passed"
            )
        finally:
            if "keys" in locals():
                keys.terminate()
                keys.wait(timeout=3)
                keys.channel.close()
            ctx.close()


if __name__ == "__main__":
    desktop()
