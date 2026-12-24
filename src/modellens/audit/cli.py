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

from . import plan
from .report import LABELS, TITLES, write
from .run import audit, interpreter, proposal_path

EXAMPLE = {
    "orders.py": b'def receipt(event):\n    return dict(units=event.get("units"), refunded=event.get("refunded"))\n',
    "test_orders.py": b'from orders import receipt\n\n\ndef test_refund():\n    actual = receipt({"units": 4, "refunded": 2})\n    assert actual["units"] == 4\n',
}


def register(sub: argparse._SubParsersAction[Any]) -> None:
    for cmd, desc in (
        ("audit", "Challenge a trusted Python checkout with isolated pytest runs"),
        ("try", "Run a tiny example with a real test gap"),
    ):
        p = sub.add_parser(
            cmd,
            help=desc,
            description=desc + ". Trusted code only. Temporary copies are not a security sandbox.",
        )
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
                help="Select a pytest file or node, repeatable",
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
            p.add_argument(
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
        "history", help="List recent Python changes and accompanying tests without executing them"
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
    targets: dict[str, set[int] | None]
    if a.command == "try":
        data = EXAMPLE
        label, project, targets, selected = (
            "Built-in example",
            "Refunds",
            {"orders.py": None},
            ["test_orders.py"],
        )
        limit, seconds, timeout, python, patches, extra = 2, 60, 30, sys.executable, 1, None
    else:
        limit = a.limit if a.limit is not None else (25 if a.deep else 5)
        seconds = a.seconds if a.seconds is not None else (600 if a.deep else 90)
        timeout = a.timeout
        patches = 0 if a.no_patches else (3 if a.deep else 1)
        extra = a.extra_test
        if not 1 <= limit <= 500 or not 1 <= timeout <= 3600 or not 1 <= seconds <= 7200:
            raise ValueError("Use 1-500 changes, 1-3600 seconds per run and 1-7200 seconds total")
        root = a.repo.resolve()
        python = interpreter(root, a.python)
        data = plan.files(root)
        project = root.name
        label, targets = plan.scope(root, data, a.base, a.focus)
        selected = plan.tests(data, set(targets), a.test or [])
    options = []
    errors = []
    for path, lines in targets.items():
        try:
            options.extend(plan.changes(path, data[path], lines))
        except (UnicodeError, SyntaxError) as exc:
            errors.append(f"{path}: {type(exc).__name__}")
    if errors:
        raise ValueError("Could not read Python source: " + ", ".join(errors))
    options.sort(key=lambda c: c.priority)
    if not options:
        raise ValueError(
            "No supported Python expressions here. Try --file path/to/module.py or use history to choose a target."
        )
    if not selected:
        raise ValueError("Could not match pytest files. Choose --test tests/test_example.py")
    if extra and (
        not patches
        or not plan.test_file(extra.name)
        or proposal_path(data, selected, extra.name).casefold() in {p.casefold() for p in data}
        or not extra.stem.isidentifier()
    ):
        raise ValueError("Use a new test_*.py file with patch generation enabled")
    r: dict[str, Any] = {
        "project": project,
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
            print("Python", python, "\nTests", ", ".join(selected))
            for c in options[:limit]:
                print(f"{c.file}:{c.line}  {c.reason}")
        return 0
    if not a.json:
        print(
            f"{project} · {label}\nRunning {', '.join(selected)} in temporary copies (up to {seconds}s)…",
            flush=True,
        )
    result, artifacts = audit(
        data,
        python,
        options,
        selected,
        limit,
        timeout,
        seconds,
        patches,
        (extra.name, extra.read_text(encoding="utf8").rstrip("\n").encode() + b"\n")
        if extra
        else None,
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
