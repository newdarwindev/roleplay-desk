"""Exercise the in-session, memory-only whiteboard with synthetic text."""

import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import STARTER_ID, launch_chromium, practice, select


def drag(page, start, end):
    box = page.locator(".pb-canvas").bounding_box()
    page.mouse.move(
        box["x"] + box["width"] * start[0], box["y"] + box["height"] * start[1]
    )
    page.mouse.down()
    page.mouse.move(
        box["x"] + box["width"] * end[0],
        box["y"] + box["height"] * end[1],
        steps=5,
    )
    expect(page.locator(".pb-preview")).to_be_visible()
    page.mouse.up()


def run():
    with tempfile.TemporaryDirectory(prefix="roleplay-whiteboard-") as temporary:
        home = Path(temporary) / "home"
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                with practice(browser, home) as page:
                    select(page, STARTER_ID)
                    page.check('input[value="interviewer"]')
                    page.click("#start")
                    prompt = page.locator("#prompt").inner_text()
                    page.click("#draw")
                    dialog = page.locator(".pb-dialog")
                    expect(dialog).to_be_visible()
                    expect(page.locator(".pb-question")).to_have_text(prompt)

                    page.get_by_role("button", name="Block", exact=True).click()
                    drag(page, (0.12, 0.18), (0.42, 0.52))
                    expect(page.locator(".pb-block")).to_have_count(1)
                    page.get_by_role("button", name="Arrow", exact=True).click()
                    drag(page, (0.46, 0.42), (0.78, 0.72))
                    expect(page.locator(".pb-arrow")).to_have_count(1)

                    unsafe_label = "<script>fictional map node</script>"
                    page.get_by_role("button", name="Label", exact=True).click()
                    page.get_by_role("textbox", name="Label text").fill(unsafe_label)
                    page.locator(".pb-canvas").click(position={"x": 330, "y": 240})
                    expect(page.locator(".pb-label")).to_have_text(unsafe_label)
                    expect(page.locator(".pb-label script")).to_have_count(0)
                    expect(
                        page.get_by_role("button", name="Undo last action")
                    ).to_be_enabled()
                    page.get_by_role("button", name="Undo last action").click()
                    expect(page.locator(".pb-label")).to_have_count(0)
                    page.get_by_role("button", name="Redo last action").click()
                    expect(page.locator(".pb-label")).to_have_text(unsafe_label)
                    page.get_by_role("button", name="Clear whiteboard").click()
                    expect(page.locator(".pb-shape")).to_have_count(0)

                    # A round shares its scratch work across follow-ups.
                    page.get_by_role("button", name="Label", exact=True).click()
                    page.locator(".pb-label-input").fill("State check")
                    page.locator(".pb-canvas").click(position={"x": 370, "y": 290})
                    page.get_by_role("button", name="Close whiteboard").click()
                    page.click("#advance")
                    page.click("#advance")
                    page.click("#draw")
                    expect(page.locator(".pb-label")).to_have_text("State check")
                    page.set_viewport_size({"width": 360, "height": 740})
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= innerWidth"
                    )
                    canvas = page.locator(".pb-canvas-wrap").bounding_box()
                    assert canvas["x"] >= 0 and canvas["x"] + canvas["width"] <= 360
                    page.keyboard.press("Escape")
                    expect(dialog).to_be_hidden()
                    stored = page.evaluate("Object.values(sessionStorage).join(' ')")
                    assert prompt not in stored and unsafe_label not in stored
            finally:
                browser.close()
    print(
        "Whiteboard drawing, labels, undo/redo, round retention, and narrow layout passed."
    )


if __name__ == "__main__":
    run()
