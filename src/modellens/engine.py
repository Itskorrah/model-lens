"""Execute complete, paired evaluation matrices and compare frozen runs."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime

from . import __version__
from .checks import Scorer, evaluate_check, validate_checks
from .models import Case, Origin, Prediction, Request, Run, Suite, SystemInfo, Trial
from .serde import digest


class PredictionError(Exception):
    """An expected failure with a safe code, suitable for display without response data."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class System:
    name: str
    predict: Callable[[Request], Prediction]
    revision: str
    origin: Origin = "python"
    notes: str = ""
    fingerprint: str | None = None

    def info(self) -> SystemInfo:
        return SystemInfo(
            name=self.name,
            revision=self.revision,
            origin=self.origin,
            notes=self.notes,
            fingerprint=self.fingerprint,
        )


def validate_design(
    suite: Suite,
    cases: Sequence[Case],
    systems: Sequence[SystemInfo],
    scorers: Mapping[str, Scorer] | None = None,
) -> None:
    names = [system.name for system in systems]
    if not names or suite.baseline not in names:
        raise ValueError("baseline must name a configured system")
    if len(names) != len(set(names)) or "selected" in names:
        raise ValueError("use unique system names, excluding the reserved name 'selected'")
    if any(s.origin == "policy" for s in systems):
        raise ValueError("policy is a reserved origin")
    if not cases or not any(c.split == "test" for c in cases):
        raise ValueError("include at least one test case")
    if len({c.id for c in cases}) != len(cases):
        raise ValueError("case IDs must be unique")
    seen: dict[str, str] = {}
    values: dict[str, Counter[str]] = {field: Counter() for field in suite.route_features}
    for case in cases:
        validate_checks(suite, case, scorers)
        if suite.classification is not None and suite.classification.index(case.expected) is None:
            raise ValueError(f"{case.id}: expected value is outside the declared class labels")
        key = digest(case.input)
        if seen.setdefault(key, case.split) != case.split:
            raise ValueError(f"{case.id}: identical inputs cross tune and test splits")
        for field, counts in values.items():
            if field not in case.features:
                raise ValueError(f"{case.id}: routing feature '{field}' missing")
            if case.split == "tune":
                counts[case.features[field]] += 1
    if suite.route_features and "tune" not in seen.values():
        raise ValueError("route_features need tuning cases")
    if (
        suite.limits.max_slice_drop is not None or suite.limits.max_group_gap is not None
    ) and not any(c.groups for c in cases):
        raise ValueError("group limits need groups on cases")
    total = sum(c.split == "tune" for c in cases)
    eligible = sum(
        1
        for counts in values.values()
        for n in counts.values()
        if min(n, total - n) >= suite.min_route_cases
    )
    if len(names) + eligible * len(names) * (len(names) - 1) > 10000:
        raise ValueError(
            "over 10,000 policies: narrow features, increase min_route_cases or use fewer systems"
        )


def validate_run(run: Run) -> None:
    validate_design(run.suite, run.cases, run.systems)
    if set(run.trials) != {s.name for s in run.systems}:
        raise ValueError("trial systems do not match manifest")
    expected = {
        (case.id, i): run.suite.checks + case.checks
        for case in run.cases
        for i in range(1, run.suite.repeats + 1)
    }
    for name, trials in run.trials.items():
        actual = {(t.case_id, t.attempt) for t in trials}
        if len(trials) != len(expected) or actual != expected.keys():
            raise ValueError(f"{name}: missing, duplicate or foreign trials")
        for t in trials:
            if t.error is not None:
                continue
            checks = expected[t.case_id, t.attempt]
            if len(checks) != len(t.findings) or any(
                check.kind != f.kind or check.critical != f.critical
                for check, f in zip(checks, t.findings, strict=True)
            ):
                raise ValueError(f"{name}: findings do not match the contract")


