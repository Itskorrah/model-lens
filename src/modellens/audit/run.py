"""Run trusted local tests on independent byte snapshots. No Git worktree edits."""

from __future__ import annotations

import ast
import difflib
import json
import math
import os
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..agent.process import environment, execute
from .plan import Change

PASS = {"setup": "passed", "call": "passed", "teardown": "passed"}
Result = dict[str, Any]


def interpreter(root: Path, python: str | None) -> str:
    if python:
        p = Path(python).absolute()
        if not p.is_file():
            raise ValueError("Specify an existing Python executable with pytest installed")
        return str(p)
    local = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(local) if local.is_file() else sys.executable


@contextmanager
def workspace(data: dict[str, bytes]) -> Iterator[tuple[Path, Path, dict[str, str]]]:
    with tempfile.TemporaryDirectory(prefix="ml-") as folder:
        dest = Path(folder).resolve()
        root = dest / "checkout"
        home = dest / "home"
        home.mkdir()
        for path, content in data.items():
            p = root / path
            if not p.is_relative_to(root) or ".." in Path(path).parts:
                raise ValueError("Invalid snapshot path")
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(content)
        yield dest, root, environment(home)


def trial(
    data: dict[str, bytes], python: str, targets: list[str], tests: list[str], timeout: int
) -> Result:
    with workspace(data) as (dest, root, env):
        spec = dest / "run.json"
        spec.write_text(json.dumps({"files": targets, "tests": tests}), encoding="utf8")
        env.update(
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1"
        )
        try:
            code, log = execute(
                [
                    python,
                    "-I",
                    "-B",
                    "-X",
                    "utf8",
                    str(Path(__file__).with_name("probe.py")),
                    str(spec),
                ],
                root,
                env,
                timeout,
            )
        except (TimeoutError, ValueError) as e:
            return {"error": str(e)}
        result: Result = json.loads(spec.read_bytes())
        if code not in (0, 1) or not result.get("nodes"):
            hint = "pytest did not complete"
            for marker in [
                "ModuleNotFoundError",
                "ImportError",
                "SyntaxError",
                "no tests ran",
                "ERROR",
                "No module named pytest",
            ]:
                if marker in log:
                    hint = marker
                    break
            return {
                "error": f"{hint} (exit {code}). Check --python, dependencies and --test. Plugin autoload is off."
            }
        if any(
            (root / p).is_symlink()
            or not (root / p).is_file()
            or (root / p).read_bytes() != data[p]
            for p in {*targets, *(x.split("::")[0] for x in tests)}
        ):
            return {"error": "Test or target changed during execution"}
        result["exit"] = code
        return result


def valid(r: Result, required: list[str] | None = None) -> bool:
    return bool(
        r.get("nodes")
        and len(set(r["nodes"])) == len(r["nodes"])
        and (required is None or sorted(required) == sorted(r["nodes"]))
        and r["exit"] == 0
        and all(r["outcomes"].get(n) == PASS for n in r["nodes"])
    )


def classify(r: Result, required: list[str], key: str) -> str:
    if not set(required).issubset(r.get("hits", {}).get(key, [])):
        return "inconclusive"
    if valid(r, required):
        return "survived"
    if (
        r.get("exit") == 1
        and sorted(r["nodes"]) == sorted(required)
        and r["failures"]
        and all(
            r["outcomes"].get(n) == (PASS | {"call": "failed"} if n in r["failures"] else PASS)
            for n in required
        )
    ):
        return "caught"
    return "inconclusive"


def suggestion(
    data: dict[str, bytes], node: str, field: str, before: Result, after: Result
) -> tuple[str, bytes, int, str] | None:
    parts = node.split("::")
    if len(parts) != 2 or "[" in node:
        return None
    path, name = parts
    if path not in data or not name.isidentifier():
        return None
    values = before["observed"].get(node, {})
    current = after["observed"].get(node, {})

    def exact(var: str) -> bool:
        return bool(
            field and (var.endswith("." + field) or var.endswith(f"[{field!r}]") or var == field)
        )

    for var in sorted(values, key=lambda x: (not exact(x), len(x), x)):
        v = values[var]
        if current.get(var) == v or (var not in current and not exact(var)):
            continue
        raw = data[path]
        func = next(
            (f for f in ast.parse(raw).body if isinstance(f, ast.FunctionDef) and f.name == name),
            None,
        )
        if (
            not func
            or not isinstance(func.body[-1], ast.Assert)
            or not func.end_lineno
            or func.lineno == func.end_lineno
        ):
            continue
        n = func.end_lineno
        rows = raw.splitlines(keepends=True)
        nl = b"\r\n" if b"\r\n" in raw else b"\n"
        if not rows[n - 1].endswith(b"\n"):
            continue
        op = "is" if type(v) is bool else "=="
        check = f"assert {var} {op} {v!r}"
        rows.insert(n, b" " * func.body[-1].col_offset + check.encode() + nl)
        return path, b"".join(rows), n + 1, check
    return None


