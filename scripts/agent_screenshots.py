"""Capture only the packaged, synthetic offline replay."""

import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from modellens.agent import benchmark_demo, replay, save

with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
    folder = Path(tmp) / "agent-demo"
    save(replay(), folder)
    browser = p.chromium.launch()
    page = browser.new_page(offline=True)
    page.goto((folder / "report.html").as_uri())
    page.set_viewport_size({"width": 1340, "height": 938})
    page.screenshot(path="docs/images/agent.png")
    page.set_viewport_size({"width": 375, "height": 900})
    page.screenshot(path="docs/images/agent-mobile.png", full_page=True)
    benchmark = Path(tmp) / "benchmark"
    save(benchmark_demo(), benchmark)
    page.goto((benchmark / "report.html").as_uri())
    for name, width, height in (("benchmark", 1360, 1024), ("benchmark-mobile", 390, 900)):
        page.set_viewport_size({"width": width, "height": height})
        page.screenshot(path=f"docs/images/{name}.png")
    browser.close()
