"""Check read-only seven-day progress and preview of one saved synthetic PDF."""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import date
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from practice_browser import launch_chromium, practice, snapshot


def run(outputs: Path | None = None):
    from scripts.practice_report import daily, ingest

    if outputs:
        outputs.mkdir(parents=True, exist_ok=True)
    from practice_week import week

    with tempfile.TemporaryDirectory(prefix="roleplay-practice-progress-") as temporary:
        home = Path(temporary) / "home"
        reports = home / "Reports"
        ingest(reports, home, json.dumps(week()))
        daily(reports, date(2026, 12, 26))
        originals = {
            path: path.read_bytes() for path in reports.iterdir() if path.is_file()
        }
        with sync_playwright() as playwright:
            browser = launch_chromium(playwright)
            try:
                with practice(
                    browser, home, storage=False, timezone_id="Asia/Tbilisi"
                ) as page:
                    page.click("#insights-tab")
                    picker = page.locator("#insights-day")
                    expect(picker).to_have_value("2026-12-26")
                    expect(picker.locator("option")).to_have_count(6)
                    expect(page.locator(".ip-bars button")).to_have_count(7)
                    expect(page.locator(".ip-stats dd")).to_have_count(4)
                    expect(page.locator(".ip-stats dd").first).not_to_have_text("—")
                    expect(page.locator(".ip-report")).to_have_count(1)
                    snapshot(page, "Seven-day-progress", outputs)

                    page.get_by_role("button", name="Preview PDF · Revision 1").click()
                    link = page.locator(
                        '#saved-reports a[aria-label="Open PDF · Revision 1"]'
                    )
                    expect(link).to_be_visible()
                    assert link.get_attribute("href").startswith("blob:")
                    assert link.get_attribute("target") == "_blank"

                    picker.select_option("2026-12-23")
                    expect(page.locator("#saved-reports")).to_contain_text(
                        "No PDF saved"
                    )
                    picker.select_option("2026-12-26")
                    expect(page.locator("#saved-reports .ip-report")).to_have_count(1)
            finally:
                browser.close()
        assert all(path.read_bytes() == content for path, content in originals.items())
        assert set(originals) == set(reports.iterdir())
    print("Seven-day progress and its exact saved PDF remained available read-only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outputs", type=Path)
    run(parser.parse_args().outputs)