def proposal_path(data: dict[str, bytes], tests: list[str], name: str) -> str:
    folder = Path(tests[0].split("::")[0]).parent
    if not any(part.lower() == "tests" for part in folder.parts):
        folder = Path(
            next((p.split("/")[0] for p in data if p.split("/")[0].lower() == "tests"), "tests")
        )
    return (folder / name).as_posix()


def boundary(data: dict[str, bytes], c: Change) -> tuple[str, bytes] | None:
    """Propose the exact equality case for a simple pure one-argument predicate."""
    if c.original not in {"<", ">", "<=", ">="}:
        return None
    module = Path(c.file.removeprefix("src/")).with_suffix("").parts
    if not all(p.isidentifier() for p in module):
        return None
    for fn in ast.parse(data[c.file]).body:
        if (
            not isinstance(fn, ast.FunctionDef)
            or fn.decorator_list
            or len(fn.args.args) != 1
            or fn.args.posonlyargs
            or fn.args.kwonlyargs
        ):
            continue
        body = fn.body
        if ast.get_docstring(fn):
            body = body[1:]
        equal = c.original.endswith("=")
        expected: object = equal
        selected: ast.expr | None
        if len(body) == 1 and isinstance(body[0], ast.Return):
            comp = body[0].value
            if isinstance(comp, ast.IfExp):
                selected = comp.body if equal else comp.orelse
                if not isinstance(selected, ast.Constant) or type(selected.value) not in (
                    bool,
                    int,
                    type(None),
                ):
                    continue
                expected, comp = selected.value, comp.test
        elif body and isinstance(body[0], ast.If):
            branch = body[0]
            fallback = branch.orelse or body[1:]
            if (branch.orelse and len(body) != 1) or len(branch.body) != 1 or len(fallback) != 1:
                continue
            yes, no = branch.body[0], fallback[0]
            if not isinstance(yes, ast.Return) or not isinstance(no, ast.Return):
                continue
            selected = yes.value if equal else no.value
            if not isinstance(selected, ast.Constant) or type(selected.value) not in (
                bool,
                int,
                type(None),
            ):
                continue
            expected, comp = selected.value, branch.test
        else:
            continue
        if type(expected) is int and abs(expected) >= 10**9:
            continue
        if not isinstance(comp, ast.Compare) or comp.lineno != c.line or len(comp.ops) != 1:
            continue
        left, right = comp.left, comp.comparators[0]
        if (
            not isinstance(left, ast.Name)
            or left.id != fn.args.args[0].arg
            or not isinstance(right, ast.Constant)
            or type(right.value) is not int
            or abs(right.value) > 10**9
        ):
            continue
        name = f"test_lens_{fn.name}_boundary.py"
        op = "==" if type(expected) is int else "is"
        source = f"from {'.'.join(module)} import {fn.name}\n\n\ndef {name[:-3]}():\n    assert {fn.name}({right.value}) {op} {expected!r}\n"
        return name, source.encode()
    return None


def diff(path: str, old: bytes, new: bytes) -> str:
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in difflib.unified_diff(
            old.decode().splitlines(True),
            new.decode().splitlines(True),
            fromfile="a/" + path,
            tofile="b/" + path,
        )
    )


