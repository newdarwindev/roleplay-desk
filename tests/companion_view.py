"""Exercise both the Mac-only floating view and the Strix browser origin."""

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


def check_resize(page, width, height):
    page.set_viewport_size({"width": width, "height": height})
    # ResizeObserver fits the formula to its new column before painting.
    # Measuring immediately can pair the old font size with the new width.
    bounds = page.evaluate("""async () => {
        await document.fonts.ready;
        await new Promise(done => requestAnimationFrame(
            () => requestAnimationFrame(done)));
        const answer = document.querySelector('#answer');
        return {
            width: innerWidth, height: innerHeight,
            documentWidth: document.documentElement.scrollWidth,
            answerWidth: answer.clientWidth, answerHeight: answer.clientHeight,
            contentWidth: answer.scrollWidth
        };
    }""")
    assert (bounds["width"], bounds["height"]) == (width, height), bounds
    assert bounds["documentWidth"] <= width and bounds["answerHeight"] > 100, bounds
    assert 0 < bounds["contentWidth"] <= bounds["answerWidth"] + 1, bounds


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
                                "src/CaptureSafety.swift",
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
                for size in [
                    (690, 510),
                    (440, 360),
                    (940, 600),
                    (440, 360),
                    (940, 600),
                ]:
                    check_resize(page, *size)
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


def direct_browser(browser, target=None, root=ROOT / "panel"):
    """Exercise the real renderer at the Strix origin with synthetic controller replies."""
    from src.browser_views import ORIGIN, BrowserViews, Command, Expired, key
    from src.web_assets import MIME, assets

    allowed = assets(root)
    view = BrowserViews()
    api = Fictional()
    owner = key()
    ticket = view.native(
        api.sid,
        {
            "owner": owner,
            "action": "open",
            "keys": ["copy", "run", "next", "edit", "reset"],
        },
    )["invitation"]
    errors = []
    copied = []
    remote = browser.new_page(viewport={"width": 1280, "height": 780})
    remote.set_default_timeout(5500)
    remote.on("pageerror", lambda exc: errors.append(str(exc)))

    def snapshot(sid):
        assert sid == api.sid
        return {**api.request("panel"), "revision": str(api.number) * 64}

    def reply(route):
        request = route.request
        if not request.url.startswith(ORIGIN + "/") or request.method not in {
            "GET",
            "POST",
        }:
            errors.append("Unexpected network destination")
            route.abort()
            return
        path = request.url[len(ORIGIN) :]
        if request.method == "GET":
            file = path[1:] or "index.html"
            if file not in allowed:
                route.fulfill(status=404, body="")
            else:
                route.fulfill(path=root / file, content_type=MIME[Path(file).suffix])
            return
        assert request.headers["origin"] == ORIGIN
        assert "#" not in request.url and "authorization" not in request.headers
        try:
            result = view.page(
                path, request.headers["x-desk-view"], request.post_data_json, snapshot
            )
        except Expired:
            route.fulfill(status=410, json={})
            return
        if isinstance(result, Command):
            action = result.message["action"]
            if action == "select":
                result = True
            elif action == "copy":
                copied.append(result.message["info"]["index"])
                result = "Copied"
            elif action == "run":
                result = "Opened on Strix"
            elif action == "reset":
                api.number += 1
                result = True
        route.fulfill(json=result)

    remote.route("**/*", reply)
    try:
        remote.goto(ORIGIN + "/")
        expect(remote.locator("#answer")).to_contain_text("Open Desk in Safari")
        assert not remote.locator(".example").count()
        remote.goto(ORIGIN + "/#" + ticket)
        expect(remote.locator("#spoken")).to_contain_text("intersection")
        assert remote.url == ORIGIN + "/"
        assert remote.title() == "Roleplay Desk · Strix"
        expect(remote.locator(".katex-html").first).to_be_visible()
        expect(remote.locator("#reset-problem kbd")).to_have_text("⌃⌥P")
        expect(remote.locator("#profile")).to_be_hidden()
        expect(remote.locator("#terminals")).to_be_hidden()
        remote.evaluate("document.fonts.ready")
        if target:
            remote.screenshot(path=str(target / "browser.png"))
        remote.click('[data-action="copy"]')
        expect(remote.locator("#shortcut-note")).to_contain_text("next word")
        assert copied == [0]
        run = remote.locator('[data-action="run"]')
        run.click()
        expect(run).to_have_text("Opened on Strix")
        remote.click("#reset-problem")
        expect(remote.locator(".example")).to_have_count(0)
        view.expire("")
        expect(remote.locator("#answer")).to_contain_text("View ended")
        assert not errors, errors
    finally:
        remote.close()
    print(
        "Strix origin, unpaired waiting page, fragment cleanup, paired controls and expiry passed."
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
            direct_browser(
                browser,
                Path(sys.argv[1]) if len(sys.argv) > 1 else None,
                Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "panel",
            )
        finally:
            browser.close()
