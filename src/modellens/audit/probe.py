"""Standalone pytest observer executed inside each disposable run."""

from __future__ import annotations

import json
import os
import re
import sys
from itertools import islice
from pathlib import Path
from types import FrameType
from typing import Any

import pytest


class Observer:
    def __init__(self, targets: list[str]):
        self.files = {os.path.normcase(str(Path(p).resolve())): p for p in targets}
        self.names = {os.path.basename(path) for path in self.files}
        self.index: dict[str, str | None] = {}
        self.current = ""
        self.code = None
        self.nodes: list[str] = []
        self.outcomes: dict[str, dict[str, str]] = {}
        self.hits: dict[str, set[str]] = {}
        self.observed: dict[str, dict[str, int | bool]] = {}
        self.failures: dict[str, int] = {}

    def pytest_collection_finish(self, session: Any) -> None:
        self.nodes = [item.nodeid for item in session.items]

    def trace(self, frame: FrameType, event: str, arg: Any) -> Any:
        if frame.f_code is self.code:
            if event == "return":
                self.capture(frame.f_locals)
            return self.trace
        filename = frame.f_code.co_filename
        if filename not in self.index:
            # Python may retain an alias (including Windows short paths) in co_filename.
            # Resolve only potential targets and cache the result per source filename.
            key = os.path.normcase(filename)
            if key not in self.files and os.path.basename(key) in self.names:
                key = os.path.normcase(os.path.realpath(filename))
            self.index[filename] = self.files.get(key)
        target = self.index[filename]
        if target is None:
            return None
        if event == "line":
            self.hits.setdefault(f"{target}:{frame.f_lineno}", set()).add(self.current)
        return self.trace

    def capture(self, variables: dict[str, Any]) -> None:
        numbers: dict[str, int | bool] = {}
        remaining = 250

        def visit(name: str, obj: Any, depth: int) -> None:
            nonlocal remaining
            remaining -= 1
            if (
                depth > 5
                or len(name) > 90
                or re.search(
                    r"token|secret|passw|key|nonce|email|pin|phone|credential|timestamp|session",
                    name,
                    re.I,
                )
            ):
                return
            if type(obj) in (int, bool):
                if abs(obj) < 10**9:
                    numbers[name] = obj
                return
            if type(obj) in (list, tuple):
                for i, entry in enumerate(obj[:4]):
                    if remaining <= 0:
                        break
                    visit(f"{name}[{i}]", entry, depth + 1)
                return
            mapping = type(obj) is dict
            if mapping:
                fields = obj
            elif depth == 0 and not isinstance(obj, type):
                attrs = next(
                    (vars(t)["__dict__"] for t in type(obj).__mro__ if "__dict__" in vars(t)), None
                )
                if attrs is None or type(attrs).__name__ != "getset_descriptor":
                    return
                fields = attrs.__get__(obj, type(obj))
            else:
                return
            for k, v in islice(fields.items(), 40):
                if remaining <= 0:
                    break
                if type(k) is str and k.isidentifier() and not k.startswith("_"):
                    visit(name + (f"[{k!r}]" if mapping else f".{k}"), v, depth + 1)

        for key, value in variables.items():
            if remaining <= 0:
                break
            if key.isidentifier() and not key.startswith("_") and key != "self":
                visit(key, value, 0)
        self.observed[self.current] = numbers

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_protocol(self, item: Any, nextitem: Any) -> Any:
        self.current = item.nodeid
        self.code = getattr(getattr(item, "obj", None), "__code__", None)
        old = sys.gettrace()
        sys.settrace(self.trace)
        try:
            yield
        finally:
            sys.settrace(old)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item: Any, call: Any) -> Any:
        result = yield
        report = result.get_result()
        state = "xfail" if hasattr(report, "wasxfail") else report.outcome
        self.outcomes.setdefault(item.nodeid, {})[call.when] = state
        if call.when == "call" and call.excinfo and call.excinfo.errisinstance(AssertionError):
            entry = call.excinfo.traceback[-1]
            if Path(entry.path).resolve() == Path(item.path).resolve():
                self.failures[item.nodeid] = entry.lineno + 1


def main() -> None:
    root = Path.cwd()
    sys.path[:0] = [str(root / "src"), str(root)]
    spec = Path(sys.argv[1])
    config = json.loads(spec.read_text(encoding="utf8"))
    plugin = Observer(config["files"])
    code = pytest.main(
        ["-q", "--tb=short", "-o", "addopts=", "-p", "no:cacheprovider", "--", *config["tests"]],
        plugins=[plugin],
    )
    spec.write_text(
        json.dumps(
            {
                "nodes": plugin.nodes,
                "outcomes": plugin.outcomes,
                "hits": {k: sorted(v) for k, v in plugin.hits.items()},
                "observed": plugin.observed,
                "failures": plugin.failures,
            }
        ),
        encoding="utf8",
    )
    raise SystemExit(code)


if __name__ == "__main__":
    main()
