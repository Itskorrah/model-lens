"""Rebuild the README image from an actual run against the bundled synthetic shop."""

from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from modellens.audit.cli import EXAMPLE
from modellens.cli import main


def capture() -> None:
    destination = Path(__file__).resolve().parents[1] / "docs/images/audit.png"
    with TemporaryDirectory() as directory:
        root = Path(directory)
        repo = root / "shop"
        repo.mkdir()
        run(["git", "init", "-q"], cwd=repo, check=True)
        for path, body in EXAMPLE.items():
            (repo / path).write_bytes(body)
        audit, result = root / "review", root / "confirmed"
        if main(["audit", str(repo), "-o", str(audit)]) or main(
            ["confirm", str(audit), "--repo", str(repo), "--all", "-o", str(result)]
        ):
            raise RuntimeError("Example verification failed")
        if not (result / "tests.patch").is_file():
            raise RuntimeError("Missing example patch")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 950, "height": 1420}, offline=True)
            page.goto((result / "report.html").as_uri())
            bottom = page.locator("article").last.evaluate(
                "el => el.getBoundingClientRect().bottom"
            )
            page.screenshot(
                path=destination, clip={"x": 0, "y": 0, "width": 950, "height": bottom + 10}
            )
            browser.close()


if __name__ == "__main__":
    capture()
