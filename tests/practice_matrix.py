"""Verify every generic interview turn across both modes and all session lengths."""

import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import launch_chromium, practice, select

from src.practice_library import starter_sets


def exercise(page, entry, minutes, rehearsal):
    select(page, entry["id"], entry["title"])
    mode = "rehearsal" if rehearsal else "interviewer"
    page.check(f'input[value="{mode}"]')
    page.locator(".durations label").filter(has_text=f"{minutes} min").click()
    expect(page.locator("#report-enable")).not_to_be_checked()
    page.click("#start")
    outlines = page.evaluate("window.PRACTICE_ANSWER_OUTLINES['ai-system-design']")
    assert len(outlines) == 4 and all(len(items) == 3 for items in outlines)
    assert len({tuple(plan) for items in outlines for plan in items}) == 12
    turns = 0
    for index, question in enumerate(entry["questions"]):
        steps = [0, 1, 2] if minutes == 60 else [0, 2 if minutes == 45 else 1]
        for part in steps:
            if part and minutes != 60:
                expect(page.locator("#alternate")).to_be_visible()
                if part == 2:
                    page.click("#alternate")
            else:
                expect(page.locator("#alternate")).to_be_hidden()
            turn = question if not part else question["followUps"][part - 1]
            expect(page.locator("#prompt")).to_have_text(turn["prompt"])
            if rehearsal:
                expect(page.locator("#answer")).to_have_text(turn["answer"])
                expect(page.locator("#outline-points li")).to_have_text(
                    outlines[index][part]
                )
                page.click("#advance")
            expect(page.locator("#model")).to_be_hidden()
            expect(page.locator("#answer")).to_be_empty()
            expect(page.locator("#outline-points")).to_be_empty()
            page.click("#advance")
            expect(page.locator("#assessment")).to_be_visible()
            page.click("#reveal")
            expect(page.locator("#answer")).to_have_text(turn["answer"])
            expect(page.locator("#outline-points li")).to_have_text(
                outlines[index][part]
            )
            page.click("#advance")
            turns += 1
    expect(page.locator("#finished")).to_have_text("Practice complete")
    expect(page.locator("#report-review")).to_be_hidden()
    print(f"Verified {mode} at {minutes} minutes, {turns} turns.")
    return turns


def main():
    (entry,) = starter_sets()
    turns = 0
    with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
        browser = launch_chromium(playwright)
        try:
            home = Path(temporary) / "practice"
            for minutes in (30, 45, 60):
                for rehearsal in (False, True):
                    with practice(browser, home) as page:
                        turns += exercise(page, entry, minutes, rehearsal)
            assert turns == 56
            assert not (home / "Reports").exists()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
