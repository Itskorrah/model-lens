"""Descriptive comparison against every baseline, never an adoption rule."""

from __future__ import annotations

from typing import Any

from ..stats import paired_interval
from .contract import Evidence
from .decision import Decision


def comparison(e: Evidence, d: Decision) -> dict[str, Any]:
    if d.verdict == "Invalid":
        return {}
    return _matrix(e, d)


def _matrix(e: Evidence, d: Decision) -> dict[str, Any]:
    """Also used to reproduce the exact bytes of older, invalid v2 reports."""
    if not d.test:
        return {}
    results: dict[str, dict[str, Any]] = {}
    outcomes = {}
    task_ids = {
        t.id for t in e.design.tasks if e.design.config.experiment == "explore" or t.split == "test"
    }
    for name, s in d.test.items():
        m = s.metrics
        r = m.resources
        rows = [a for a in e.attempts if a.profile == name and a.task in task_ids]
        outcomes[name] = {
            task: all(a.passed for a in rows if a.task == task) for task in sorted(task_ids)
        }
        results[name] = {
            "passed": m.passed,
            "cases": m.cases,
            "rate": m.rate,
            "inconsistent": m.unstable,
            "critical": m.critical,
            "grading": sum(c.ms for a in rows for c in a.checks) / len(rows),
            "retries": sum(len(a.calls) - 1 for a in rows),
            "per_success": {
                key: None
                if r.get(key) is None or not m.passed
                else float(r[key] or 0) * m.attempts / m.passed
                for key in ("tokens", "latency_ms", "cost_usd", "estimated_usd")
            },
            **r,
        }
    paired: dict[str, dict[str, Any]] = {}
    for base, ref in outcomes.items():
        paired[base] = {}
        for name, cases in outcomes.items():
            wins = sum(win and not ref[k] for k, win in cases.items())
            losses = sum(not win and ref[k] for k, win in cases.items())
            n = len(cases)
            paired[base][name] = {
                "wins": wins,
                "losses": losses,
                "delta": (wins - losses) / n,
                "interval": list(paired_interval(wins, losses, n)),
            }
    points = {
        n: (-m["rate"], m["tokens"], m["latency_ms"])
        for n, m in results.items()
        if m["tokens"] is not None and m["latency_ms"] is not None
    }
    frontier = [
        n
        for n, x in points.items()
        if not any(
            y != x and all(a <= b for a, b in zip(y, x, strict=True)) for y in points.values()
        )
    ]
    order = sorted(
        results,
        key=lambda n: (
            -results[n]["passed"],
            results[n]["critical"],
            *(
                float("inf") if results[n][k] is None else results[n][k]
                for k in ("tokens", "latency_ms")
            ),
            n != "current",
            n,
        ),
    )
    return {
        "results": results,
        "order": order,
        "paired": paired,
        "frontier": frontier,
        "outcomes": outcomes,
    }
