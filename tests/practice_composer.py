"""Compose, review, save, and reopen a fictional two-round AI practice set."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import launch_chromium, practice, select, snapshot

TITLE = "Fictional city map assistant"


def fill_round(editor, index, topic, prompt):
    card = editor.locator(".composer-round").nth(index)
    card.get_by_label("Topic").fill(topic)
    card.get_by_label("Main question").fill(prompt)
    card.get_by_label("Example answer", exact=True).fill(
        "Keep the answer tied to one versioned record, validate the request, and name a recovery check."
    )
    card.get_by_label("Follow-up 1 question").fill(
        f"What happens after a delayed update in {topic.lower()}?"
    )
    card.get_by_label("Follow-up 1 example answer").fill(
        "Read the current state before retrying, then confirm the operation completed once."
    )
    card.get_by_label("Follow-up 2 question").fill(
        f"How would you measure a safe rollout for {topic.lower()}?"
    )
    card.get_by_label("Follow-up 2 example answer").fill(
        "Compare a fixed sample, monitor failure and latency, and retain a quick rollback."
    )
    card.get_by_label("Rubric criteria, one per line").fill(
        "Names a stable version\nExplains a recovery check"
    )


def create_set(page, home: Path, outputs: Path | None = None):
    from src.practice_library import Library

    before = Library(home).catalog()["entries"]
    page.click("#compose-start")
    editor = page.locator("#compose")
    editor.get_by_label("Scenario title").fill(TITLE)
    editor.get_by_label("Scenario summary").fill(
        "Design a fictional service that keeps a city map assistant current and useful."
    )
    editor.get_by_label("Practice duration").select_option("30")
    fill_round(editor, 0, "Map updates", "How do you publish a corrected street map?")
    fill_round(
        editor,
        1,
        "Service health",
        "How do you keep map answers available during an update?",
    )

    # Reordering and the review round-trip preserve all user-entered fields.
    page.get_by_role("button", name="Move up").nth(1).click()
    expect(page.locator(".composer-round legend")).to_have_text(["Round 1", "Round 2"])
    page.get_by_role("button", name="Move down").first.click()
    expect(page.locator(".composer-round legend")).to_have_text(["Round 1", "Round 2"])
    page.get_by_role("button", name="Review interview").click()
    expect(page.get_by_role("heading", name="Review your interview")).to_be_visible()
    expect(page.locator(".composer-review-round")).to_have_count(2)
    expect(page.locator(".composer-review")).to_contain_text("30 minutes · 2 rounds")
    snapshot(page, "Composed-interview-review", outputs)
    page.get_by_role("button", name="Back to editing").click()
    expect(editor.get_by_label("Scenario title")).to_have_value(TITLE)
    expect(editor.locator(".composer-round")).to_have_count(2)
    page.get_by_role("button", name="Review interview").click()
    page.get_by_role("button", name="Save scenario").click()

    expect(page.locator("#title")).to_have_text(TITLE)
    expect(page.locator("#choices button")).to_have_count(2)
    expect(page.locator("#question-count")).to_contain_text("2 rounds")
    catalog = Library(home).catalog()["entries"]
    assert len(catalog) == len(before) + 1
    entry = catalog[-1]
    assert entry["revision"] == 1 and entry["count"] == 2
    saved = Library(home).scenario(entry)
    assert [round_["topic"] for round_ in saved["questions"]] == [
        "Map updates",
        "Service health",
    ]
    assert "project" not in saved
    select(page, saved["id"], TITLE)
    page.check('input[value="interviewer"]')
    page.click("#start")
    expect(page.locator("#prompt")).to_have_text(saved["questions"][0]["prompt"])
    expect(page.locator("#visible-select")).to_be_visible()
    expect(page.locator("#model")).to_be_hidden()
    page.click("#visible-select")
    page.locator("#prompt").click()
    expect(page.locator(".vp-candidate")).to_have_text(saved["questions"][0]["prompt"])
    return saved


def run(outputs: Path | None = None):
    if outputs:
        outputs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="roleplay-practice-compose-") as temporary:
        home = Path(temporary) / "home"
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                with practice(browser, home, storage=False) as page:
                    saved = create_set(page, home, outputs)
                assert saved["id"].startswith("custom-compose-")
            finally:
                browser.close()
    print(
        "A reviewed two-round synthetic interview was saved, reopened, and practised."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outputs", type=Path)
    run(parser.parse_args().outputs)
