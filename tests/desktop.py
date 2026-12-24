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
                "--start-maximized",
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
            workspace.move(window[0], target, focus=True, fullscreen=True)
            page.wait_for_timeout(150)
            assert rich_panel.find_window()[1] == target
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
            windows = [
                r
                for r in workspace.read("wmctrl", "-lpx").splitlines()
                if "RoleplayExample" in r
            ]
            assert len(windows) == 1 and windows[0].split()[1] == target, windows
            # Closing the terminal must leave the desk window and the selected workspace intact.
            workspace.run("wmctrl", "-ic", windows[0].split()[0])
            page.wait_for_timeout(500)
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
                "Native display, dedicated XFCE workspace, clipboard, new Kitty, history and read-only playback passed"
            )
        finally:
            ctx.close()


if __name__ == "__main__":
    desktop()
