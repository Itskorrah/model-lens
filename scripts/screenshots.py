"""Capture the packaged offline report for docs using an isolated test browser."""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


def capture(report: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1440, "height": 1200}, offline=True, locale="en-AU"
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: errors.append(message.text) if message.type == "error" else None,
        )
        page.goto(report.resolve().as_uri())
        print(page.locator("body").inner_text()[:500])
        if errors:
            raise RuntimeError(errors)

        def shot(name: str) -> None:
            page.screenshot(
                path=folder / (name + ".png"),
                full_page=name in {"overview", "policy"},
                animations="disabled",
            )

        shot("overview")
        if page.locator("#window").count():
            browser.close()
            return
        page.get_by_role("button", name="Optimisation", exact=True).click()
        shot("policy")
        page.get_by_role("button", name="Overview", exact=True).click()
        if page.locator(".cell.failed").count():
            page.locator(".cell.failed").first.click()
            shot("inspector")
            page.keyboard.press("Escape")
        page.set_viewport_size({"width": 390, "height": 844})
        shot("mobile")
        if errors:
            raise RuntimeError(errors)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("folder", type=Path)
    a = parser.parse_args()
    capture(a.report, a.folder)
