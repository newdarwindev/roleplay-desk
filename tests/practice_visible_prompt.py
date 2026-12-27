"""Check deliberate visible-question confirmation before an answer is shown."""

import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import STARTER_ID, launch_chromium, practice, select


def run():
    with tempfile.TemporaryDirectory(prefix="roleplay-visible-prompt-") as temporary:
        home = Path(temporary) / "home"
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                with practice(browser, home) as page:
                    from src.practice_library import Library

                    entry = Library(home).scenario({"id": STARTER_ID, "revision": 1})
                    question = entry["questions"][0]
                    page.evaluate(
                        """() => {
                          window.confirmedQuestions = [];
                          document.addEventListener('practice:visible-prompt-confirmed',
                            event => window.confirmedQuestions.push(event.detail));
                        }"""
                    )
                    assert page.evaluate(
                        "visiblePromptPilot.supports({scenarioId:'ai-system-design', revision:1, questionCount:4})"
                    )
                    assert not page.evaluate(
                        "visiblePromptPilot.supports({scenarioId:'ai-system-design', revision:2, questionCount:4})"
                    )
                    select(page, STARTER_ID)
                    page.check('input[value="interviewer"]')
                    page.click("#start")
                    expect(page.locator("#visible-select")).to_be_visible()
                    expect(page.locator("#model")).to_be_hidden()
                    page.click("#visible-select")
                    expect(page.locator("#visible-pilot .vp-status")).to_contain_text(
                        "Now click the visible question area"
                    )
                    page.locator("#context").click()
                    expect(page.locator(".vp-candidate")).to_be_empty()
                    page.locator("#prompt").click()
                    expect(page.locator(".vp-candidate")).to_have_text(
                        question["prompt"]
                    )
                    confirm = page.get_by_role(
                        "button", name="Confirm question and show answer"
                    )
                    expect(confirm).to_be_enabled()
                    expect(page.locator("#model")).to_be_hidden()
                    confirm.click()
                    expect(page.locator("#model")).to_be_visible()
                    expect(page.locator("#answer")).to_have_text(question["answer"])
                    expect(page.locator("#visible-pilot .vp-status")).to_contain_text(
                        "Question confirmed"
                    )
                    expect(
                        page.get_by_role("button", name="Question confirmed")
                    ).to_be_disabled()
                    assert page.evaluate("confirmedQuestions.length") == 1
                    detail = page.evaluate("confirmedQuestions[0]")
                    assert detail == {
                        "scenarioId": STARTER_ID,
                        "revision": 1,
                        "index": 0,
                        "part": 0,
                        "prompt": question["prompt"],
                        "spokenMatch": False,
                    }
                    page.click("#advance")
                    page.click("#advance")
                    follow_up = question["followUps"][0]
                    expect(page.locator("#prompt")).to_have_text(follow_up["prompt"])
                    expect(page.locator("#model")).to_be_hidden()
                    page.click("#visible-select")
                    page.locator("#prompt").click()
                    page.get_by_role(
                        "button", name="Confirm question and show answer"
                    ).click()
                    expect(page.locator("#answer")).to_have_text(follow_up["answer"])
                    assert page.evaluate("confirmedQuestions.length") == 2
            finally:
                browser.close()
    print("Visible prompt selection disclosed only the confirmed current turn.")


if __name__ == "__main__":
    run()
