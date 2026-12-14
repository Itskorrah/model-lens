"""Portable views. HTML execution is restricted to the bundled application script."""

from __future__ import annotations

import base64
import hashlib
import json
from importlib.resources import files
from typing import Any

from .models import Run
from .optimize import Report
from .serde import canonical


def html_page(data: dict[str, Any]) -> str:
    assets = files("modellens").joinpath("assets")
    shell = assets.joinpath("index.html").read_text(encoding="utf-8")
    styles = assets.joinpath("app.css").read_text(encoding="utf-8")
    modules = ("core", "overview", "cases", "classes", "planning", "policy", "monitor", "app")
    script = "\n".join(
        assets.joinpath(name + ".js").read_text(encoding="utf-8") for name in modules
    )
    sha = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    # Never let a data string terminate the inert application/json element.
    payload = (
        canonical(data).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    )
    return (
        shell.replace("__CSP_HASH__", sha)
        .replace("/*__CSS__*/", styles)
        .replace("/*__SCRIPT__*/", script)
        .replace("__PAYLOAD__", payload)
    )


def render_html(run: Run, report: Report) -> str:
    return html_page(
        {
            "kind": "experiment",
            "run": run.model_dump(mode="json"),
            "report": report.model_dump(mode="json"),
        }
    )


def _num(n: float | None, precision: int = 3) -> str:
    if n is None:
        return "—"
    if 0 < abs(n) < 10**-precision:
        return f"{n:.3g}"
    return f"{n:.{precision}f}".rstrip("0").rstrip(".")


def _safe(s: str) -> str:
    return "".join(c if c.isalnum() or c in " ._/-" else f"&#{ord(c)};" for c in s)


def markdown(run: Run, report: Report, *, aggregate: bool = False) -> str:
    """The aggregate view deliberately excludes identifiers, inputs, group labels and free text."""
    headings = [
        "# Model Lens evaluation" if aggregate else f"# {_safe(run.suite.name)}",
        "",
        f"Evaluated with Model Lens {run.lens_version} on {report.assessments[run.suite.baseline].metrics.cases} test cases, with {run.suite.repeats} attempt(s) per case.",
        "",
    ]
    if not aggregate:
        headings.extend(
            [
                f"Run \x60{report.run_id}\x60  ",
                f"Contract \x60{report.contract_id}\x60  ",
                f"Test set \x60{report.test_id}\x60",
                "",
            ]
        )
    else:
        headings.extend(
            [
                "Aggregate view. System labels follow configuration order. Review small counts before sharing.",
                "",
            ]
        )
    if report.policy:
        p = report.policy
        rule = "" if aggregate else f"  \nRule — {_safe(p.rule.label)}"
        headings.extend([f"**Selection — {p.status}**  \nObjective — {p.objective}{rule}", ""])
    elif report.search:
        headings.extend(["**Blocked** — No policy qualified on tuning cases.", ""])
    headings.extend(
        [
            "## Held-out results",
            "",
            "| System | Pass | Δ pp | Wins | Regressions | Errors | Critical | p95 ms | Steps | Tokens | USD | Review | Gate |",
            "|:--|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|:--|",
        ]
    )
    details = []
    order = [s.name for s in run.systems] + (["selected"] if report.policy else [])
    for i, name in enumerate(order, 1):
        result = report.assessments[name]
        m, d = result.metrics, result.paired
        resources = m.resources
        label = name if not aggregate or name == "selected" else f"System {i}"
        if name == run.suite.baseline:
            label += " (baseline)"
        status = "Pass" if result.accepted else "Block"
        review = resources["review_rate"]
        fields = [
            label,
            f"{m.passed}/{m.cases}",
            f"{d.delta * 100:+.2f}",
            str(d.wins),
            str(d.regressions),
            str(m.errors),
            str(m.critical),
            _num(resources["p95_ms"]),
            _num(resources["steps"]),
            _num(resources["tokens"]),
            _num(resources["cost_usd"], 6),
            f"{review:.1%}" if review is not None else "—",
            status,
        ]
        headings.append("| " + " | ".join(fields) + " |")
        details.extend(
            [
                f"### {label}",
                "",
                f"- Pass rate {m.rate:.2%} (95% Wilson interval {m.interval[0]:.2%} to {m.interval[1]:.2%}).",
            ]
        )
        if name != run.suite.baseline:
            details.append(
                f"- Paired change {100 * d.delta:+.2f} pp (conservative 95% interval {100 * d.interval[0]:+.2f} to {100 * d.interval[1]:+.2f} pp). Exact McNemar p = {_num(d.p_value, 6)}."
            )
        for g in result.gates:
            if not g.passed:
                details.append(
                    f"- Blocked on {g.name} ({_num(g.actual, 6)} observed, required {g.op} {_num(g.threshold, 6)})."
                )
        details.extend(f"- {line}" for line in result.insights)
        details.append("")
    return "\n".join(
        [
            *headings,
            "",
            "A case passes only if all attempts pass all checks. Resource means and p95 use attempts. A dash marks incomplete measurements.",
            "",
            "## Interpretation",
            "",
            *details,
            "## Limits",
            "",
            "- These thresholds express the evaluation contract. A passing gate does not establish generalisation, safety or legal compliance.",
            "- Intervals assume independent cases. Related templates and repeated use of a holdout can overstate evidence. P-values are exploratory across multiple candidates.",
            *[f"- {warning}" for warning in report.warnings],
            "",
        ]
    )


def failures(run: Run, report: Report) -> str:
    """One test case per line, including every failed system, ready to curate for a rerun."""
    failed: dict[str, dict[str, list[int]]] = {}
    for name, trials in run.trials.items():
        for trial in trials:
            if not trial.passed:
                failed.setdefault(trial.case_id, {}).setdefault(name, []).append(trial.attempt)
    lines = []
    for case in run.cases:
        if case.split == "test" and case.id in failed:
            systems = failed[case.id]
            if report.policy is not None:
                component = report.policy.rule.choose(case.features)
                if component in systems:
                    systems["selected"] = systems[component]
            lines.append(
                json.dumps(
                    {"case": case.model_dump(), "failed_attempts": systems},
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
    return "".join(line + "\n" for line in lines)
