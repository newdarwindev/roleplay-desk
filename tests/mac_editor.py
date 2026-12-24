"""Opt-in macOS test of actual text edits on a disposable Chrome page."""

import argparse
import secrets
import signal
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def timeout(*_):
    raise TimeoutError("The editor did not finish in time")


def check(executable):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            executable_path=CHROME,
            args=["--force-renderer-accessibility", "--no-first-run"],
        )
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            title = "DeskFixture-" + secrets.token_hex(8)
            page.set_content(
                f"<title>{title}</title>"
                "<h2>Roleplay Desk · temporary editor check</h2>"
                "<p>Please pause typing until this window closes.</p>"
                "<textarea id='linked' rows='8' cols='70'></textarea><br>"
                "<input id='selected' value='🪴 [old] suffix'>"
                "<input id='password' type='password' autocomplete='off'>"
                "<input id='readonly' readonly>"
            )
            page.evaluate(
                """() => {
                    window.edits = [];
                    document.addEventListener("input", e => edits.push(e.target.id));
                }"""
            )
            page.bring_to_front()
            with subprocess.Popen(
                [executable, title],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                cwd=ROOT,
            ) as editor:
                try:
                    signal.alarm(7)
                    for case in ["linked", "selected", "readonly", "password"]:
                        field = page.locator("#" + case)
                        field.click()
                        if case == "selected":
                            field.evaluate("node => node.setSelectionRange(4,7)")
                        page.wait_for_timeout(410 if case == "linked" else 170)
                        print(case, file=editor.stdin, flush=True)
                        for line in editor.stdout:
                            if line.strip() == "done":
                                break
                            print(line.strip(), flush=True)
                        else:
                            raise RuntimeError(f"Editor check failed for {case}")
                        if case == "linked":
                            assert (
                                field.input_value()
                                == "result = len(old_fields - new_fields)\n"
                            )
                        elif case == "selected":
                            assert field.input_value() == "🪴 [new value] suffix"
                        else:
                            assert not field.input_value()
                finally:
                    signal.alarm(0)
                    editor.stdin.close()
                    if editor.poll() is None:
                        editor.terminate()
            events = page.evaluate("window.edits")
            assert events.count("linked") >= 10 and events.count("selected") == 2
            assert set(events) == {"linked", "selected"}
            print(
                "Chrome verified linked edits, surrounding Unicode and protected inputs."
            )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--foreground", action="store_true", required=True)
    parser.parse_args()
    signal.signal(signal.SIGALRM, timeout)
    with tempfile.TemporaryDirectory(prefix="desk-editor-") as work:
        binary = Path(work) / "editor"
        subprocess.run(
            [
                "swiftc",
                "-swift-version",
                "5",
                "src/MacField.swift",
                "tests/mac_editor.swift",
                "-o",
                binary,
            ],
            cwd=ROOT,
            check=True,
        )
        check(binary)
