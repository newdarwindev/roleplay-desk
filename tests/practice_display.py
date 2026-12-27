"""Verify the separate answer window carries only the active practice turn."""

import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import STARTER_ID, launch_chromium, practice, select


def open_display(page):
    with page.context.expect_page() as popup:
        page.click("#display-open")
    panel = popup.value
    panel.set_default_timeout(6000)
    expect(panel.locator("#phase")).to_have_text("Your turn")
    expect(panel.locator("#history .said")).to_have_text(
        page.locator("#prompt").inner_text()
    )
    expect(page.locator("#display-close")).to_be_visible()
    assert not panel.locator("input,textarea,button,form,iframe,a").count()
    return panel


def run():
    with tempfile.TemporaryDirectory(prefix="roleplay-answer-window-") as temporary:
        home = Path(temporary) / "home"
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                with practice(browser, home) as page:
                    from src.practice_library import Library

                    entry = Library(home).scenario({"id": STARTER_ID, "revision": 1})
                    question = entry["questions"][0]
                    blank = page.context.new_page()
                    blank.goto(page.url + "display.html")
                    select(page, STARTER_ID)
                    page.check('input[value="interviewer"]')
                    page.click("#start")
                    panel = open_display(page)
                    expect(panel.locator("#answer")).not_to_contain_text(
                        question["answer"]
                    )
                    expect(blank.locator("#history")).to_be_empty()
                    expect(blank.locator("#answer")).not_to_contain_text(
                        question["answer"]
                    )

                    page.click("#advance")
                    expect(page.locator("#assessment")).to_be_visible()
                    page.click("#reveal")
                    expect(panel.locator("#phase")).to_have_text("Model answer")
                    expect(panel.locator("#answer")).to_contain_text(question["answer"])
                    page.click("#advance")
                    follow_up = question["followUps"][0]
                    expect(panel.locator("#history .said")).to_have_text(
                        follow_up["prompt"]
                    )
                    expect(panel.locator("#phase")).to_have_text("Your turn")
                    expect(panel.locator("#answer")).not_to_contain_text(
                        question["answer"]
                    )
                    page.click("#display-close")
                    expect(page.locator("#display-open")).to_be_visible()
                    expect(page.locator("#display-close")).to_be_hidden()
                    assert (
                        question["answer"] not in blank.locator("#answer").inner_text()
                    )
                    panel.close()
                    blank.close()
            finally:
                browser.close()
    print(
        "Answer window revealed the model answer only after the local practice action."
    )


if __name__ == "__main__":
    run()
