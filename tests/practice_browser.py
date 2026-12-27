"""Offline Playwright coverage for the generic system-design practice app.

All browser state and any saved reports live under a fresh temporary home. The
only built-in scenario exercised here is the fictional AI system-design starter.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Browser, expect

ROOT = Path(
    os.environ.get("ROLEPLAY_TEST_RESOURCES", Path(__file__).resolve().parents[1])
).resolve()
sys.path.insert(0, str(ROOT))
STARTER_ID = "ai-system-design"
ALLOWED_POSTS = {
    "/catalog",
    "/scenario",
    "/compose",
    "/suggest",
    "/queue",
    "/review",
    "/report",
    "/insights",
    "/saved-pdf",
    "/saved-changes",
    "/send-change",
    "/review-report",
}

# Speech is deterministic and local. Capture APIs fail loudly if a page tries
# to reach for a microphone or camera while running a browser check.
STUB = """
window.lines = [];
Object.defineProperty(window, "speechSynthesis", {value: {
  addEventListener() {}, cancel() {},
  getVoices() { return [{lang:"en-US", localService:true}]; },
  speak(line) { window.lines.push(line.text); line.onstart?.(); line.onend?.(); }
}});
window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
Object.defineProperty(navigator, "mediaDevices", {get() {
  throw Error("Practice browser tests must not access capture devices");
}});
"""


def launch_chromium(playwright):
    """Launch the system Chrome used by the local recording and CI checks."""
    executable = (
        os.environ.get("ROLEPLAY_CHROMIUM_EXECUTABLE")
        or shutil.which("chromium")
        or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    )
    return playwright.chromium.launch(
        executable_path=executable if Path(executable).is_file() else None,
        args=["--disable-audio-output", "--mute-audio"],
    )


@contextmanager
def practice(
    browser: Browser,
    home: Path,
    *,
    storage: bool = True,
    video_dir: Path | None = None,
    timezone_id: str | None = None,
):
    """Run one local app in an isolated home and reject every external request."""
    from scripts.practice import web_server

    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    with web_server(home) as server:
        thread = threading.Thread(
            target=server.serve_forever, args=(0.05,), daemon=True
        )
        thread.start()
        context_options = {"viewport": {"width": 1280, "height": 800}}
        if video_dir is not None:
            context_options["record_video_dir"] = str(video_dir)
            context_options["record_video_size"] = {"width": 1280, "height": 800}
        if timezone_id is not None:
            context_options["timezone_id"] = timezone_id
        context = browser.new_context(**context_options)
        context.set_default_timeout(6000)
        errors: list[str] = []
        actions: list[str] = []
        base = server.url.split("#", 1)[0]

        def offline(route):
            url = route.request.url
            if url.startswith(base):
                route_path = "/" + url.removeprefix(base).split("?", 1)[0].lstrip("/")
                if route.request.method == "POST":
                    actions.append(route_path)
                return route.continue_()
            if url.startswith(
                ("chrome-extension:", "chrome:", "chrome-untrusted:", "data:", "blob:")
            ):
                return route.continue_()
            errors.append("External request: " + url.split("/", 3)[-1])
            return route.abort()

        context.route("**/*", offline)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script(STUB)
        if not storage:
            page.add_init_script(
                """Object.defineProperty(window, "sessionStorage", {
                     get() { throw new DOMException("Storage disabled", "SecurityError"); }
                   });"""
            )
        page.clock.install()
        try:
            page.goto(server.url)
            expect(page.locator("#choices button").first).to_be_visible()
            assert page.url == base
            yield page
            assert not errors, errors
            assert set(actions) <= ALLOWED_POSTS, actions
        finally:
            context.close()
            server.shutdown()
            thread.join(timeout=2)


def select(page, slug: str = STARTER_ID, title: str | None = None):
    """Select a scenario and check that the matching setup is active."""
    page.click(f'#choices button[data-id="{slug}"]')
    if title is not None:
        expect(page.locator("#title")).to_have_text(title)
    expect(page.locator("#start")).to_be_enabled()


def snapshot(page, name: str, outputs: Path | None):
    """Capture one full-page screenshot when a recording run requests it."""
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if outputs:
        outputs.mkdir(parents=True, exist_ok=True)
        page.evaluate(
            "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )
        page.screenshot(path=outputs / f"{name}.png", full_page=True)
