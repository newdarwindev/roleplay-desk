"""Review a synthetic wording request and compare its saved revisions."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import launch_chromium, practice, snapshot
from practice_pilot import exercise


def run(outputs: Path | None = None):
    if outputs:
        outputs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="roleplay-practice-compare-") as temporary:
        home = Path(temporary) / "home"
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                with practice(browser, home, storage=False) as page:
                    exercise(page, home)
                    page.click("#review-tab")
                    change = page.locator("#queue button").filter(
                        has_text="Rewrite wording"
                    )
                    expect(change).to_have_count(1)
                    change.click()
                    expect(page.locator("#detail")).to_be_visible()
                    action = page.locator('#decision [name="action"]')
                    expect(action.locator('option[value="edit"]')).to_be_enabled()
                    action.select_option("edit")
                    revised = (
                        "A support assistant sees conflicting manual versions. "
                        "Trace a stale citation and prevent it from returning."
                    )
                    page.locator('#decision [name="replacement"]').fill(revised)
                    page.locator('#decision [name="example"]').fill(
                        "Keep one versioned index snapshot. Trace a claim through retrieval and context selection, then verify the cited span."
                    )
                    page.locator('#decision [name="criteria"]').fill(
                        "Names a versioned source\nExplains how to check citation support"
                    )
                    page.click("#apply")
                    expect(page.locator("#revision")).to_have_value("2")
                    expect(page.locator("#notice")).to_contain_text("Revision 2")
                    page.click("#review-tab")
                    page.select_option("#filter", "resolved")
                    request = page.locator("#queue button").filter(
                        has_text="Rewrite wording"
                    )
                    expect(request).to_have_count(1)
                    request.click()
                    compare = page.get_by_role("button", name="Compare revisions")
                    expect(compare).to_be_visible()
                    compare.click()
                    dialog = page.locator("#compare-revisions-dialog")
                    expect(dialog).to_be_visible()
                    expect(dialog.locator(".compare-turn")).to_have_text("Question 1")
                    expect(dialog.locator('[data-edition="original"]')).to_contain_text(
                        "Two editions give conflicting instructions"
                    )
                    expect(dialog.locator('[data-edition="approved"]')).to_contain_text(
                        revised
                    )
                    expect(
                        dialog.locator(
                            '[data-edition="original"] [data-field="rubric"]'
                        )
                    ).to_contain_text("Traces one versioned passage")
                    expect(
                        dialog.locator(
                            '[data-edition="approved"] [data-field="rubric"]'
                        )
                    ).to_contain_text("Names a versioned source")
                    snapshot(page, "AI-question-revisions", outputs)
                    page.set_viewport_size({"width": 360, "height": 740})
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= innerWidth"
                    )
                    snapshot(page, "AI-question-revisions-narrow", outputs)
                    page.keyboard.press("Escape")
                    expect(dialog).to_be_hidden()
            finally:
                browser.close()
    print("A reviewed AI question edit retained and compared its original revision.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outputs", type=Path)
    run(parser.parse_args().outputs)
