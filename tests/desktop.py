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
from src import logbook, rich_panel, telemetry, workspace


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
            ],
        )
        try:
            page = next((p for p in ctx.pages if p.url == rich_panel.URL), ctx.pages[0])
            page.wait_for_function(
                "typeof window.renderDesk==='function'", timeout=5000
            )
            page.set_default_timeout(5000)
            display = rich_panel.Display(page, target)
            display.update()
            window = rich_panel.find_window()
            assert window, workspace.read("wmctrl", "-lpx")
            workspace.move(window[0], target, focus=True)
            page.wait_for_timeout(150)
            assert rich_panel.find_window()[1] == target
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
            clip = subprocess.check_output(
                ["xclip", "-selection", "clipboard", "-o"], timeout=3, text=True
            )
            assert clip == display.samples[0]["code"]
            page.click('[data-action="run"]')
            expect(page.locator('[data-action="run"]')).to_have_text("Opened")
            expect(page.locator("#console-tabs button")).to_have_count(1)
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
            keys = rich_panel.shortcut()
            try:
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
            finally:
                keys.terminate()
                keys.wait(timeout=3)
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
            ctx.close()


if __name__ == "__main__":
    desktop()