def audit(
    data: dict[str, bytes],
    python: str,
    options: list[Change],
    tests: list[str],
    limit: int,
    timeout: int,
    seconds: int,
    patches: int,
    extra: tuple[str, bytes] | None = None,
) -> tuple[Result, dict[str, str]]:
    start = time.monotonic()
    files = sorted({c.file for c in options})
    report: Result = {
        "tests": tests,
        "findings": [],
        "candidates": len(options),
        "budget": seconds,
        "limit": limit,
        "runs": 0,
    }
    artifacts: dict[str, str] = {}

    def run(snapshot: dict[str, bytes], selected: list[str]) -> Result:
        remaining = math.ceil(seconds - (time.monotonic() - start))
        if remaining < 1:
            report["budget_exhausted"] = True
            return {"error": "Time budget reached"}
        report["runs"] += 1
        outcome = trial(snapshot, python, files, selected, min(remaining, timeout))
        if time.monotonic() - start >= seconds:
            report["budget_exhausted"] = True
        return outcome

    base = run(data, tests)
    passed = [n for n in base.get("nodes", []) if base["outcomes"].get(n) == PASS]
    skipped = [
        n
        for n in base.get("nodes", [])
        if "skipped" in base["outcomes"].get(n, {}).values()
        or "xfail" in base["outcomes"].get(n, {}).values()
    ]
    failed = [n for n in base.get("nodes", []) if n not in passed + skipped]
    report.update(passed=len(passed), skipped=skipped, failed=failed)
    if (
        not passed
        or failed
        or base.get("exit") != 0
        or len(set(base["nodes"])) != len(base["nodes"])
    ):
        report.update(
            status="blocked",
            error=base.get(
                "error",
                "Baseline failed, repeated tests or no passing tests. Fix the baseline before interpreting gaps.",
            ),
        )
        return report, artifacts
    passed_set = set(passed)

    def reached(c: Change) -> list[str]:
        return sorted(passed_set.intersection(base["hits"].get(f"{c.file}:{c.line}", [])))

    live = [o for o in options if reached(o)]
    report["unreached"] = len(options) - len(live)
    report["unreached_examples"] = list(
        dict.fromkeys(f"{o.file}:{o.line}" for o in options if not reached(o))
    )[:8]
    controls = {tuple(sorted(passed)): base} if not skipped else {}
    for c in live[:limit]:
        key = f"{c.file}:{c.line}"
        ids = reached(c)
        if tuple(ids) not in controls:
            controls[tuple(ids)] = run(data, ids)
        control = controls[tuple(ids)]
        row: Result = {
            "file": c.file,
            "line": c.line,
            "reason": c.reason,
            "start": c.start,
            "before": c.original,
            "after": c.replacement,
            "tests": ids,
            "status": "inconclusive",
        }
        report["findings"].append(row)
        if classify(control, ids, key) != "survived":
            row["error"] = control.get("error", "Focused baseline did not reproduce")
            if report.get("budget_exhausted"):
                break
            continue
        altered = data | {c.file: c.edit(data[c.file])}
        r = run(altered, ids)
        state = classify(r, ids, key)
        row["status"] = state
        if state == "caught":
            row["caught_by"] = r["failures"]
        elif state == "inconclusive":
            row["error"] = r.get("error", "Changed execution, skip or non-assertion failure")
        elif (
            len(artifacts) < patches
            and (not extra or not artifacts)
            and (candidate := extra or boundary(data, c))
        ):
            path = proposal_path(data, tests, candidate[0])
            if any(path.casefold() == p.casefold() for p in data):
                row["proposal"] = "A test with this name already exists"
                continue
            body = candidate[1]
            proof = run(data | {path: body}, [*tests, path])
            added = [n for n in proof.get("nodes", []) if n.startswith(path + "::")]
            if (
                added
                and proof.get("exit") == 0
                and all(proof["outcomes"].get(n) == s for n, s in base["outcomes"].items())
                and all(proof["outcomes"].get(n) == PASS for n in added)
            ):
                fresh = run(data | {path: body}, added)
                broken = run(altered | {path: body}, added)
                if (
                    classify(fresh, added, key) == "survived"
                    and classify(broken, added, key) == "caught"
                ):
                    node, line = next(iter(broken["failures"].items()))
                    name = f"test-{len(artifacts) + 1:02d}.patch"
                    artifacts[name] = (
                        f"diff --git a/{path} b/{path}\nnew file mode 100644\n"
                        + diff(path, b"", body).replace("--- a/" + path, "--- /dev/null", 1)
                    )
                    row.update(
                        origin="supplied" if extra else "boundary",
                        status="gap",
                        patch=name,
                        assertion=body.decode().splitlines()[line - 1].strip(),
                        proof={
                            "node": node,
                            "line": line,
                            "original_passed": len(passed) + len(added),
                            "mutated_failure": line,
                        },
                    )
            if "patch" not in row:
                row["proposal"] = "Could not verify the proposed test against this change"
        elif not extra and len(artifacts) < patches:
            for node in ids:
                choice = suggestion(data, node, c.field, control, r)
                if not choice:
                    continue
                path, body, line, check = choice
                proof = run(data | {path: body}, tests)
                if (
                    proof.get("exit") != 0
                    or proof.get("nodes") != base["nodes"]
                    or proof.get("outcomes") != base["outcomes"]
                ):
                    continue
                broken = run(altered | {path: body}, ids)
                if classify(broken, ids, key) != "caught" or broken["failures"].get(node) != line:
                    continue
                restored = run(data | {path: body}, ids)
                patch = diff(path, data[path], body)
                if classify(restored, ids, key) != "survived" or patch in artifacts.values():
                    continue
                name = f"test-{len(artifacts) + 1:02d}.patch"
                artifacts[name] = patch
                row.update(
                    origin="observed",
                    status="gap",
                    patch=name,
                    assertion=check,
                    proof={
                        "node": node,
                        "line": line,
                        "original_passed": len(passed),
                        "restored_passed": len(ids),
                        "mutated_failure": line,
                    },
                )
                break
        if report.get("budget_exhausted"):
            break
    states = {r["status"] for r in report["findings"]}
    report["status"] = (
        "review"
        if states & {"gap", "survived"}
        else "incomplete"
        if not states
        or "inconclusive" in states
        or skipped
        or report["unreached"]
        or report.get("budget_exhausted")
        or len(live) > limit
        else "caught"
    )
    report["elapsed"] = round(time.monotonic() - start, 2)
    return report, artifacts
