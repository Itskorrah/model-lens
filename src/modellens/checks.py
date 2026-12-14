"""Deterministic checks with structured, non-content-bearing failure explanations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import lru_cache

from jsonschema import Draft202012Validator
from pydantic import JsonValue

from .models import Case, Check, Finding, Prediction, Suite

Scorer = Callable[[Case, Prediction], bool]
_MISSING = object()


def _pointer(value: JsonValue, path: str) -> object:
    for token in path.split("/")[1:]:
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif (
            isinstance(value, list)
            and key.isascii()
            and key.isdecimal()
            and len(key) < 20
            and (key == "0" or not key.startswith("0"))
            and int(key) < len(value)
        ):
            value = value[int(key)]
        else:
            return _MISSING
    return value


def _equal(a: object, b: object) -> bool:
    """JSON equality, including the distinction between booleans and numbers."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return bool(a == b)


def validate_checks(suite: Suite, case: Case, scorers: Mapping[str, Scorer] | None) -> None:
    checks = suite.checks + case.checks
    if not checks:
        raise ValueError(f"{case.id}: supply at least one check")
    for check in checks:
        if (
            check.kind == "exact"
            and check.value is None
            and "expected" not in case.model_fields_set
        ):
            raise ValueError(f"{case.id}: exact needs expected or a non-null check value")
        if check.kind in {"retrieval", "citations"} and not case.sources:
            raise ValueError(f"{case.id}: {check.kind} needs relevant sources")
        if check.kind == "custom" and scorers is not None and str(check.value) not in scorers:
            raise ValueError(f"{case.id}: register the custom scorer in the Python SDK")


def _retrieval(c: Case, p: Prediction, check: Check) -> tuple[bool, str, dict[str, float]]:
    if p.retrieved is None:
        return False, "Missing retrieval trace", {}
    relevant = set(c.sources)
    hits = [i for i, d in enumerate(p.retrieved[: check.k], 1) if d.id in relevant]
    recall = len(hits) / len(relevant)
    metrics = {
        f"recall_at_{check.k}": recall,
        f"precision_at_{check.k}": len(hits) / check.k,
        f"rr_at_{check.k}": 1 / hits[0] if hits else 0.0,
    }
    return (
        recall >= check.min_recall,
        f"Found {len(hits)} of {len(relevant)} relevant sources in top {check.k}",
        metrics,
    )


def _citations(c: Case, p: Prediction) -> tuple[bool, str, dict[str, float]]:
    if p.retrieved is None or p.citations is None:
        return False, "Missing retrieval or citation trace", {}
    docs = {d.id: d.text for d in p.retrieved}
    relevant = set(c.sources)
    valid = [
        cit.source
        for cit in p.citations
        if cit.source in relevant
        and cit.source in docs
        and cit.quote.strip()
        and cit.quote in docs[cit.source]
    ]
    total = len(p.citations)
    metrics = {
        "citation_precision": len(valid) / total if total else 0.0,
        "source_coverage": len(set(valid)) / len(relevant),
    }
    return (
        bool(total and len(valid) == total),
        f"{len(valid)} of {total} citations have a relevant verbatim source",
        metrics,
    )


def _tools(check: Check, p: Prediction) -> tuple[bool, str]:
    if p.steps is None:
        return False, "Missing action trace"
    if check.kind == "max_steps":
        assert isinstance(check.value, int)
        return len(p.steps) <= check.value, f"Observed {len(p.steps)} steps (limit {check.value})"
    assert isinstance(check.value, list)
    names = [str(n) for n in check.value]
    if check.kind == "tools_allowed":
        outside = sum(step.name not in names for step in p.steps)
        return not outside, f"{outside} attempts outside allowlist"
    successful = [step.name for step in p.steps if step.status == "ok"]
    if check.kind == "sequence":
        actions = iter(successful)
        ordered = all(name in actions for name in names)
        return (
            ordered,
            "Required actions in order" if ordered else "Missing or out-of-order actions",
        )
    missing = len(set(names) - set(successful))
    return not missing, f"{missing} required actions missing"


@lru_cache(maxsize=128)
def _validator(schema_json: str) -> Draft202012Validator:
    import json

    return Draft202012Validator(json.loads(schema_json))


def evaluate_check(check: Check, c: Case, p: Prediction, scorers: Mapping[str, Scorer]) -> Finding:
    """Score one condition, without trusting the prediction to grade its own output."""
    kind, arg = check.kind, check.value
    title = check.title or kind.replace("_", " ").capitalize()
    value = _pointer(p.output, check.path)
    metrics: dict[str, float] = {}
    if value is _MISSING:
        ok, reason = False, "Output path missing"
    elif kind == "exact":
        ok = _equal(value, arg if arg is not None else c.expected)
        reason = "Matches expected value" if ok else "Unexpected value"
    elif kind == "one_of":
        assert isinstance(arg, list)
        ok = any(_equal(value, item) for item in arg)
        reason = "Allowed value" if ok else "Value outside allowed set"
    elif kind in {"contains", "absent"}:
        assert isinstance(arg, str)
        if isinstance(value, str):
            ok = (arg.casefold() in value.casefold()) == (kind == "contains")
            reason = (
                "Text condition met"
                if ok
                else ("Required text missing" if kind == "contains" else "Forbidden text found")
            )
        else:
            ok, reason = False, "Expected text at output path"
    elif kind == "schema":
        import json

        validator = _validator(json.dumps(arg, sort_keys=True))
        error = next(validator.iter_errors(value), None)
        ok = error is None
        reason = "Conforms to schema" if ok else f"Schema violation ({error.validator})"  # type: ignore[union-attr]
    elif kind == "retrieval":
        ok, reason, metrics = _retrieval(c, p, check)
    elif kind == "citations":
        ok, reason, metrics = _citations(c, p)
    elif kind in {"tools_allowed", "tools_required", "sequence", "max_steps"}:
        ok, reason = _tools(check, p)
    elif kind == "review":
        ok = p.review is arg
        reason = "Review decision matches" if ok else "Incorrect or missing review decision"
    else:
        assert kind == "custom" and isinstance(arg, str)
        ok = scorers[arg](c.model_copy(deep=True), p.model_copy(deep=True))
        if type(ok) is not bool:
            raise TypeError("custom scorers must return a bool")
        reason = "Custom check passed" if ok else "Custom check failed"
    return Finding(
        kind=kind, passed=ok, title=title, critical=check.critical, reason=reason, metrics=metrics
    )
