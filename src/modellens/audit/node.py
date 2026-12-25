"""Run the same Node test files against fresh copies, verify the exact failing assertion."""

from __future__ import annotations

import json
import math
import posixpath
import shutil
import time
from pathlib import Path
from typing import Any

from ..agent.process import execute
from . import javascript as js
from .plan import Change
from .run import Result, diff, proposal_path, workspace


def executable(path: str | None) -> str:
    if path:
        p = Path(path).absolute()
        if not p.is_file():
            raise ValueError("--node must point to an existing Node executable")
        return str(p)
    return shutil.which("node") or "node"


def trial(
    data: dict[str, bytes],
    node: str,
    targets: list[str],
    tests: list[str],
    timeout: int,
    observe: bool = False,
) -> Result:
    with workspace(data) as (dest, root, env):
        result = dest / "result.json"
        values = dest / "values.jsonl"
        env.update(
            LENS_RESULT=str(result),
            LENS_TARGETS=json.dumps(targets),
            LENS_VALUES=str(values),
            NO_COLOR="1",
        )
        args = [
            node,
            "--test",
            "--test-concurrency=1",
            "--experimental-test-coverage",
            "--test-reporter=" + Path(__file__).with_name("reporter.mjs").as_uri(),
        ]
        if observe:
            args += ["--import", Path(__file__).with_name("observe.mjs").as_uri()]
        try:
            code, _ = execute([*args, "--", *tests], root, env, timeout)
        except (TimeoutError, ValueError, OSError) as exc:
            return {"error": str(exc)}
        if not result.exists() or code not in (0, 1):
            return {
                "error": f"Node test runner did not finish (exit {code}). Use Node 24+ with node:test."
            }
        if any(
            (root / p).is_symlink()
            or not (root / p).is_file()
            or (root / p).read_bytes() != data[p]
            for p in set(tests + targets)
        ):
            return {"error": "Test or target changed during execution"}
        r: Result = json.loads(result.read_bytes())
        rows = r["rows"]
        summary = r.get("summary") or {}
        if (
            not rows
            or not r["coverage"]
            or summary.get("tests") != len(rows)
            or summary.get("cancelled")
            or {i["file"] for i in rows} != set(tests)
        ):
            return {
                "error": "Missing Node coverage, empty test file, cancellation or incomplete discovery. Use node:test and runnable imports."
            }
        r["exit"] = code
        r["ids"] = [i["file"] + "::" + i["name"] for i in rows]
        r["skips"] = [
            name for name, row in zip(r["ids"], rows, strict=True) if row["state"] == "skip"
        ]
        r["failed"] = [
            name for name, row in zip(r["ids"], rows, strict=True) if row["state"] == "fail"
        ]
        if len(r["ids"]) != len(set(r["ids"])):
            return {"error": "Repeated Node test names within a file. Choose uniquely named tests."}
        if (not r["failed"] and code) or len(r["skips"]) == len(rows):
            return {"error": "Node exited abnormally or no tests ran"}
        if observe:
            observed: dict[str, Any] = {}
            if values.exists() and values.stat().st_size < 4_000_000:
                for line in values.read_bytes().splitlines():
                    rec = json.loads(line)
                    k = rec["key"]
                    observed[k] = rec["values"] if k not in observed else {}
            r["observed"] = observed
        return r


def reached(r: Result, c: Change) -> bool:
    return c.line in r.get("hit", {}).get(c.file, [])


def classify(base: Result, r: Result, c: Change) -> str:
    if not reached(r, c) or base["ids"] != r["ids"] or base["skips"] != r["skips"]:
        return "inconclusive"
    if not r["failed"] and r["exit"] == 0:
        return "survived"
    if (
        r["exit"] == 1
        and r["failed"]
        and all(row["line"] for row in r["rows"] if row["state"] == "fail")
    ):
        return "caught"
    return "inconclusive"


def propose(
    points: dict[str, js.Site], before: Result, after: Result, c: Change
) -> list[tuple[js.Site, str]]:
    candidates = []
    for key, site in points.items():
        original = before.get("observed", {}).get(key, {})
        altered = after.get("observed", {}).get(key)
        if not altered:
            continue
        for path, v in original.items():
            if path not in altered or (type(v) is type(altered[path]) and v == altered[path]):
                continue
            expr = site.name + path
            if len(expr) > 70:
                continue
            line = f"assert.strictEqual({expr}, {json.dumps(v)}){site.terminator}"
            rank = (not (c.field and expr.split(".")[-1] == c.field), len(expr))
            candidates.append((rank, site, line))
    return [(s, line) for _, s, line in sorted(candidates, key=lambda item: item[0])[:3]]


