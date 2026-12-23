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
    verdict: Literal["Exploratory", "Recommend", "Keep current", "Insufficient evidence", "Invalid"]
    reason: str
    tune: Scores
    test: Scores

    @property
    def code(self) -> int:
        return 2 if self.verdict == "Invalid" else int(self.verdict != "Recommend")


def schedule(
    design: Design, phase: Phase | Literal["all"], names: list[str]
) -> Iterator[tuple[Task, str, int]]:
    for i, t in enumerate(t for t in design.tasks if phase == "all" or t.split == phase):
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
    if d.config.provider == "codex" and a.status == "graded":
        variant = d.variant(name)
        usage = a.calls[-1]
        if (usage.model and variant.model and usage.model != variant.model) or (
            usage.effort and variant.effort and usage.effort != variant.effort
        ):
            raise ValueError("reported Codex settings conflict with requested variant")
        if d.config.mode == "native" and not any(
            event.kind != "compact" for event in usage.events or []
        ):
            raise ValueError("missing native terminal activity")
    if a.diff and not d.private:
        raise ValueError("unexpected private diff")
    for result, check in zip(a.checks, [t.target, t.regression], strict=False):
        if result.status in ("assertion", "passed") and result.count != check.count:
            raise ValueError("changed discovery count")


def phase_scores(
    d: Design, phase: Phase | Literal["all"], names: list[str], rows: list[Attempt]
) -> Scores:
    for (task, name, r), a in zip(schedule(d, phase, names), rows, strict=True):
        validate_attempt(d, task, name, r, a)
    suite = Suite(
        name="Agent experiments",
        baseline=names[0],
        limits=d.config.limits,
        repeats=d.config.repeats,
        checks=[],
        objective="quality",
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
        if phase == "all" or t.split == phase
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
    scores = {n: assess(suite, outcomes, data[names[0]]) for n, outcomes in data.items()}
    if d.config.objective == "estimated_usd" or d.config.experiment == "explore":
        for n, score in scores.items():
            estimates = [estimate(d, a) for a in rows if a.profile == n]
            score.metrics.resources["estimated_usd"] = (
                None
                if None in estimates
                else sum(v for v in estimates if v is not None) / len(estimates)
            )
    return scores


def estimate(d: Design, a: Attempt) -> float | None:
    model = d.variant(a.profile).model
    price = next((p for p in d.config.prices if p.model == model), None)
    if not price:
        return a.total("estimate")
    cost = 0.0
    for c in a.calls:
        if (
            c.input is None
            or c.output is None
            or c.cached is None
            or c.cached > c.input
            or d.config.provider == "claude"
            or (c.model and c.model != model)
        ):
            return None
        cost += (
            (c.input - c.cached) * price.input + c.cached * price.cached + c.output * price.output
        ) / 1e6
    return cost


def gain(d: Design, scores: Scores, name: str) -> float | None:
    if d.config.objective == "quality":
        return scores[name].paired.delta
    obj = d.config.objective
    if obj == "balanced":
        changes = []
        for k in ("tokens", "latency_ms"):
            x = scores["current"].metrics.resources[k]
            y = scores[name].metrics.resources[k]
            if not x or y is None:
                return None
            changes.append((x - y) / x)
        return scores[name].paired.delta + sum(changes) * 0.05
    before = scores["current"].metrics.resources[obj]
    after = scores[name].metrics.resources[obj]
    return None if before is None or after is None else before - after


def rejection(d: Design, scores: Scores, name: str) -> str:
    failed = [g.name for g in scores[name].gates if not g.passed]
    if failed:
        return "Failed limits — " + ", ".join(failed)
    delta = gain(d, scores, name)
    if delta is None:
        return (
            "Missing measured cost"
            if d.config.objective == "cost_usd"
            else f"Missing {d.config.objective} observations"
        )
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
        verdict: Literal[
            "Exploratory", "Recommend", "Keep current", "Insufficient evidence", "Invalid"
        ],
        reason: str,
    ) -> Decision:
        return Decision(verdict=verdict, reason=reason, tune=tune, test=test)

    if e.version == 1 and (
        d.config.mode != "structured"
        or d.config.auth != "api"
        or d.config.experiment != "confirm"
        or d.config.objective not in ("quality", "cost_usd")
        or d.config.prices
        or any(v.effort in ("xhigh", "max") for v in d.variants)
    ):
        raise ValueError("new experiments require v2 evidence")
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
    if d.config.experiment == "explore":
        if e.lock:
            raise ValueError("exploration cannot have a selection lock")
        if e.stopped:
            order = list(schedule(d, "all", names))
            for i, row in enumerate(e.attempts):
                if i >= len(order):
                    raise ValueError("foreign attempts")
                validate_attempt(d, *order[i], row)
            return decision("Invalid", "Incomplete exploratory benchmark.")
        test = phase_scores(d, "all", names, e.attempts)
        if any(a.invalid for a in e.attempts):
            return decision(
                "Invalid", "Resolve provider, edit or grading failures before comparing."
            )
        return decision(
            "Exploratory",
            "Confirm one change on fresh families before adoption.",
        )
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
    if (
        e.version >= 2
        and d.config.provider in ("codex", "claude")
        and len({t.family.casefold() for t in d.tasks if t.split == "test"}) < score.metrics.cases
    ):
        return decision(
            "Insufficient evidence",
            "Use one independent held-out task per family to avoid overstating precision.",
        )
    if gain(d, test, name) is None or any(
        g.actual is None or (not g.passed and g.name in ("cases", "delta_lower"))
        for g in score.gates
    ):
        return decision(
            "Insufficient evidence",
            "More independent cases, precision or complete measurements needed.",
        )
    if (
        e.version >= 2
        and d.config.provider not in ("fixture", "replay")
        and d.config.objective != "quality"
        and score.paired.interval[0] < -d.config.limits.max_drop
    ):
        return decision(
            "Insufficient evidence",
            "Collect more independent families until the paired lower bound rules out the declared quality loss.",
        )
    why = rejection(d, test, name)
    if why:
        return decision("Keep current", why + ". The tuning benefit did not clear confirmation.")
    return decision(
        "Recommend", "The locked change improved the objective and passed every held-out limit."
    )
