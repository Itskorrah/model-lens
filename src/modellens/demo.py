"""Offline coding-workflow experiment. No generated Python is executed."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from time import perf_counter_ns
from typing import Literal, TypeVar

from .engine import System, evaluate
from .models import Case, Check, Limits, Prediction, Request, Run, Step, Suite

_T = TypeVar("_T")


def _examples(n: int) -> list[tuple[str, str]]:
    """@ marks only the intended edit sites in independently authored gold templates."""
    return [
        ("positional", f'client.fetch("/jobs/{n}", @={n})'),
        ("spaced", f'client.fetch("/runs/{n}", @ = {n + 2})'),
        ("variable", f"client.fetch(path_{n}, @=delay_{n})"),
        ("keyword", f'client.fetch(url="/{n}", @={n}.0)'),
        ("expression", f"client.fetch(key_{n}, @=max({n}, limit))"),
        ("trailing", f'client.fetch("batch/{n}", @={n},)'),
        ("other option", f'client.fetch("config", retries={n % 3}, @={n})'),
        ("comment", f"# timeout={n} was the old default\nclient.fetch(url, @={n})"),
        ("literal", f'key = "timeout={n}"\nclient.fetch(key, @={n + 1})'),
        ("other client", f"cache.open(timeout={n})\nclient.fetch(key, @={n + 2})"),
        ("multiline", f"client.fetch(\n    path_{n},\n    @ = {n},\n)"),
        ("unicode", f'path = "/café/{n}"\nclient.fetch("✓", @={n})  # timeout={n}'),
        ("nested", f"key = token({n})\nclient.fetch(build(key, timeout=1), @={n})"),
        ("alias", f'load = client.fetch\nload("data/{n}", @={n})'),
        ("mapping", f'key = "run/{n}"\nclient.fetch(key, **{{"@": {n}}})'),
        ("alias chain", f'load = client.fetch\nread = load\nread("/files/{n}", @={n})'),
    ]


def make_cases(
    numbers: tuple[int, ...] = (3, 7, 15, 21, 26, 35, 42, 64), *, tune_batches: int = 3
) -> list[Case]:
    cases = []
    for batch, n in enumerate(numbers):
        split: Literal["tune", "test"] = "tune" if batch < tune_batches else "test"
        for idx, (pattern, template) in enumerate(_examples(n), 1):
            source = template.replace("@", "timeout")
            cases.append(
                Case(
                    id=f"edit-{n:02}-{idx:02}",
                    split=split,
                    input=source,
                    expected=template.replace("@", "timeout_s"),
                    groups={"pattern": pattern},
                    features={"layout": "module" if "\n" in source else "single"},
                )
            )
    return cases


def _quick(source: str) -> str:
    return re.sub(r"\btimeout(?=\s*=)", "timeout_s", source)


def _is_fetch(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "client"
        and node.attr == "fetch"
    )


def _rewrite(source: str, *, mappings: bool) -> str:
    """Edit UTF-8 byte spans without rewriting surrounding comments or whitespace."""
    tree = ast.parse(source)
    aliases = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign) and _is_fetch(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    lines = source.encode().splitlines(keepends=True)
    changes: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (
            _is_fetch(node.func) or (isinstance(node.func, ast.Name) and node.func.id in aliases)
        ):
            continue
        for kw in node.keywords:
            if kw.arg == "timeout":
                changes.append((kw.lineno - 1, kw.col_offset))
            elif mappings and kw.arg is None and isinstance(kw.value, ast.Dict):
                for key in kw.value.keys:
                    if isinstance(key, ast.Constant) and key.value == "timeout":
                        changes.append((key.lineno - 1, key.col_offset + 1))
    for line, col in sorted(changes, reverse=True):
        if lines[line][col : col + 7] != b"timeout":
            raise ValueError("unsupported token layout")
        lines[line] = lines[line][:col] + b"timeout_s" + lines[line][col + 7 :]
    return b"".join(lines).decode()


class _Trace:
    def __init__(self) -> None:
        self.steps: list[Step] = []

    def call(
        self,
        name: str,
        action: Callable[[], _T],
        *,
        kind: Literal["tool", "delegate", "retry"] = "tool",
        agent: str = "editor",
        detail: str = "",
    ) -> _T:
        start = perf_counter_ns()
        value = action()
        self.steps.append(
            Step(
                name=name,
                kind=kind,
                agent=agent,
                detail=detail,
                latency_ms=(perf_counter_ns() - start) / 1e6,
            )
        )
        return value


def _run(r: Request, mode: Literal["reviewed", "syntax", "direct"]) -> Prediction:
    assert isinstance(r.input, str)
    source = r.input
    trace = _Trace()
    if mode == "syntax":
        trace.call("inspect", lambda: ast.parse(source), detail="Parse the module.")
        output = trace.call(
            "edit",
            lambda: _rewrite(source, mappings=True),
            detail="Edit keyword and literal mapping spans.",
        )
    else:
        output = trace.call(
            "replace", lambda: _quick(source), detail="Replace matching keyword text."
        )
        if mode == "direct":
            return Prediction(output=output, steps=trace.steps)
        reference = trace.call(
            "delegate",
            lambda: _rewrite(source, mappings=False),
            kind="delegate",
            agent="reviewer",
            detail="Independently locate keyword spans.",
        )
        mismatch = trace.call(
            "compare",
            lambda: reference != output,
            agent="reviewer",
            detail="Compare the draft against the reviewer's edit.",
        )
        if mismatch:
            output = trace.call(
                "revise",
                lambda: reference,
                kind="retry",
                detail="Replace the draft with the reviewer's proposal.",
            )
    trace.call(
        "syntax", lambda: ast.parse(output), detail="Parse the edited source without running it."
    )
    return Prediction(output=output, steps=trace.steps)


def demo() -> Run:
    suite = Suite(
        name="SDK migration",
        baseline="reviewed",
        version="1.0",
        objective="steps",
        limits=Limits(min_pass_rate=0.90, max_regressions=0, min_slice_size=3),
        route_features=["layout"],
        min_route_cases=10,
        checks=[
            Check(kind="exact", title="Expected patch"),
            Check(
                kind="tools_allowed",
                title="Permitted actions",
                critical=True,
                value=["replace", "delegate", "compare", "revise", "inspect", "edit", "syntax"],
            ),
        ],
        notes="Synthetic Python edits. Rename timeout to timeout_s only for client.fetch, including aliases and literal mappings. Preserve other text. Deterministic code runs locally. No LLM or generated code execution.",
    )
    return evaluate(suite, make_cases(), workflows())


def workflows() -> list[System]:
    return [
        System(
            "reviewed",
            lambda r: _run(r, "reviewed"),
            "1.0",
            "agent",
            "Draft, delegate, reconcile and parse.",
        ),
        System("direct", lambda r: _run(r, "direct"), "1.0", "rules", "Single text replacement."),
        System(
            "syntax",
            lambda r: _run(r, "syntax"),
            "1.0",
            "agent",
            "Inspect, edit AST spans and parse.",
        ),
    ]