def _execute(
    suite: Suite, case: Case, attempt: int, system: System, scorers: Mapping[str, Scorer]
) -> Trial:
    req = Request(id=case.id, input=case.input, features=case.features, attempt=attempt).model_copy(
        deep=True
    )
    start = time.perf_counter_ns()
    try:
        prediction = system.predict(req)
        elapsed = (time.perf_counter_ns() - start) / 1_000_000
        if not isinstance(prediction, Prediction):
            raise TypeError("predict must return Prediction")
        prediction = Prediction.model_validate(prediction.model_dump())
    except PredictionError as exc:
        return Trial(case_id=case.id, attempt=attempt, error=exc.code)
    except Exception as exc:
        # Do not persist arbitrary error messages, which can contain secrets or payloads.
        return Trial(case_id=case.id, attempt=attempt, error=type(exc).__name__)
    measured = prediction.latency_ms is None and system.origin not in {"replay", "simulation"}
    if measured:
        prediction = prediction.model_copy(update={"latency_ms": elapsed})
    try:
        findings = [
            evaluate_check(check, case, prediction, scorers) for check in suite.checks + case.checks
        ]
    except Exception as exc:
        raise ValueError(f"{case.id}: evaluator failed ({type(exc).__name__})") from exc
    return Trial(
        case_id=case.id,
        attempt=attempt,
        prediction=prediction,
        findings=findings,
        timing="wall"
        if measured
        else ("reported" if prediction.latency_ms is not None else "unknown"),
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def evaluate(
    suite: Suite,
    cases: Sequence[Case],
    systems: Sequence[System],
    *,
    scorers: Mapping[str, Scorer] | None = None,
    jobs: int = 1,
) -> Run:
    """Execute all cases. Rotating system order reduces systematic warm-cache advantage."""
    scorers = dict(scorers or {})
    infos = [s.info() for s in systems]
    validate_design(suite, cases, infos, scorers)
    if type(jobs) is not int or not 1 <= jobs <= 64:
        raise ValueError("jobs must be between 1 and 64")
    tasks = [
        (case, attempt + 1, systems[(ci + attempt + si) % len(systems)])
        for attempt in range(suite.repeats)
        for ci, case in enumerate(cases)
        for si in range(len(systems))
    ]
    trials: dict[str, list[Trial]] = {s.name: [] for s in systems}

    def execute(task: tuple[Case, int, System]) -> tuple[str, Trial]:
        case, attempt, system = task
        return system.name, _execute(suite, case, attempt, system, scorers)

    if jobs == 1:
        for task in tasks:
            name, trial = execute(task)
            trials[name].append(trial)
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for name, trial in pool.map(execute, tasks):
                trials[name].append(trial)
    run = Run(
        lens_version=__version__,
        created_at=_now(),
        suite=suite,
        cases=list(cases),
        systems=infos,
        trials=trials,
    )
    validate_run(run)
    return run


def test_digest(run: Run) -> str:
    """Order-independent identity for pairing historical observations."""
    return digest(
        {
            "cases": [
                c.model_dump() for c in sorted(run.cases, key=lambda c: c.id) if c.split == "test"
            ],
            "checks": [check.model_dump() for check in run.suite.checks],
            "repeats": run.suite.repeats,
            "classification": run.suite.classification.model_dump()
            if run.suite.classification
            else None,
        }
    )


def compare(before: Run, after: Run, system: str, candidate: str | None = None) -> Run:
    """Pair test observations under the original release limits without rerunning a provider."""
    validate_run(before)
    validate_run(after)
    candidate = candidate or system
    if test_digest(before) != test_digest(after):
        raise ValueError(
            "test cases, checks or repeat count changed; use monitor for unpaired windows"
        )
    cases = [case for case in before.cases if case.split == "test"]
    ids = {case.id for case in cases}
    infos: list[SystemInfo] = []
    trials = {}
    for alias, experiment, name in [("before", before, system), ("after", after, candidate)]:
        if name not in experiment.trials:
            raise ValueError(f"unknown system '{name}'")
        info = next(s for s in experiment.systems if s.name == name)
        infos.append(info.model_copy(update={"name": alias, "notes": f"{name} · {info.notes}"}))
        trials[alias] = [t for t in experiment.trials[name] if t.case_id in ids]
    suite = before.suite.model_copy(update={"baseline": "before", "route_features": []})
    result = Run(
        lens_version=__version__,
        created_at=_now(),
        suite=suite,
        cases=cases,
        systems=infos,
        trials=trials,
        parent_ids=[digest(before), digest(after)],
    )
    validate_run(result)
    return result
