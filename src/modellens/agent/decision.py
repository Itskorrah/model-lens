"""Two complete v1 matrices, joined only by a selection lock."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

from .. import __version__
from ..analysis import Assessment, assess, matrix
from ..checks import evaluate_check
from ..engine import validate_run
from ..models import Case, Check, Prediction, Record, Run, Step, Suite, SystemInfo, Trial
from ..serde import digest
from .contract import Attempt, Design, Evidence, Lock, Phase, Task

Scores = dict[str, Assessment]


class Decision(Record):
    verdict: Literal["Recommend", "Keep current", "Insufficient evidence", "Invalid"]
    reason: str
    tune: Scores
    test: Scores

    @property
    def code(self) -> int:
        return 2 if self.verdict == "Invalid" else int(self.verdict != "Recommend")


def schedule(design: Design, phase: Phase, names: list[str]) -> Iterator[tuple[Task, str, int]]:
    for i, t in enumerate(t for t in design.tasks if t.split == phase):
        for r in range(1, design.config.repeats + 1):
            offset = (design.config.seed + i + r) % len(names)
            for name in names[offset:] + names[:offset]:
                yield t, name, r


def validate_attempt(d: Design, t: Task, name: str, r: int, a: Attempt) -> None:
    if (a.task, a.profile, a.repeat, a.variant) != (t.id, name, r, d.variant(name).identity):
        raise ValueError("attempt order, membership or overlay mismatch")
    if len(a.calls) > d.config.retries + 1 or len(a.checks) != (2 if a.status == "graded" else 0):
        raise ValueError("invalid call or grading coverage")
    if a.status == "graded" and (not a.changes or not a.changes.keys() <= set(t.edit)):
        raise ValueError("missing or forbidden edits in graded attempt")
    if a.diff and not d.private:
        raise ValueError("unexpected private diff")
    for result, check in zip(a.checks, [t.target, t.regression], strict=False):
        if result.status in ("assertion", "passed") and result.count != check.count:
            raise ValueError("changed discovery count")


def phase_scores(d: Design, phase: Phase, names: list[str], rows: list[Attempt]) -> Scores:
    for (task, name, r), a in zip(schedule(d, phase, names), rows, strict=True):
        validate_attempt(d, task, name, r, a)
    suite = Suite(
        name="Agent experiments",
        baseline=names[0],
        limits=d.config.limits,
        repeats=d.config.repeats,
        checks=[],
        objective=d.config.objective,
    )
    cases = {
        t.id: Case(
            id=t.id,
            input=t.description,
            expected=True,
            groups={"group": t.group},
            checks=[Check(kind="exact", title="Independent grading", critical=t.critical)],
        )
        for t in d.tasks
        if t.split == phase
    }
    trials: dict[str, list[Trial]] = {n: [] for n in names}
    for a in rows:
        c = cases[a.task]
        steps = None
        if all(call.actions is not None for call in a.calls):
            steps = [Step(name=action) for call in a.calls for action in (call.actions or [])]
            steps.extend(Step(name="Retry", kind="retry") for _ in a.calls[1:])
        inputs, outputs = a.tokens_in(d.config.provider), a.total("output")
        p = Prediction(
            output=a.passed,
            latency_ms=a.ms,
            input_tokens=None if inputs is None else int(inputs),
            output_tokens=None if outputs is None else int(outputs),
            cost_usd=a.total("usd"),
            steps=steps,
        )
        trials[a.profile].append(
            Trial(
                case_id=c.id,
                attempt=a.repeat,
                prediction=p,
                findings=[evaluate_check(c.checks[0], c, p, {})],
            )
        )
    run = Run(
        lens_version=__version__,
        created_at="phase",
        suite=suite,
        cases=list(cases.values()),
        systems=[SystemInfo(name=n, revision=d.variant(n).identity, origin="agent") for n in names],
        trials=trials,
    )
    validate_run(run)
    data = matrix(run, "test")
    return {n: assess(suite, outcomes, data[names[0]]) for n, outcomes in data.items()}


def gain(d: Design, scores: Scores, name: str) -> float | None:
    if d.config.objective == "quality":
        return scores[name].paired.delta
    before = scores["current"].metrics.resources["cost_usd"]
    after = scores[name].metrics.resources["cost_usd"]
    return None if before is None or after is None else before - after


def rejection(d: Design, scores: Scores, name: str) -> str:
    failed = [g.name for g in scores[name].gates if not g.passed]
    if failed:
        return "Failed limits — " + ", ".join(failed)
    delta = gain(d, scores, name)
    if delta is None:
        return "Missing measured cost"
    if delta <= 0 or delta < d.config.min_gain:
        return "No meaningful improvement"
    return ""


def select(d: Design, rows: list[Attempt]) -> tuple[Lock, Scores]:
    names = [v.name for v in d.variants]
    scores = phase_scores(d, "tune", names, rows)
    reasons = {n: rejection(d, scores, n) for n in names[1:]}
    if any(a.invalid for a in rows):
        reasons = dict.fromkeys(reasons, "Invalid tuning observations")
    eligible = [n for n in reasons if not reasons[n]]
    winner = min(
        eligible,
        key=lambda n: (
            -(gain(d, scores, n) or 0),
            -scores[n].metrics.rate,
            scores[n].paired.regressions,
            n,
        ),
        default=None,
    )
    for n in eligible:
        reasons[n] = (
            "Best eligible gain on tuning tasks"
            if n == winner
            else "Ranked behind the locked profile"
        )
    return Lock(
        name=winner,
        identity=d.variant(winner).identity if winner else None,
        reasons=reasons,
        tuning=digest([a.model_dump() for a in rows]),
    ), scores


def analyse(e: Evidence) -> Decision:
    d = e.design
    tune: Scores = {}
    test: Scores = {}

    def decision(
        verdict: Literal["Recommend", "Keep current", "Insufficient evidence", "Invalid"],
        reason: str,
    ) -> Decision:
        return Decision(verdict=verdict, reason=reason, tune=tune, test=test)

    if sum(len(a.calls) for a in e.attempts) > e.cap:
        raise ValueError("attempt budget exceeded")
    if d.config.max_tokens is not None and not e.stopped:
        totals = [
            x for a in e.attempts for x in (a.tokens_in(d.config.provider), a.total("output"))
        ]
        if None in totals or sum(x for x in totals if x is not None) > d.config.max_tokens:
            raise ValueError("token budget exceeded or unknown")
    if d.diagnostic:
        if len(e.attempts) != 1 or e.lock is not None:
            raise ValueError("invalid diagnostic")
        a = e.attempts[0]
        task = next((t for t in d.tasks if t.id == a.task), None)
        if not task:
            raise ValueError("unknown diagnostic task")
        validate_attempt(d, task, a.profile, 1, a)
        return decision(
            "Invalid" if a.invalid or e.stopped else "Insufficient evidence",
            "Single diagnostic rerun. This cannot confirm a change.",
        )
    names = [v.name for v in d.variants]
    order = list(schedule(d, "tune", names))
    if not order:
        raise ValueError("include tuning tasks")
    if len(e.attempts) >= len(order):
        lock, tune = select(d, e.attempts[: len(order)])
        if e.lock != lock:
            raise ValueError("selection lock mismatch")
        if lock.name:
            order.extend(schedule(d, "test", ["current", lock.name]))
    elif e.lock:
        raise ValueError("premature selection lock")
    for (t, n, r), a in zip(order, e.attempts, strict=False):
        validate_attempt(d, t, n, r, a)
    if len(e.attempts) > len(order):
        raise ValueError("foreign attempts")
    if e.stopped:
        return decision("Invalid", f"Run stopped — {e.stopped}. No release decision.")
    if len(e.attempts) != len(order) or not e.lock:
        raise ValueError("incomplete phase")
    name = e.lock.name
    if name:
        rows = e.attempts[sum(v.metrics.attempts for v in tune.values()) :]
        if rows:
            test = phase_scores(d, "test", ["current", name], rows)
    if any(a.invalid for a in e.attempts):
        return decision(
            "Invalid", "Resolve invalid edits, policy violations, provider or grading failures."
        )
    if not name:
        if any(
            "cases" in msg or "Missing" in msg or "delta_lower" in msg
            for msg in e.lock.reasons.values()
        ) or any(g.actual is None for score in tune.values() for g in score.gates):
            return decision(
                "Insufficient evidence", "Tuning lacks cases, measurements or precision."
            )
        return decision(
            "Keep current", "No eligible tuning improvement. Confirmation was not opened."
        )
    if not test or d.reused:
        return decision(
            "Insufficient evidence",
            "Collect fresh held-out families. Reused evidence is exploratory.",
        )
    score = test[name]
    if score.metrics.critical or (score.paired.regressions and not score.accepted):
        return decision(
            "Keep current",
            "A previously passing task regressed."
            if score.paired.regressions
            else "Critical task failed.",
        )
    if gain(d, test, name) is None or any(
        g.actual is None or (not g.passed and g.name in ("cases", "delta_lower"))
        for g in score.gates
    ):
        return decision(
            "Insufficient evidence",
            "More independent cases, precision or complete measurements needed.",
        )
    why = rejection(d, test, name)
    if why:
        return decision("Keep current", why + ". The tuning benefit did not clear confirmation.")
    return decision(
        "Recommend", "The locked change improved the objective and passed every held-out limit."
    )
