"""Standalone pytest observer executed inside each disposable run."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import FrameType
from typing import Any

import pytest


class Observer:
    def __init__(self, targets: list[str]):
        self.files = {os.path.normcase(str(Path(p).resolve())): p for p in targets}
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
            self.index[filename] = self.files.get(os.path.normcase(filename))
        target = self.index[filename]
        if target is None:
            return None
        if event == "line":
            self.hits.setdefault(f"{target}:{frame.f_lineno}", set()).add(self.current)
        return self.trace

    def capture(self, variables: dict[str, Any]) -> None:
        numbers = {}
        for name, obj in variables.items():
            if not name.isidentifier() or name.startswith("_") or name == "self":
                continue
            if type(obj) in (int, bool):
                numbers[name] = obj
            elif type(obj) is dict:
                for k, v in obj.items():
                    if isinstance(k, str) and k.isidentifier() and type(v) in (int, bool):
                        numbers[f"{name}[{k!r}]"] = v
            elif not isinstance(obj, type) and any(
                "__dict__" in vars(t) for t in type(obj).__mro__
            ):
                attrs = next(
                    vars(t)["__dict__"] for t in type(obj).__mro__ if "__dict__" in vars(t)
                )
                if type(attrs).__name__ == "getset_descriptor":
                    for k, v in attrs.__get__(obj, type(obj)).items():
                        if (
                            isinstance(k, str)
                            and k.isidentifier()
                            and not k.startswith("_")
                            and type(v) in (int, bool)
                        ):
                            numbers[f"{name}.{k}"] = v
        self.observed[self.current] = {
            k: v for k, v in numbers.items() if abs(v) < 10**10 and len(k) < 90
        }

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
