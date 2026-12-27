"""Cover all built-in AI design turns, timed review, and local progress."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import (
    STARTER_ID,
    launch_chromium,
    practice,
    select,
    snapshot,
)


def _turns(entry):
    for index, question in enumerate(entry["questions"]):
        yield index, 0, question["prompt"]
        for part, follow_up in enumerate(question["followUps"], 1):
            yield index, part, follow_up["prompt"]


def exercise(page, home: Path, outputs: Path | None = None, *, visual: bool = False):
    """Complete a synthetic 60-minute interviewer session and save its report."""
    from src.practice_library import Library

    entry = Library(home).scenario({"id": STARTER_ID, "revision": 1})
    page.evaluate(
        """() => {
          window.testTime = Date.UTC(2026, 11, 27, 4);
          Date.now = () => window.testTime;
        }"""
    )

    def advance(seconds):
        page.evaluate("n => window.testTime += n * 1000", seconds)

    select(page, STARTER_ID)
    expect(page.locator("#choices button")).to_have_count(1)
    page.check('input[value="interviewer"]')
    page.locator(".durations label").filter(has_text="60 min").click()
    page.check("#report-enable")
    expect(page.locator("#plan")).to_contain_text("both follow-ups")
    if visual:
        page.wait_for_timeout(3000)
    page.click("#start")
    expect(page.locator("#remaining")).to_have_text("60:00")
    expect(page.locator("#visible-select")).to_be_visible()
    if visual:
        page.wait_for_timeout(4000)

    capture = []
    page.on(
        "request",
        lambda request: (
            capture.append(request.post_data_json)
            if request.method == "POST" and request.url.endswith("/report")
            else None
        ),
    )
    for turn_number, (index, part, prompt) in enumerate(_turns(entry)):
        expect(page.locator("#prompt")).to_have_text(prompt)
        expect(page.locator("#model")).to_be_hidden()
        expect(page.locator("#assessment")).to_be_hidden()

        if turn_number == 0:
            # A saved suggestion keeps only a fictional request and its round.
            page.click("#suggest")
            page.locator('#proposal [name="request"]').fill(
                "Practice a synthetic recovery case for a delayed response."
            )
            page.locator('#proposal [name="topic"]').fill("Recovery")
            page.locator('#proposal [name="rationale"]').fill(
                "Exercise a clear timeout and retry decision."
            )
            page.click("#proposal .primary")
            expect(page.locator("#notice")).to_have_text(
                "Suggestion saved for local review."
            )

        page.click("#time-interviewer")
        advance(25)
        page.click("#time-candidate")
        advance(80)
        page.click("#advance")
        expect(page.locator("#assessment")).to_be_visible()
        if turn_number == 0:
            page.select_option("#report-change", "wording")
            page.fill("#report-reason", "Clarify the synthetic failure condition.")
            page.locator("#rubric input").first.check()
        page.click("#advance")

    expect(page.locator("#finished")).to_have_text("Practice complete")
    expect(page.locator("#report-review")).to_be_visible()
    expect(page.locator(".report-question")).to_have_count(12)
    expect(page.locator("#report-intervals .report-interval")).to_have_count(24)
    snapshot(page, "AI-practice-review", outputs)
    if visual:
        page.wait_for_timeout(4000)

    decisions = page.locator(".report-disposition")
    decisions.first.select_option("request")
    for index in range(1, 12):
        decisions.nth(index).select_option("keep")
    page.check("#report-confirm")
    expect(page.locator("#report-save")).to_be_enabled()
    page.click("#report-save")
    expect(page.locator("#report-result")).to_be_visible(timeout=15000)
    assert page.locator("#report-open").get_attribute("href").startswith("blob:")
    expect(page.locator("#report-actions button")).to_have_count(1)
    if visual:
        page.wait_for_timeout(3000)
    assert len(capture) == 1
    record = capture[0]
    assert record["id"] == STARTER_ID and record["revision"] == 1
    assert len(record["turns"]) == 12
    assert record["timing_reviewed"] is True
    assert all(item["answered_at"] is not None for item in record["turns"])
    assert "answer" not in record and "prompt" not in record

    page.get_by_role("button", name="Send to review · Question 1").click()
    expect(page.locator("#report-actions")).to_contain_text("In review queue")
    page.click("#insights-tab")
    expect(page.locator("#insights")).to_be_visible()
    expect(page.locator("#insights-body")).not_to_contain_text("Save your first")
    snapshot(page, "AI-practice-progress", outputs)
    if visual:
        page.wait_for_timeout(5000)
    return record


def run(outputs: Path | None = None):
    if outputs:
        outputs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="roleplay-practice-pilot-") as temporary:
        home = Path(temporary) / "home"
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                with practice(browser, home, storage=False) as page:
                    record = exercise(page, home, outputs)
                assert record["id"] == STARTER_ID
                assert not (home / "unrelated-data").exists()
            finally:
                browser.close()
    print(
        "One generic AI interview, all 12 turns, timing review, suggestions, and progress passed."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outputs", type=Path)
    run(parser.parse_args().outputs)
