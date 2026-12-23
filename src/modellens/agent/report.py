"""Static aggregate export and local, dependency-free evidence browser."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from ..serde import canonical
from .contract import Evidence
from .decision import Decision


def summary(d: Decision) -> str:
    text = f"## Agent experiments — {d.verdict}\n\n{d.reason}\n"
    if d.test:
        baseline = d.test["current"]
        challenger = next(v for k, v in d.test.items() if k != "current")
        m = challenger.metrics
        p = challenger.paired
        text += f"\nHeld out · {m.cases} tasks · {baseline.metrics.passed} → {m.passed} passed · {p.wins} wins · {p.regressions} regressions · {p.delta:+.1%} change in pass rate\n"
    return text


def render(e: Evidence, d: Decision) -> str:
    view = Path(__file__).with_name("view.html").read_text(encoding="utf-8")
    script = view.split("<script>")[1].split("</script>")[0]
    token = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    payload = (
        canonical([e.model_dump(), d.model_dump()])
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return view.replace("HASH", token).replace("PAYLOAD", payload)
