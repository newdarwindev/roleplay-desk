"""Browser interaction against the actual loopback service and bundled renderer."""

import json
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_companion import Fictional

from scripts.companion import Bridge, LocalServer


def check(browser, target=None, root=ROOT / "panel"):
    api = Fictional()
    messages = []
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        link = folder / ".connection.json"
        bridge = Bridge(folder, lambda **m: messages.append(m), lambda _: api)
        with LocalServer(bridge, root) as server:
            thread = threading.Thread(
                target=server.serve_forever, args=(0.05,), daemon=True
            )
            thread.start()
            page = browser.new_page(viewport={"width": 1280, "height": 780})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "request",
                lambda r: (
                    errors.append("unrecognized origin")
                    if not r.url.startswith("http://" + server.host + "/")
                    else None
                ),
            )
            try:
                page.goto(server.url())
                expect(page.locator("#phase")).to_contain_text("Standing by")
                assert page.url == "http://" + server.host + "/"
                link.write_text(json.dumps({"session": api.sid, "key": "fictional"}))
                run = page.locator('[data-action="run"]')
                expect(run).to_be_enabled()
                expect(page.locator("#profile")).to_be_hidden()
                expect(page.locator("#terminals")).to_be_hidden()
                expect(page.locator("#spoken")).to_contain_text("intersection")
                expect(page.locator(".katex-html").first).to_be_visible()
                page.evaluate("document.fonts.ready")
                if target:
                    target.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(target / "browser.png"))
                    if sys.platform == "darwin":
                        binary = ROOT / "build/guide-menu/float"
                        binary.parent.mkdir(parents=True, exist_ok=True)
                        subprocess.run(
                            [
                                "swiftc",
                                "-swift-version",
                                "5",
                                "src/MacField.swift",
                                "src/MacCompanion.swift",
                                "tests/mac_floating.swift",
                                "-o",
                                str(binary),
                            ],
                            check=True,
                        )
                        subprocess.run(
                            [str(binary), str(target / "floating.png")],
                            check=True,
                            input=server.url() + "\n",
                            text=True,
                            timeout=22,
                        )
                for width, height in [(690, 510), (440, 360), (940, 600)]:
                    page.set_viewport_size({"width": width, "height": height})
                    assert page.evaluate("""document.documentElement.scrollWidth<=innerWidth &&
                       document.querySelector('#answer').clientHeight>100 &&
                       document.querySelector('#answer').scrollWidth<=document.querySelector('#answer').clientWidth+1""")
                page.click('[data-action="copy"]')
                expect(page.locator("#shortcut-note")).to_contain_text("next word")
                assert [row["copy"] for row in messages if "copy" in row] == [
                    api.request("panel")["examples"][0]["code"]
                ]
                await_run = "Opened on Strix"
                run.click()
                expect(run).to_have_text(await_run)
                assert sum(k == "execute" for k, _ in api.calls) == 1
                api.allowed = False
                expect(run).to_be_disabled()
                expect(run).to_contain_text("Allow on Strix")
                page.click("#reset-problem")
                expect(page.locator(".example")).to_have_count(0)
                link.unlink()
                expect(page.locator("#answer")).to_contain_text("View ended")
                assert not errors, errors
            finally:
                page.close()
                server.shutdown()
                thread.join(timeout=1)
    print(
        "Loopback view, local copy, isolated execution, reset, view expiry and renderer sizes passed."
    )


if __name__ == "__main__":
    with sync_playwright() as pw:
        path = (
            shutil.which("chromium")
            or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        )
        browser = pw.chromium.launch(
            executable_path=path if Path(path).is_file() else None, headless=True
        )
        try:
            check(
                browser,
                Path(sys.argv[1]) if len(sys.argv) > 1 else None,
                Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "panel",
            )
        finally:
            browser.close()
