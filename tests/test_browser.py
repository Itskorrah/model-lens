"""Browser checks run against the installed report with networking switched off."""

import json
import os

import pytest

from modellens import (
    Case,
    Prediction,
    Suite,
    System,
    evaluate,
    monitor,
    write_bundle,
    write_history,
)
from modellens.demo import demo

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(os.getenv("LENS_BROWSER") != "1", reason="opt-in browser suite"),
]


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        engine = getattr(p, os.getenv("LENS_BROWSER_ENGINE", "chromium"))
        b = engine.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    session = browser.new_context(offline=True)
    page = session.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "request",
        lambda r: (
            errors.append("unexpected network access")
            if r.url.startswith(("https:", "http:"))
            else None
        ),
    )
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.set_default_timeout(12000)
    yield page
    session.close()
    assert not errors


@pytest.mark.parametrize("width", [360, 1440])
def test_inspect_filter_route_download(page, tmp_path, width):
    path = tmp_path / "demo"
    report = write_bundle(demo(), path)
    page.set_viewport_size({"width": width, "height": 940})
    page.goto((path / "report.html").as_uri())
    assert page.locator(".cell").count() == 80
    assert page.locator(".cell.fixed").count() == 5
    assert page.locator("body").evaluate("e => e.scrollWidth <= window.innerWidth")
    assert page.locator("nav").evaluate("e => e.scrollWidth <= e.clientWidth+1")
    page.locator(".cell.failed").first.click()
    assert page.locator("dialog").is_visible()
    assert page.locator("dialog ins").first.inner_text() == "_s"
    page.keyboard.press("ArrowRight")
    assert page.locator("#detail-title").inner_text() == "edit-26-01"
    page.keyboard.press("Escape")
    assert not page.locator("dialog").is_visible()
    page.locator("#target").focus()
    page.select_option("#target", "direct")
    lost = page.locator('[data-filter="lost"]')
    assert lost.is_visible()
    lost.scroll_into_view_if_needed()
    lost.click()
    assert page.locator("tbody tr").count() == 25
    page.locator("#search").fill("edit-21-")
    assert page.locator("tbody tr").count() == 5
    with page.expect_download() as capture:
        page.locator("#export-cases").click()
    assert len(capture.value.path().read_text(encoding="utf-8").splitlines()) == 5
    page.locator('#tabs [data-tab="policy"]').click()
    page.locator('button[data-pick="selected"]').click()
    assert page.locator("#target").input_value() == "selected"
    with page.expect_download() as exported:
        page.locator("#policy-export").click()
    assert json.loads(exported.value.path().read_text()) == report.policy.model_dump()
    page.locator('#tabs [data-tab="groups"]').click()
    page.locator("tbody button").first.click()
    assert page.locator("#ungroup").is_visible()
    page.locator("#ungroup").click()
    page.locator('[data-page="1"]').click()
    page.locator('#tabs [data-tab="details"]').click()
    assert page.get_by_text("Provenance").is_visible()


def test_untrusted_text_and_windows(page, tmp_path):
    value = "</script><img src=x onerror=alert(123)>"
    r = evaluate(
        Suite(name=value, baseline="test"),
        [Case(id="x", input=value, expected=value, groups={"group": value})],
        [System("test", lambda r: Prediction(output=r.input), value)],
    )
    out = tmp_path / "report"
    write_bundle(r, out)
    page.goto((out / "report.html").as_uri())
    assert page.locator("h1").inner_text() == value
    page.locator(".cell").click()
    assert page.locator("dialog").is_visible()
    assert page.locator("img").count() == 0
    write_history(monitor([r, r], "test"), tmp_path / "monitor")
    page.goto((tmp_path / "monitor/report.html").as_uri())
    page.select_option("#window", "0")
    assert page.locator("img").count() == 0
    assert page.locator("#window").input_value() == "0"


def test_planning_and_confusion_filters(page, tmp_path):
    from modellens import Classification

    suite = Suite(
        name="Volumes",
        baseline="simple",
        classification=Classification(labels=["red", "green"], positive="red"),
    )
    run = evaluate(
        suite,
        [Case(id="x", input=1, expected="red"), Case(id="y", input=2, expected="green")],
        [System("simple", lambda r: Prediction(output="green", review=r.input == 1), "1")],
    )
    write_bundle(run, tmp_path / "planner")
    page.goto((tmp_path / "planner/report.html").as_uri())
    page.locator('#tabs [data-tab="policy"]').click()
    page.locator('[data-param="volume"]').fill("200")
    page.locator('[data-param="minutes"]').fill("12")
    assert page.locator("#workload tbody tr td").nth(3).inner_text() == "20"
    assert page.locator("#workload tbody tr td").nth(4).inner_text() == "$800"
    assert page.locator("#workload tbody tr td").nth(6).inner_text() == "—"
    page.locator('#tabs [data-tab="groups"]').click()
    page.locator('[data-confusion="0,1"]').click()
    assert page.locator("tbody tr").count() == 1
    assert page.locator("tbody button").first.inner_text() == "x"


