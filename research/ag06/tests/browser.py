"""Optional Playwright checks on the bundled, unscored example only."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from research.ag06.bank import library_html
from tests.practice_browser import launch_chromium


def check(browser, index, width, height, screenshots):
    page = browser.new_page(viewport=dict(width=width, height=height), offline=True)
    errors, requests = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: requests.append(r.url))
    page.goto(index.as_uri())
    expect(page.get_by_role("article")).to_have_count(12)
    expect(page.get_by_text("Fox asks · Owl answers")).to_be_visible()
    expect(page.locator("details[open]")).to_have_count(0)
    for answer in page.locator("details > p").all():
        expect(answer).to_be_hidden()
    page.get_by_label("Swap roles").focus()
    page.keyboard.press("Space")
    expect(page.get_by_text("Owl asks · Fox answers")).to_be_visible()
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page.locator("details > p").first).to_be_visible()
    expect(page.locator("details[open]")).to_have_count(1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if screenshots:
        page.screenshot(path=screenshots / f"example-{width}.png")
    page.keyboard.press("Enter")
    expect(page.locator("details[open]")).to_have_count(0)
    for details in page.locator("details").all():
        details.locator("summary").click()
        expect(details.locator("p")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors and requests == [index.as_uri()], (errors, requests)
    page.close()
    print(
        f"{width} x {height} · 12 reveals, role swap, keyboard, no overflow, no network"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as playwright:
        index = Path(tmp) / "index.html"
        index.write_text(library_html(), encoding="utf-8")
        browser = launch_chromium(playwright)
        try:
            for width, height in [(360, 800), (768, 1024), (1280, 960)]:
                check(browser, index, width, height, args.screenshots)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
