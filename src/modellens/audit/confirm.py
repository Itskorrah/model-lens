"""Reproduce focused findings and check the combined test changes against a wider suite."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from . import javascript, node, plan, run
from .report import comparison
from .run import Result


@dataclass(frozen=True)
class Case:
    change: plan.Change
    test: str
    position: int
    lines: tuple[bytes, ...]
    assertion: str
    offset: int
    origin: str

    @property
    def file(self) -> str:
        return self.test.split("::", 1)[0]


def patch(path: str, data: dict[str, bytes], body: bytes) -> str:
    text = run.diff(path, data.get(path, b""), body)
    if path not in data:
        return f"diff --git a/{path} b/{path}\nnew file mode 100644\n" + text.replace(
            "--- a/" + path, "--- /dev/null", 1
        )
    return text


def read_case(folder: Path, data: dict[str, bytes], row: Result, js: bool) -> Case:
    source, line = row["file"], row["line"]
    name = row["patch"]
    if (
        source not in data
        or not plan.source(source)
        or source.endswith(plan.JS) != js
        or not re.fullmatch(r"test-[0-9]+\.patch", name)
        or (folder / name).is_symlink()
    ):
        raise ValueError("Invalid source or patch reference")
    changes = (javascript.changes if js else plan.changes)(source, data[source], {line})
    matches = [
        c
        for c in changes
        if c.original == row["before"]
        and c.replacement == row["after"]
        and c.start == row.get("start", c.start)
    ]
    if len(matches) != 1:
        raise ValueError("Ambiguous or unsupported change. Run a fresh audit.")
    proof = row["proof"]
    test = proof["node"]
    path = test.split("::", 1)[0]
    if (
        not plan.test_file(path)
        or path.endswith(plan.JS) != js
        or path.startswith(("-", "/"))
        or any(part in {"", ".", "..", ".git"} for part in path.split("/"))
        or any(ch in path for ch in ":\\\r\n\0")
    ):
        raise ValueError("Expected a relative test path")
    raw = (folder / name).read_bytes()
    if "patch_sha256" in row and row["patch_sha256"] != hashlib.sha256(raw).hexdigest():
        raise ValueError("Test patch changed after the audit")
    # Reconstruct one addition from the proof. Never execute Git directives from a report.
    hunk = raw.partition(b"\n@@ ")[2]
    additions = tuple(x[1:] for x in hunk.splitlines(True)[1:] if x.startswith(b"+"))
    old = data.get(path, b"").splitlines(True)
    for offset, text in enumerate(additions):
        if text.decode().strip() != row["assertion"]:
            continue
        pos = proof["line"] - 1 - offset
        if not 0 <= pos <= len(old):
            continue
        body = b"".join((*old[:pos], *additions, *old[pos:]))
        if patch(path, data, body).encode() == raw:
            return Case(matches[0], test, pos, additions, row["assertion"], offset, row["origin"])
    raise ValueError("Patch does not match the original test and assertion. Re-audit first.")


def load(folders: list[Path], data: dict[str, bytes]) -> tuple[bool, list[Case], list[str]]:
    fingerprint = plan.fingerprint(data)
    cases: dict[plan.Change, Case] = {}
    selected: list[str] = []
    runner = ""
    for folder in folders:
        try:
            info = json.loads((folder / "audit.json").read_bytes())
            if info["snapshot"] != fingerprint:
                raise ValueError(
                    "The checkout has changed since this audit. Run a fresh audit first."
                )
            if info["runner"] not in ("node:test", "pytest") or (
                runner and runner != info["runner"]
            ):
                raise ValueError("Choose reports from the same runner")
            runner = info["runner"]
            selected.extend(t.split("::", 1)[0] for t in info["tests"])
            for row in info["findings"]:
                if row["status"] == "gap":
                    case = read_case(folder, data, row, runner == "node:test")
                    if cases.setdefault(case.change, case) != case:
                        raise ValueError(
                            "Conflicting proposals for one change. Confirm separately."
                        )
        except (KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError("Expected a complete audit report") from exc
    if not cases:
        raise ValueError("No verified test improvements in these reports")
    return runner == "node:test", list(cases.values()), selected


def combine(
    data: dict[str, bytes], cases: list[Case]
) -> tuple[dict[str, bytes], dict[Case, int], str]:
    updates: dict[str, bytes] = {}
    locations: dict[Case, int] = {}
    for path in sorted({c.file for c in cases}):
        rows = data.get(path, b"").splitlines(True)
        shift = 0
        for case in sorted((c for c in cases if c.file == path), key=lambda c: c.position):
            if path not in data and shift:
                raise ValueError("Two proposals create the same file. Confirm separately.")
            pos = case.position + shift
            rows[pos:pos] = case.lines
            locations[case] = pos + case.offset + 1
            shift += len(case.lines)
        updates[path] = b"".join(rows)
    return data | updates, locations, "".join(patch(p, data, b) for p, b in updates.items())


def evaluate(
    data: dict[str, bytes],
    cases: list[Case],
    tests: list[str],
    js: bool,
    binary: str,
    seconds: int,
    timeout: int,
    report: Result,
) -> str:
    deadline = time.monotonic() + seconds
    targets = sorted({case.change.file for case in cases})

    def trial(snapshot: dict[str, bytes], group: list[str]) -> Result:
        left = math.ceil(deadline - time.monotonic())
        if left <= 0:
            raise ValueError("Confirmation budget reached. Increase --seconds.")
        report["runs"] += 1
        result = (node.trial if js else run.trial)(
            snapshot, binary, targets, group, min(timeout, left)
        )
        if "error" in result:
            raise ValueError(result["error"])
        if js:
            result["failures"] = {
                i["file"] + "::" + i["name"]: i["line"]
                for i in result["rows"]
                if i["state"] == "fail"
            }
            if result["skips"]:
                raise ValueError("Skipped tests in confirmation. Select a runnable group.")
        else:
            result["ids"] = result["nodes"]
            if not result["exit"] and not run.valid(result):
                raise ValueError("Skipped, repeated or incomplete pytest tests in confirmation")
        return result

    def check(snapshot: dict[str, bytes], group: list[str], base: Result, case: Case) -> Result:
        c = case.change
        r = trial(snapshot | {c.file: c.edit(data[c.file])}, group)
        if js:
            state = node.classify(base, r, c) if node.reached(base, c) else "inconclusive"
        else:
            key = f"{c.file}:{c.line}"
            hit = set(base["hits"].get(key, []))
            state = (
                run.classify(r, base["ids"], key)
                if hit.intersection(r["hits"].get(key, []))
                else "inconclusive"
            )
        if state == "inconclusive":
            raise ValueError(
                f"Inconsistent execution or non-assertion failure at {c.file}:{c.line}"
            )
        return r

    before = trial(data, tests)
    if before["exit"] or before["failures"]:
        raise ValueError("Original suite failed. Fix the baseline first.")
    report["before"] = len(before["ids"])
    useful = []
    for case in cases:
        original = check(data, tests, before, case)
        c = case.change
        report["findings"].append(
            {
                "file": c.file,
                "line": c.line,
                "start": c.start,
                "reason": c.reason,
                "before": c.original,
                "after": c.replacement,
                "test": case.test,
                "assertion": case.assertion,
                "origin": case.origin,
                "previous_failures": original["failures"],
                "status": "covered" if original["failures"] else "pending",
            }
        )
        if not original["failures"]:
            useful.append(case)
    if not useful:
        report.update(status="covered", after=report["before"])
        return ""
    updated, locations, artifact = combine(data, useful)
    group = tests + sorted({c.file for c in useful} - set(tests))
    after = trial(updated, group)
    if (
        after["exit"]
        or after["failures"]
        or not set(before["ids"]).issubset(after["ids"])
        or any(c.test not in after["ids"] for c in useful)
    ):
        raise ValueError(
            "Combined tests failed or discovery changed. Review the individual patches."
        )
    report.update(after=len(after["ids"]), patched_tests=group)
    for case, row in zip(cases, report["findings"], strict=True):
        result = check(updated, group, after, case)
        if not result["failures"] or (
            case in locations and result["failures"].get(case.test) != locations[case]
        ):
            raise ValueError("The combined patch did not reproduce the expected assertion failure.")
        row.update(
            failures=result["failures"], status="verified" if case in locations else "covered"
        )
    restored = trial(updated, group)
    if restored["ids"] != after["ids"] or restored["exit"] or restored["failures"]:
        raise ValueError("Restored tests did not repeat cleanly.")
    report.update(status="verified", verified=len(useful), restored=len(restored["ids"]))
    return artifact


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser(
        "confirm",
        help="Check proposed tests together on a trusted checkout",
        description="Replay trusted audit patches in temporary copies. Runs test code with host permissions.",
    )
    p.add_argument("reports", type=Path, nargs="+", help="Trusted audit output folder(s)")
    p.add_argument("--repo", type=Path, default=Path("."), help="Original Git root")
    group = p.add_mutually_exclusive_group()
    group.add_argument(
        "--all", action="store_true", help="Select all recognized pytest or node:test files"
    )
    group.add_argument(
        "--test",
        action="append",
        help="Select test files, repeatable. Node accepts filename globs.",
    )
    p.add_argument("--node")
    p.add_argument("--python")
    p.add_argument(
        "--plan", action="store_true", help="Show proposed checks without executing tests"
    )
    p.add_argument("--seconds", type=int, default=300)
    p.add_argument("--timeout", type=int, default=90)
    p.add_argument("-o", "--out", type=Path)
    p.add_argument("--open", action="store_true")
    p.add_argument("--json", action="store_true")


def dispatch(a: argparse.Namespace, out: Path, created: str) -> int:
    root = a.repo.resolve()
    if not 1 <= a.seconds <= 7200 or not 1 <= a.timeout <= 3600:
        raise ValueError("Choose 1-7200 seconds total and 1-3600 seconds per run")
    data = plan.files(root)
    js, cases, selected = load(a.reports, data)
    if a.all:
        selected = [
            path
            for path in data
            if plan.test_file(path)
            and (
                (js and path.endswith(plan.JS) and b"node:test" in data[path])
                or (not js and path.endswith(".py"))
            )
        ]
    if a.test:
        selected = a.test
    if not selected or any("::" in t for t in selected):
        raise ValueError("Select whole test files for confirmation")
    if js:
        tests = javascript.tests(data, set(), selected, set())
        binary = node.executable(a.node)
    else:
        tests = plan.tests(data, set(), selected)
        binary = run.interpreter(root, a.python)
    if any(c.file not in tests and c.file in data for c in cases):
        raise ValueError("Include each proposed test's original file in the selection")
    report: Result = {
        "project": root.name,
        "snapshot": plan.fingerprint(data),
        "status": "plan",
        "runner": "node:test" if js else "pytest",
        "created": created,
        "tests": tests,
        "runs": 0,
        "findings": [],
        "proposals": len(cases),
        "budget": a.seconds,
    }
    if a.plan:
        print(
            json.dumps(report)
            if a.json
            else f"{len(cases)} proposed fixes · no execution\n" + "\n".join(tests)
        )
        return 0
    if not a.json:
        print(
            f"Confirming {len(cases)} proposed fixes across {len(tests)} test files in disposable copies…",
            flush=True,
        )
    artifact = ""
    try:
        artifact = evaluate(data, cases, tests, js, binary, a.seconds, a.timeout, report)
        if plan.fingerprint(plan.files(root)) != report["snapshot"]:
            raise ValueError("Checkout changed during the comparison. Re-audit before applying.")
    except ValueError as exc:
        artifact = ""
        report.update(status="blocked", error=str(exc))
    out.mkdir(parents=True, exist_ok=False)
    report["report"] = str((out / "report.html").absolute())
    if artifact:
        report["patch"] = "tests.patch"
        (out / "tests.patch").write_bytes(artifact.encode())
    (out / "confirmation.json").write_bytes(json.dumps(report, indent=2).encode())
    (out / "report.html").write_bytes(comparison(report, artifact).encode())
    if a.json:
        print(json.dumps(report))
    else:
        if artifact:
            print(
                f"{report['before']} to {report['after']} passing tests · {report['verified']} newly caught · {out / 'tests.patch'}"
            )
        else:
            print(report.get("error", "Already covered by this selection. No patch needed."))
        print(report["report"])
    if a.open:
        webbrowser.open((out / "report.html").absolute().as_uri())
    return 2 if report["status"] == "blocked" else 0
