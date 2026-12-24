"""Static aggregate export and local, dependency-free evidence browser."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from ..serde import canonical
from .comparison import _matrix, comparison
from .contract import Evidence
from .decision import Decision


def summary(e: Evidence, d: Decision) -> str:
    text = f"## Agent experiments — {d.verdict}\n\n{d.reason}\n"
    if e.design.config.provider in ("fixture", "replay"):
        text += "\nSynthetic agent observations and simulated spend.\n"
    if e.design.config.experiment == "explore":
        return (
            text
            + f"\n{len(d.test)} profiles · {len(e.design.tasks)} tasks · {len(e.attempts)} attempts. No promotion.\n"
        )
    if d.test:
        baseline = d.test["current"]
        challenger = next(v for k, v in d.test.items() if k != "current")
        m = challenger.metrics
        p = challenger.paired
        text += f"\nHeld out · {m.cases} tasks · {baseline.metrics.passed} → {m.passed} passed · {p.wins} wins · {p.regressions} regressions · {100 * p.delta:+.1f} pp (95% interval {100 * p.interval[0]:+.1f} to {100 * p.interval[1]:+.1f} pp)\n"
        old = baseline.metrics.resources["cost_usd"]
        new = m.resources["cost_usd"]
        text += (
            f"\nMean USD per attempt {old:.5f} → {new:.5f}.\n"
            if old is not None and new is not None
            else "\nMean cost unavailable.\n"
        )
        if e.version == 2 and e.design.config.objective not in ("quality", "cost_usd"):
            for key in ("tokens", "latency_ms", "estimated_usd"):
                x, y = baseline.metrics.resources.get(key), m.resources.get(key)
                if x is not None and y is not None:
                    text += f"\nMean {key} per attempt {x:.6g} → {y:.6g}.\n"
    return text


def render(e: Evidence, d: Decision, *, legacy_invalid: bool = False) -> str:
    view = Path(__file__).with_name("view.html").read_text(encoding="utf-8")
    data = e.model_dump()
    if e.design.config.experiment == "explore":
        data["comparison"] = _matrix(e, d) if legacy_invalid else comparison(e, d)
    if e.version == 1:
        for field in ("auth", "mode", "experiment", "strategy", "prices"):
            data["design"]["config"].pop(field)
    if e.version == 2 and e.design.config.experiment == "explore" and not e.design.diagnostic:
        view = Path(__file__).with_name("benchmark.html").read_text(encoding="utf-8")
        if d.verdict == "Invalid" and not legacy_invalid:
            # Keep the original template reproducible for already sealed runs.
            diagnostics = Path(__file__).with_name("invalid.js").read_text(encoding="utf-8")
            view = view.replace("/*DIAGNOSTICS*/", diagnostics + "else ")
        else:
            view = view.replace("/*DIAGNOSTICS*/", "")
        inspector = Path(__file__).with_name("inspect.js").read_text(encoding="utf-8")
        view = view.replace("/*INSPECT*/", inspector.rstrip())
    elif e.version == 2:
        enhancement = Path(__file__).with_name("confirm.js").read_text(encoding="utf-8")
        view = view.replace("toggle(phase);", enhancement + "\ntoggle(phase);")
    script = view.split("<script>")[1].split("</script>")[0]
    token = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    payload = (
        canonical([data, d.model_dump()])
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return view.replace("HASH", token).replace("PAYLOAD", payload)