def audit(
    data: dict[str, bytes],
    node: str,
    options: list[Change],
    tests: list[str],
    limit: int,
    timeout: int,
    seconds: int,
    patches: int,
    extra: tuple[str, bytes] | None = None,
    append: bytes | None = None,
) -> tuple[Result, dict[str, str]]:
    start = time.monotonic()
    targets = sorted({c.file for c in options})
    report: Result = {
        "runner": "node:test",
        "tests": tests,
        "findings": [],
        "candidates": len(options),
        "budget": seconds,
        "limit": limit,
        "runs": 0,
    }
    artifacts: dict[str, str] = {}

    def run(snapshot: dict[str, bytes], selection: list[str], observe: bool = False) -> Result:
        left = math.ceil(seconds - (time.monotonic() - start))
        if left < 1:
            report["budget_exhausted"] = True
            return {"error": "Time budget reached"}
        report["runs"] += 1
        result = trial(snapshot, node, targets, selection, min(timeout, left), observe)
        if time.monotonic() - start >= seconds:
            report["budget_exhausted"] = True
        return result

    base = run(data, tests)
    report.update(
        passed=sum(i["state"] == "pass" for i in base.get("rows", [])),
        skipped=base.get("skips", []),
        failed=base.get("failed", []),
    )
    if base.get("exit") != 0 or base.get("failed"):
        kinds = sorted({str(i["kind"]) for i in base.get("rows", []) if i.get("kind")})
        report.update(
            status="blocked",
            error=base.get(
                "error",
                "Node baseline failed. Check imports, dependencies and test selection. "
                + " ".join(kinds),
            ),
        )
        return report, artifacts
    live = [c for c in options if reached(base, c)]
    report["unreached"] = len(options) - len(live)
    report["unreached_examples"] = list(
        dict.fromkeys(f"{c.file}:{c.line}" for c in options if not reached(base, c))
    )[:8]
    points = js.sites(data, tests) if patches and not extra and not append else {}
    observed: Result = {}

    def prove(
        row: Result, c: Change, path: str, body: bytes, added_line: int | None, origin: str
    ) -> bool:
        new = path not in data
        selected = [*tests, path] if new else tests
        original = run(data | {path: body}, selected)
        if (
            original.get("exit") != 0
            or original.get("failed")
            or not reached(original, c)
            or original["skips"] != base["skips"]
        ):
            return False
        ids = [n for n in original["ids"] if not new or not n.startswith(path + "::")]
        if origin == "appended":
            if len(ids) != len(base["ids"]) + 1 or ids[:-1] != base["ids"]:
                return False
        elif ids != base["ids"]:
            return False
        broken = run(data | {path: body, c.file: c.edit(data[c.file])}, selected)
        if classify(original, broken, c) != "caught":
            return False
        failures = [i for i in broken["rows"] if i["state"] == "fail"]
        if (
            len(failures) != 1
            or failures[0]["file"] != path
            or (added_line and failures[0]["line"] != added_line)
        ):
            return False
        failure = failures[0]
        line = failure["line"]
        rows = body.decode().splitlines()
        if origin == "appended" and (
            path + "::" + failure["name"] != ids[-1] or line <= len(data[path].splitlines())
        ):
            return False
        if not 1 <= line <= len(rows):
            return False
        # Replay without instrumentation to reject unstable values and intermittent failures.
        restored = run(data | {path: body}, selected)
        if classify(original, restored, c) != "survived":
            return False
        patch = diff(path, data.get(path, b""), body)
        if new:
            patch = f"diff --git a/{path} b/{path}\nnew file mode 100644\n" + patch.replace(
                "--- a/" + path, "--- /dev/null", 1
            )
        if patch in artifacts.values():
            return False
        name = f"test-{len(artifacts) + 1:02d}.patch"
        artifacts[name] = patch
        row.update(
            status="gap",
            origin=origin,
            patch=name,
            assertion=rows[line - 1].strip(),
            proof={
                "node": path + "::" + failure["name"],
                "line": line,
                "original_passed": original["summary"]["passed"],
                "mutated_failure": line,
                "restored_passed": restored["summary"]["passed"],
            },
        )
        return True

    for c in live[:limit]:
        if report.get("budget_exhausted"):
            break
        altered = data | {c.file: c.edit(data[c.file])}
        result = run(altered, tests)
        state = classify(base, result, c)
        row: Result = {
            "file": c.file,
            "line": c.line,
            "reason": c.reason,
            "start": c.start,
            "before": c.original,
            "after": c.replacement,
            "tests": tests,
            "status": state,
        }
        report["findings"].append(row)
        if state == "inconclusive":
            row["error"] = result.get(
                "error", "Discovery, coverage or non-assertion failure changed"
            )
        elif state == "caught":
            row["caught_by"] = {
                i["file"] + "::" + i["name"]: i["line"]
                for i in result["rows"]
                if i["state"] == "fail"
            }
        elif len(artifacts) < patches:
            if append:
                path = tests[0]
                nl = b"\r\n" if b"\r\n" in data[path] else b"\n"
                body = data[path] + nl + append.replace(b"\n", nl)
                if not prove(row, c, path, body, None, "appended"):
                    row["proposal"] = "Could not verify the appended test against this change"
                continue
            candidate = extra or js.boundary(data, c)
            if candidate:
                path = proposal_path(data, tests, candidate[0])
                body = candidate[1]
                if not extra:
                    rel = posixpath.relpath(c.file, posixpath.dirname(path) or ".")
                    body = body.replace(
                        b"__LENS_MODULE__",
                        json.dumps(rel if rel.startswith(".") else "./" + rel).encode(),
                    )
                if path.casefold() not in {p.casefold() for p in data} and prove(
                    row, c, path, body, None, "supplied" if extra else "boundary"
                ):
                    continue
                row["proposal"] = "Could not verify the proposed test against this change"
            if points:
                if not observed:
                    observed = run(js.instrument(data, points), tests, True)
                if classify(base, observed, c) != "survived":
                    continue
                seen = run(js.instrument(altered, points), tests, True)
                if classify(base, seen, c) != "survived":
                    continue
                for site, check in propose(points, observed, seen, c):
                    if prove(
                        row,
                        c,
                        site.file,
                        js.insert(data[site.file], site, check),
                        site.line,
                        "observed",
                    ):
                        break
    states = {r["status"] for r in report["findings"]}
    report["status"] = (
        "review"
        if states & {"gap", "survived"}
        else "incomplete"
        if len(report["findings"]) != len(options)
        or "inconclusive" in states
        or base["skips"]
        or report.get("budget_exhausted")
        else "caught"
    )
    report["elapsed"] = round(time.monotonic() - start, 2)
    return report, artifacts
