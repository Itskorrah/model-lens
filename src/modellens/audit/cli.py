"""Install and run Model Lens without model calls or a hosted service."""

from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import confirm, javascript, node, plan
from .report import LABELS, TITLES, write
from .run import audit, interpreter, proposal_path

EXAMPLE = {
    "orders.py": b'def receipt(event):\n    return dict(units=event.get("units"), refunded=event.get("refunded"))\n',
    "test_orders.py": b'from orders import receipt\n\n\ndef test_refund():\n    actual = receipt({"units": 4, "refunded": 2})\n    assert actual["units"] == 4\n',
}


TYPESCRIPT_EXAMPLE = {
    "qualify.mts": b"export function qualifies(points: number): boolean { return points >= 10 }\n",
    "qualify.test.mts": b"""import { test } from 'node:test'
import assert from 'node:assert/strict'
import { qualifies } from './qualify.mts'

test('above threshold qualifies', () => {
  assert.equal(qualifies(11), true)
})
""",
}


def register(sub: argparse._SubParsersAction[Any]) -> None:
    confirm.register(sub)
    for cmd, desc in (
        ("audit", "Check trusted Python, JavaScript or TypeScript tests in disposable copies"),
        ("try", "Run a tiny example with a real test gap"),
    ):
        p = sub.add_parser(
            cmd,
            help=desc,
            description=desc + ". Trusted code only. Temporary copies are not a security sandbox.",
        )
        p.add_argument("--node", help="Path to Node 24+ for node:test")
        p.add_argument("--engine", choices=["node", "python"], help="Select a runner")
        if cmd == "audit":
            p.add_argument("repo", type=Path, nargs="?", default=Path("."))
            scope = p.add_mutually_exclusive_group()
            scope.add_argument("--base", help="Compare working files with a Git revision")
            scope.add_argument(
                "--file",
                dest="focus",
                action="append",
                metavar="PATH[:LINE]",
                help="Focus on a production file or line, repeatable",
            )
            p.add_argument(
                "--test",
                action="append",
                metavar="PATH[::TEST]",
                help="Select a Node test file or glob (tests/*.test.mjs), pytest file or pytest node, repeatable",
            )
            p.add_argument(
                "--plan", action="store_true", help="Inspect selection without running code"
            )
            p.add_argument(
                "--python",
                help="Python executable with pytest. Defaults to .venv or the Lens interpreter",
            )
            p.add_argument("--limit", type=int, help="Maximum changes (default 5, deep 25)")
            p.add_argument("--seconds", type=int, help="Time budget (default 90, deep 600)")
            p.add_argument("--timeout", type=int, default=60, help="Per-run timeout in seconds")
            p.add_argument(
                "--deep", action="store_true", help="Use larger time, patch and change budgets"
            )
            p.add_argument("--no-patches", action="store_true", help="Skip patch generation")
            proposal = p.add_mutually_exclusive_group()
            proposal.add_argument(
                "--append-test",
                type=Path,
                help="Verify one new node:test case in the selected file, reusing its helpers",
            )
            proposal.add_argument(
                "--extra-test",
                type=Path,
                help="Check a proposed new test file on survivors and export a verified patch",
            )
        p.add_argument(
            "--ci", action="store_true", help="Exit 1 for review, 2 for incomplete or blocked"
        )
        p.add_argument(
            "-o", "--out", type=Path, help="Fresh report folder, default lens-runs/<time>"
        )
        p.add_argument("--open", action="store_true", help="Open the local HTML report")
        p.add_argument("--json", action="store_true")
    ev = sub.add_parser(
        "evidence", help="Inspect local Codex pytest summaries for this checkout (read-only)"
    )
    ev.add_argument("repo", type=Path, nargs="?", default=Path("."))
    ev.add_argument("--count", type=int, default=6)
    ev.add_argument("--json", action="store_true")
    hist = sub.add_parser(
        "history", help="List recent code changes and accompanying tests without executing them"
    )
    hist.add_argument("repo", type=Path, nargs="?", default=Path("."))
    hist.add_argument("--count", type=int, default=12)
    hist.add_argument("--json", action="store_true")
    ins = sub.add_parser("install-skill", help="Install the bundled Codex or Claude Code skill")
    ins.add_argument("--claude", action="store_true")
    ins.add_argument("--force", action="store_true", help="Replace an existing SKILL.md")


