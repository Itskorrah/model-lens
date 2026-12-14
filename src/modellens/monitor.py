"""Descriptive drift between labelled windows, with the first window held fixed."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from .analysis import Measurements, matrix, summarize
from .bundle import fresh_directory, seal
from .engine import validate_run
from .models import Record, Run
from .render import html_page
from .serde import canonical, digest, write_json


class Shift(Record):
    dimension: str
    distance: float
    bin: str | None
    reference: float
    current: float


class Window(Record):
    run_id: str
    timestamp: str
    version: str
    revision: str
    metrics: Measurements
    pass_delta: float
    shifts: list[Shift]
    alerts: list[str]


class History(Record):
    system: str
    max_drop: float
    max_shift: float
    windows: list[Window]
    warnings: list[str]


def _length(input_value: object) -> str:
    text = input_value if isinstance(input_value, str) else canonical(input_value)
    size = len(text.encode())
    for threshold in (32, 64, 128, 256, 512, 1024, 2048, 4096, 8192):
        if size <= threshold:
            return f"≤{threshold} B"
    return ">8192 B"


def _bins(run: Run, features: list[str], groups: list[str]) -> dict[str, Counter[str | None]]:
    cases = [c for c in run.cases if c.split == "test"]
    counts: dict[str, Counter[str | None]] = {
        "input_bytes": Counter(_length(c.input) for c in cases)
    }
    for key in features:
        counts["feature." + key] = Counter(c.features.get(key) for c in cases)
    for key in groups:
        counts["group." + key] = Counter(c.groups.get(key) for c in cases)
    return counts


def shift(dimension: str, ref: Counter[str | None], current: Counter[str | None]) -> Shift:
    keys = sorted(ref.keys() | current.keys(), key=lambda k: (k is None, k or ""))
    n, m = ref.total(), current.total()
    changes = {k: abs(ref[k] / n - current[k] / m) for k in keys}
    peak = max(keys, key=changes.__getitem__)
    return Shift(
        dimension=dimension,
        distance=min(1.0, math.fsum(changes.values()) / 2),
        bin=peak,
        reference=ref[peak] / n,
        current=current[peak] / m,
    )


def monitor(
    runs: Sequence[Run], system: str, *, max_drop: float = 0.05, max_shift: float = 0.20
) -> History:
    """Compare each subsequent window with the reference. Supplied order is intentional."""
    if len(runs) < 2:
        raise ValueError("provide a reference and at least one later window")
    if not (0 <= max_drop <= 1 and 0 <= max_shift <= 1):
        raise ValueError("monitor thresholds must be fractions from 0 to 1")
    for run in runs:
        validate_run(run)
        if system not in run.trials:
            raise ValueError(f"missing system '{system}' in a monitoring window")
        if run.suite.checks != runs[0].suite.checks or run.suite.repeats != runs[0].suite.repeats:
            raise ValueError("monitor requires unchanged global checks and repeat count")
    features = sorted(
        {key for run in runs for c in run.cases if c.split == "test" for key in c.features}
    )
    groups = sorted(
        {key for run in runs for c in run.cases if c.split == "test" for key in c.groups}
    )
    reference = _bins(runs[0], features, groups)
    baseline = summarize(matrix(runs[0], "test")[system])
    windows = []
    warnings = [
        "Windows follow the supplied order. Different case mixes can change pass rates without a model change.",
        "Distances describe observed distributions. Investigate label changes, unit definitions and small samples before acting.",
    ]
    if any(c.checks for run in runs for c in run.cases if c.split == "test"):
        warnings.append(
            "Case-specific checks are present. Confirm comparable scoring coverage across windows."
        )
    revisions = set()
    for run in runs:
        info = next(s for s in run.systems if s.name == system)
        revisions.add(info.revision)
        m = summarize(matrix(run, "test")[system])
        latest = _bins(run, features, groups)
        shifts = sorted(
            [shift(key, ref, latest[key]) for key, ref in reference.items()],
            key=lambda item: (-item.distance, item.dimension),
        )
        alerts = []
        change = m.rate - baseline.rate
        if change < -max_drop - 1e-12:
            alerts.append("Pass rate declined beyond the allowed drop.")
        if m.critical or m.errors:
            alerts.append("Critical failures or execution errors observed.")
        alerts.extend(
            f"Distribution shifted for {s.dimension}."
            for s in shifts
            if s.distance > max_shift + 1e-12
        )
        windows.append(
            Window(
                run_id=digest(run),
                timestamp=run.created_at,
                version=run.suite.version,
                revision=info.revision,
                metrics=m,
                pass_delta=change,
                shifts=shifts,
                alerts=alerts,
            )
        )
    if len(revisions) > 1:
        warnings.append(
            "System revisions changed. Use a paired comparison on a fixed test set to isolate a release effect."
        )
    return History(
        system=system, max_drop=max_drop, max_shift=max_shift, windows=windows, warnings=warnings
    )


def write_history(history: History, destination: str | Path) -> None:
    with fresh_directory(Path(destination)) as folder:
        write_json(folder / "history.json", history)
        (folder / "report.html").write_text(
            html_page({"kind": "monitor", "history": history.model_dump()}),
            encoding="utf-8",
            newline="\n",
        )
        seal(folder)