@pytest.mark.parametrize("width", [360, 1440])
def test_agent_explorer(page, tmp_path, width):
    from modellens.agent import replay, save

    e = replay()
    rows = e.attempts
    for i, row in enumerate(rows):
        if row.task == "returns" and row.profile == "concise":
            rows[i] = row.model_copy(
                update={"diff": row.diff + "\n</script><img src=x onerror=alert(1)>"}
            )
    out = tmp_path / "agent"
    save(e, out)
    page.set_viewport_size({"width": width, "height": 960})
    page.goto((out / "report.html").as_uri())
    assert page.locator("h1").inner_text() == "Keep current configuration"
    assert page.locator("body").evaluate("e=>e.scrollWidth<=window.innerWidth")
    page.locator("#jump").click()
    assert page.locator("tbody tr").count() == 1
    assert "max(0, units)" in page.locator("#inspect").inner_text()
    assert page.locator("img").count() == 0
    assert "--task returns --profile concise" in page.locator("#command").input_value()
    page.locator("#tune").focus()
    page.keyboard.press("Enter")
    page.locator("#profile").select_option("verbose")
    assert page.locator("tbody tr").count() == 4
    page.locator("#filter").select_option("Wins")
    assert "No matching" in page.locator("#inspect").inner_text()
    page.locator("#test").click()
    page.locator("td button").first.click()
    assert "current" in page.locator("#inspect").inner_text().lower()
    page.locator("summary").first.click()
    assert "AGENTS.md" in page.locator("#changes").inner_text()
    assert page.locator("body").evaluate("e=>e.scrollWidth<=window.innerWidth")


@pytest.mark.parametrize("width", [360, 1440])
def test_benchmark_dashboard(page, tmp_path, width):
    from modellens.agent import benchmark_demo, save

    path = tmp_path / "study"
    save(benchmark_demo(), path)
    page.set_viewport_size({"width": width, "height": 950})
    page.goto((path / "report.html").as_uri())
    assert page.locator("body").evaluate("el=>el.scrollWidth<=window.innerWidth")
    assert "19.8%" in page.locator("#hero").inner_text()
    assert page.locator("#ranking tbody tr").count() == 3
    page.locator("#sort").select_option("tokens")
    assert "high" in page.locator("#ranking tbody th").first.inner_text()
    page.locator("#base").select_option("xhigh")
    page.locator("#challenger").select_option("current")
    page.locator("#filter").select_option("Regressions")
    assert page.locator("#matrix tbody tr").count() == 1
    page.locator("#matrix td button").last.focus()
    page.keyboard.press("Enter")
    assert "max(0, units)" in page.locator("#attempts").inner_text()
    assert page.locator("#attempts li").count() == 4
    assert "--task returns" in page.locator("#command").input_value()
    page.locator("#method summary").click()
    assert "equivalence" in page.locator("#rules").inner_text()


@pytest.mark.parametrize("width", [360, 1440])
def test_ungraded_attempts_have_no_ranking(page, tmp_path, width):
    from modellens.agent import benchmark_demo, save

    e = benchmark_demo()
    row = e.attempts[0]
    e.attempts[0] = row.model_copy(
        update={"status": "provider", "checks": [], "changes": {}, "diff": ""}
    )
    out = tmp_path / "invalid"
    save(e, out)
    page.set_viewport_size({"width": width, "height": 900})
    page.goto((out / "report.html").as_uri())
    assert page.locator("h1").inner_text() == "Comparison blocked"
    assert "Ungraded" in page.locator("#matrix").inner_text()
    assert "provider" in page.locator("#attempts").inner_text()
    assert "Pareto" not in page.locator("body").inner_text()
    assert "Regressions" not in page.locator("body").inner_text()
    page.locator("#matrix button.pass").first.click()
    assert "Target" in page.locator("#attempts").inner_text()
    assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")


@pytest.mark.parametrize("width", [360, 1152])
def test_audit_report_offline(page, tmp_path, width):
    from modellens.cli import main

    out = tmp_path / "example"
    assert main(["try", "-o", str(out)]) == 0
    page.set_viewport_size({"width": width, "height": 800})
    page.goto((out / "report.html").as_uri())
    assert page.locator("article").count() == 2
    page.get_by_text("Inspect patch").click()
    assert "refunded" in page.locator("article details pre").first.inner_text()
    with page.expect_download(timeout=5000) as saved:
        page.locator("a[download]").click()
    assert saved.value.suggested_filename == "test-01.patch"
    assert saved.value.path().read_bytes() == (out / "test-01.patch").read_bytes()
    assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