def install(claude: bool, force: bool) -> int:
    key, folder = ("CLAUDE_CONFIG_DIR", ".claude") if claude else ("CODEX_HOME", ".codex")
    dest = Path(os.getenv(key) or Path.home() / folder) / "skills" / "model-lens" / "SKILL.md"
    content = Path(__file__).with_name("SKILL.md").read_bytes()
    if dest.is_symlink() or dest.parent.is_symlink():
        raise ValueError("Cannot install through a symlink")
    if dest.exists() and dest.read_bytes() != content and not force:
        raise ValueError(f"Review existing skill at {dest} before using --force")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    print(
        f"Installed {dest}. Start a new session and invoke "
        + ("/model-lens" if claude else "$model-lens")
    )
    return 0


def dispatch(a: argparse.Namespace) -> int:
    if a.command == "install-skill":
        return install(a.claude, a.force)
    if a.command == "evidence":
        from .evidence import recent

        if not 1 <= a.count <= 100:
            raise ValueError("Choose 1 to 100 summaries")
        logs = recent(a.repo.resolve(), a.count)
        if a.json:
            print(json.dumps(logs))
        else:
            print("Recorded pytest output only. Run audit for current verification.")
            if not logs:
                print("No matching summaries in this checkout.")
            for log in logs:
                note = "Check failed tests despite shell success" if log["conflict"] else ""
                print(log["time"], "exit", log["exit"], log["summaries"], note)
        return 0
    if a.command == "history":
        if not 1 <= a.count <= 100:
            raise ValueError("Choose 1 to 100 commits")
        items = plan.history(a.repo.resolve(), a.count)
        if a.json:
            print(json.dumps(items))
        else:
            for item in items:
                print(
                    item["commit"][:10],
                    item["subject"],
                    "\n ",
                    item["target"],
                    "·",
                    item["tests"] or "no test file changed",
                )
            if not items:
                print("No eligible history. Audit an uncommitted file using --file.")
        return 0
    now = datetime.now(UTC)
    out = a.out or Path("lens-runs") / now.strftime("audit-%Y%m%dT%H%M%S-%fZ")
    if out.exists() or out.is_symlink():
        raise ValueError("Choose a new report folder")
    if a.command == "confirm":
        return confirm.dispatch(a, out, now.strftime("%d %b %Y %H:%M UTC"))
    targets: dict[str, set[int] | None]
    use_node = False
    if a.command == "try":
        data = EXAMPLE
        label, project, targets, selected = (
            "Built-in example",
            "Refunds",
            {"orders.py": None},
            ["test_orders.py"],
        )
        limit, seconds, timeout, python, patches, extra = 2, 60, 30, sys.executable, 1, None
        if a.engine == "node":
            use_node = True
            python = node.executable(a.node)
            data = TYPESCRIPT_EXAMPLE
            project, targets, selected = (
                "Qualifying score",
                {"qualify.mts": None},
                ["qualify.test.mts"],
            )
    else:
        limit = a.limit if a.limit is not None else (25 if a.deep else 5)
        seconds = a.seconds if a.seconds is not None else (600 if a.deep else 90)
        timeout = a.timeout
        patches = 0 if a.no_patches else (3 if a.deep else 1)
        extra = a.extra_test
        if not 1 <= limit <= 500 or not 1 <= timeout <= 3600 or not 1 <= seconds <= 7200:
            raise ValueError("Use 1-500 changes, 1-3600 seconds per run and 1-7200 seconds total")
        root = a.repo.resolve()
        data = plan.files(root)
        project = root.name
        label, targets = plan.scope(root, data, a.base, a.focus)
        kinds = {"node" if path.endswith(plan.JS) else "python" for path in targets}
        if not a.engine and len(kinds) > 1:
            available = {
                "node" if p.endswith(plan.JS) else "python"
                for p in data
                if plan.test_file(p) and (p.endswith(".py") or b"node:test" in data[p])
            }
            if len(available) == 1:
                kinds = available
        if not a.engine and len(kinds) > 1:
            raise ValueError(
                "Mixed project. Use --engine node or --engine python or select a file."
            )
        use_node = a.engine == "node" or (not a.engine and "node" in kinds)
        targets = {p: v for p, v in targets.items() if p.endswith(plan.JS) == use_node}
        if use_node:
            python = node.executable(a.node)
            changed = set()
            if plan.git(root, "rev-list", "--all", "-1").strip():
                ref = plan.git(
                    root,
                    "rev-parse",
                    "--verify",
                    "--end-of-options",
                    (a.base or "HEAD") + "^{commit}",
                ).strip()
                changed = set(
                    plan.git(
                        root,
                        "diff",
                        "--no-ext-diff",
                        "--name-only",
                        "-z",
                        ref,
                        "--",
                        *plan.PATTERNS,
                    ).split("\0")
                )
                changed.update(
                    plan.git(
                        root,
                        "ls-files",
                        "--others",
                        "--exclude-standard",
                        "-z",
                        "--",
                        *plan.PATTERNS,
                    ).split("\0")
                )
            selected = javascript.tests(data, set(targets), a.test or [], changed)
        else:
            python = interpreter(root, a.python)
            selected = plan.tests(data, set(targets), a.test or [])
    options = []
    errors = []
    for path, lines in targets.items():
        try:
            options.extend(
                (javascript.changes if use_node else plan.changes)(path, data[path], lines)
            )
        except (UnicodeError, SyntaxError) as exc:
            errors.append(f"{path}: {type(exc).__name__}")
    if errors:
        raise ValueError("Could not parse source: " + ", ".join(errors))
    options.sort(key=lambda c: c.priority)
    if not options:
        raise ValueError(
            "No supported expressions here. Use --file with a production file or use history to choose a target."
        )
    if not selected:
        raise ValueError("Could not match tests. Select a test file with --test.")
    if extra and (
        not patches
        or not plan.test_file(extra.name)
        or proposal_path(data, selected, extra.name).casefold() in {p.casefold() for p in data}
        or extra.name.endswith(plan.JS) != use_node
        or not extra.stem.replace(".", "_").replace("-", "_").isidentifier()
    ):
        raise ValueError("Use a new test_*.py or *.test.js/ts file with patch generation enabled")
    append = getattr(a, "append_test", None)
    if append and (
        not use_node or len(selected) != 1 or not patches or not append.name.endswith(plan.JS)
    ):
        raise ValueError(
            "--append-test requires a JS or TS snippet, one Node test file and patch generation"
        )
    r: dict[str, Any] = {
        "project": project,
        "runner": "node:test" if use_node else "pytest",
        "scope": label,
        "created": now.strftime("%d %b %Y %H:%M UTC"),
        "snapshot": plan.fingerprint(data),
        "targets": list(targets),
        "tests": selected,
        "candidates": len(options),
        "status": "plan",
        "preview": [{"file": c.file, "line": c.line, "reason": c.reason} for c in options[:limit]],
    }
    if a.command == "audit" and a.plan:
        if a.json:
            print(json.dumps(r))
        else:
            print(label, "·", len(options), "candidates · no execution")
            print("Node" if use_node else "Python", python, "\nTests", ", ".join(selected))
            for c in options[:limit]:
                print(f"{c.file}:{c.line}  {c.reason}")
        return 0
    if not a.json:
        print(
            f"{project} · {label}\nRunning {', '.join(selected)} in temporary copies (up to {seconds}s)…",
            flush=True,
        )
    candidate = (
        (extra.name, extra.read_text(encoding="utf8").rstrip("\n").encode() + b"\n")
        if extra
        else None
    )
    if use_node:
        result, artifacts = node.audit(
            data,
            python,
            options,
            selected,
            limit,
            timeout,
            seconds,
            patches,
            candidate,
            append.read_text(encoding="utf8").strip().encode() + b"\n" if append else None,
        )
    else:
        result, artifacts = audit(
            data,
            python,
            options,
            selected,
            limit,
            timeout,
            seconds,
            patches,
            candidate,
        )
    r.update(result)
    r["report"] = str((out / "report.html").absolute())
    write(out, r, artifacts)
    if a.json:
        print(json.dumps(r))
    else:
        print(
            f"{TITLES[r['status']]} · {r['passed']} passed at baseline · {len(r['skipped'])} skipped · {r['runs']} runs"
        )
        if "error" in r:
            print(r["error"], *r["failed"][:4])
        for finding in r["findings"]:
            print(
                f"{LABELS[finding['status']]}  {finding['file']}:{finding['line']}  {finding['reason']}  {finding.get('patch', finding.get('error', ''))}"
            )
        print(f"{len(r['findings'])}/{len(options)} tried · {r.get('unreached', '?')} unreached")
        print(r["report"])
    if a.open:
        webbrowser.open((out / "report.html").absolute().as_uri())
    if r["status"] == "blocked" or (a.ci and r["status"] == "incomplete"):
        return 2
    return int(a.ci and r["status"] == "review")
