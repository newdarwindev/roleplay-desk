"""Test a new local session with a synthetic clock and no media access."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(
    os.environ.get("ROLEPLAY_TEST_RESOURCES", Path(__file__).resolve().parents[1])
)
DESK = ROOT / "scripts/desk"
BANK = json.loads((ROOT / "mock/questions.json").read_text())
SHOTS = os.environ.get("PRACTICE_REPORT_SHOTS")


def snapshot(page, step):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if SHOTS:
        path = Path(SHOTS)
        path.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=path / f"{step}.png", full_page=True)


def exercise(page, url, home, checkpoint=None):
    errors, sent, external = [], [], []
    origin = url.split("/#")[0]

    def pause(name):
        if checkpoint:
            checkpoint(page, name)

    page.on("pageerror", lambda e: errors.append(str(e)))

    def observe(request):
        if not request.url.startswith(origin + "/"):
            external.append(request.resource_type)
        if request.url == origin + "/report":
            sent.append(request.post_data_json)

    page.on("request", observe)
    page.add_init_script("""
        window.offset = 0;
        Date.now = () => Date.UTC(2026,11,26,10,0,0) + window.offset * 1000;
        navigator.mediaDevices.getUserMedia = () => { throw new Error("No media in practice"); };
    """)

    def act(at, selector):
        page.evaluate("(n) => window.offset=n", at)
        page.locator("#" + selector).click()

    folder = home / "reports"
    page.goto(url)
    expect(page.locator("#bank option")).to_have_count(100)
    snapshot(page, "start")
    pause("start")
    assert not folder.exists()
    act(0, "start")
    expect(page.locator("#answer")).to_have_text(BANK[0]["answer"])
    act(5, "interviewer")
    act(20, "candidate")
    act(50, "pause")
    expect(page.locator("#candidate")).to_be_disabled()
    act(60, "pause")
    act(62, "candidate")
    snapshot(page, "timing")
    pause("timing")
    act(72, "done")
    page.locator("#choice").select_option("wording")
    page.locator("#reason").fill("Use a shorter prompt.")
    pause("requested")
    act(75, "next")
    expect(page.locator("#bank option")).to_have_count(99)
    act(80, "start")
    act(85, "candidate")
    act(95, "done")
    page.locator("#choice").select_option("scrap")
    page.locator("#reason").fill("Duplicate question.")
    pause("discard")
    act(100, "next")
    act(110, "start")
    act(115, "candidate")
    act(125, "done")
    page.locator("#choice").select_option("discard")
    act(130, "next")
    act(135, "start")
    act(140, "candidate")
    act(145, "done")
    page.locator("#choice").select_option("keep")
    act(150, "finish")
    assert not folder.exists()
    expect(page.locator("#turns textarea")).to_have_count(2)
    first = page.locator("#turns textarea").first
    first.fill("An unreviewed transcript.")
    page.locator("#turns input").first.check()
    first.fill(BANK[0]["answer"] + " extra")
    expect(page.locator("#turns input").first).not_to_be_checked()
    page.locator("#turns input").first.check()
    pause("retained")
    page.locator("#confirm").check()
    first_end = page.locator("#intervals .interval").first.locator("input").last
    first_end.fill("19")
    expect(page.locator("#save")).to_be_disabled()
    page.locator("#add").click()
    page.locator("#intervals .interval").last.get_by_text("Remove").click()
    expect(page.locator("#save")).to_be_disabled()
    snapshot(page, "review")
    page.set_viewport_size({"width": 360, "height": 780})
    snapshot(page, "mobile")
    pause("review")
    page.locator("#confirm").check()
    with page.expect_response(origin + "/report", timeout=60000) as pending:
        act(160, "save")
    response = pending.value
    assert response.ok, (response.status, response.text()[:200])
    assert response.headers["content-type"] == "application/pdf"
    expect(page.locator("#open")).to_have_attribute("target", "_blank")
    expect(page.locator("#result")).to_be_visible(timeout=15000)
    pause("report-saved")
    assert page.locator("#open").get_attribute("href").startswith("blob:")
    # Some Chromium builds return an empty DevTools response body after
    # fetch consumes a PDF as a blob. Read the actual preview the user gets.
    with page.expect_download(timeout=15000) as preview:
        page.locator("#open").evaluate("""link => {
            const download = document.createElement("a");
            download.href = link.href;
            download.download = "preview.pdf";
            download.click();
        }""")
    preview.value.save_as(home / "preview.pdf")
    content = (home / "preview.pdf").read_bytes()
    assert len(content) == int(response.headers["content-length"])
    assert content.startswith(b"%PDF-") and content.rstrip().endswith(b"%%EOF")
    expect(page.locator("#turns textarea")).to_have_count(0)
    assert not external and not errors, (errors, external)
    assert len(sent) == 1
    data = sent[0]
    assert set(data) == {
        "session_id",
        "timezone",
        "started_at",
        "stopped_at",
        "timing_reviewed",
        "intervals",
        "turns",
    }
    assert (
        data["turns"][0]["verified"]
        and data["turns"][0]["transcript"] == BANK[0]["answer"] + " extra"
    )
    assert "reference" not in json.dumps(sent)
    assert all("transcript" not in turn for turn in data["turns"][1:])
    assert not (home / "Movies").exists()
    pdf = folder / "practice-2026-12-26-r001.pdf"
    assert pdf.read_bytes() == content
    with sqlite3.connect(f"file:{folder}/practice.sqlite3?mode=ro", uri=True) as db:
        metrics = json.loads(
            db.execute("SELECT metrics_json FROM daily_reports").fetchone()[0]
        )
        assert BANK[0]["answer"] not in "\n".join(db.iterdump())
    day = metrics["days"][-1]
    assert (day["elapsed_seconds"], day["active_seconds"], day["speaking_seconds"]) == (
        150,
        79,
        65,
    ), day
    assert day["changes"] == {"wording": 1, "difficulty": 0, "follow_up": 0, "scrap": 1}
    assert (day["retained_questions"], day["discarded_questions"], day["scored"]) == (
        2,
        2,
        1,
    )
    assert (day["correct"], day["ref_words"], day["insertions"], day["wer"]) == (
        10,
        10,
        1,
        0.1,
    )
    act(170, "restart")
    expect(page.locator("#bank option")).to_have_count(100)
    snapshot(page, "mobile-start")
    page.locator("#bank").select_option("100")
    act(180, "start")
    expect(page.locator("#answer")).to_have_text(BANK[-1]["answer"])
    snapshot(page, "mobile-timing")
    assert not external and not errors, (errors, external)


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        home = Path(tmp)
        process = subprocess.Popen(
            [str(DESK), "report", "--directory", str(home / "reports"), "session"],
            stdout=subprocess.PIPE,
            env={**os.environ, "HOME": str(home), "PYTHONNOUSERSITE": "1"},
            text=True,
            cwd=tmp,
        )
        try:
            url = process.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            browser = pw.chromium.launch(
                executable_path=shutil.which("chromium")
                or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                headless=True,
            )
            page = browser.new_page(
                viewport={"width": 1180, "height": 850}, timezone_id="Asia/Tbilisi"
            )
            exercise(page, url, home)
            browser.close()
        finally:
            process.terminate()
            process.wait(timeout=10)
    print(
        "Verified manual timing, review, question decisions, local scoring and daily PDF."
    )


if __name__ == "__main__":
    main()
