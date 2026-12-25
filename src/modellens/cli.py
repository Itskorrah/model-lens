"""The command line intentionally does not require a daemon or account."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .adapters import ChatConfig, load_experiment
from .analysis import matrix
from .bundle import load_bundle, write_bundle
from .demo import demo
from .engine import compare, evaluate
from .models import Run
from .monitor import monitor, write_history
from .optimize import Report, apply_rule, target_name
from .render import _num, markdown
from .serde import canonical
from .starter import init


def _output(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "-o", "--out", type=Path, help="New output directory (default: lens-runs/<timestamp>)"
    )
    p.add_argument(
        "--open", action="store_true", help="Open the offline report in the default browser"
    )
    p.add_argument("--ci", action="store_true", help="Exit 1 if the decision is blocked")
    p.add_argument("--json", action="store_true", help="Print machine-readable output")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="model-lens",
        description="Find regressions your Python, JavaScript and TypeScript tests miss. Start with model-lens try or audit . --plan.",
    )
    p.add_argument("--version", action="version", version=f"Model Lens {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")
    from .agent.cli import register
    from .audit.cli import register as audit_commands

    audit_commands(sub)

    register(
        sub.add_parser("agent", help="Test coding agent settings and instructions on Git tasks")
    )
    _output(sub.add_parser("demo", help="Run a local coding workflow benchmark"))
    create = sub.add_parser("init", help="Create an editable replay experiment")
    create.add_argument("directory", nargs="?", type=Path, default=Path("lens-example"))
    for cmd, help_text in (
        ("check", "Validate a TOML experiment without executing systems"),
        ("run", "Evaluate a TOML experiment"),
    ):
        parser = sub.add_parser(cmd, help=help_text)
        parser.add_argument("config", nargs="?", type=Path, default=Path("suite.toml"))
        if cmd == "run":
            _output(parser)
            parser.add_argument("--target", help="System to gate instead of the default decision")
            parser.add_argument(
                "--allow-code", action="store_true", help="Execute trusted Python adapter files"
            )
            parser.add_argument(
                "--allow-chat",
                action="append",
                default=[],
                metavar="ENDPOINT",
                help="Permit requests to this full URL, repeat for other endpoints. May incur charges.",
            )
            parser.add_argument(
                "--key-env", metavar="NAME", help="API key variable name for a single endpoint"
            )
            parser.add_argument(
                "--jobs", type=int, default=1, help="Concurrent requests (default: 1)"
            )
    diff = sub.add_parser("compare", help="Pair a system across matching evidence folders")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff.add_argument("--system", required=True)
    diff.add_argument("--candidate", help="Name of the system in the second run if renamed")
    _output(diff)
    track = sub.add_parser(
        "monitor", help="Check labelled windows for quality and distribution shifts"
    )
    track.add_argument(
        "windows", type=Path, nargs="+", help="Folders in time order, reference first"
    )
    track.add_argument("--system", required=True)
    track.add_argument(
        "--max-drop", type=float, default=0.05, help="Maximum pass rate drop (fraction)"
    )
    track.add_argument(
        "--max-shift", type=float, default=0.20, help="Maximum total variation distance"
    )
    _output(track)
    for cmd, help_text in (
        ("gate", "Check a saved decision, exiting 1 on failure"),
        ("verify", "Verify checksums and recompute decisions"),
        ("share", "Export aggregate Markdown without payloads or names"),
        ("route", "Inspect a verified policy for a new request"),
        ("focus", "Export failing or regressed cases as reusable JSONL"),
    ):
        parser = sub.add_parser(cmd, help=help_text)
        parser.add_argument("bundle", type=Path)
        if cmd in {"gate", "focus"}:
            parser.add_argument(
                "--target", help="System to inspect (default: selected policy or sole candidate)"
            )
        if cmd in {"gate", "verify"}:
            parser.add_argument("--json", action="store_true")
        if cmd == "route":
            parser.add_argument("features", nargs="*", metavar="KEY=VALUE")
        if cmd in {"share", "focus"}:
            parser.add_argument("-o", "--out", type=Path, help="New file (default: stdout)")
        if cmd == "focus":
            parser.add_argument(
                "--regressions", action="store_true", help="Only cases previously passing"
            )
    return p


def _destination(args: argparse.Namespace) -> Path:
    path = args.out or Path("lens-runs") / datetime.now(UTC).strftime("%Y%m%dT%H%M%S-%fZ")
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"choose a new output directory: {path}")
    return Path(path)


def _decision(run: Run, report: Report, requested: str | None) -> dict[str, Any]:
    if requested in (None, "selected") and report.search and not report.policy:
        return {"target": "selected", "accepted": False, "failed": ["no eligible tuning policy"]}
    target = target_name(run, report, requested)
    value = report.assessments[target]
    return {
        "target": target,
        "accepted": value.accepted,
        "failed": [g.name for g in value.gates if not g.passed],
    }


def _describe(decision: dict[str, Any]) -> str:
    gates = ", ".join(decision["failed"])
    return (
        ("PASS" if decision["accepted"] else "BLOCK")
        + "  "
        + str(decision["target"])
        + ("  /  " + gates if gates else "")
    )


def _summary(run: Run, report: Report, path: Path, decision: dict[str, Any] | None) -> None:
    print(f"\nModel Lens  /  {run.suite.name}     {report.run_id[:10]}")
    width = max(len(name) for name in [*report.assessments, "System"])
    columns = {
        "steps": "Steps",
        "tokens": "Tokens",
        "p95_ms": "p95 ms",
        "cost_usd": "USD",
        "review_rate": "Review",
        "operating_usd": "Op. USD",
    }
    if run.suite.objective == "latency_ms":
        columns["latency_ms"] = "Mean ms"
    used = {
        key: title
        for key, title in columns.items()
        if any(r.metrics.resources[key] is not None for r in report.assessments.values())
    }
    headings = "".join(f"  {title:>9}" for title in used.values())
    print(f"\n{'System':<{width}}   {'Passed':>9}  {'Delta':>9}  {'Lost':>5}{headings}   Gate")
    for name, result in report.assessments.items():
        m, d = result.metrics, result.paired
        values = m.resources
        passed = f"{m.passed}/{m.cases}"
        resources = ""
        for key in used:
            value = values[key]
            display = (
                f"{value:.1%}"
                if key == "review_rate" and value is not None
                else _num(value, 6 if key.endswith("usd") else 3)
            )
            resources += f"  {display:>9}"
        print(
            f"{name:<{width}}   {passed:>9}  {100 * d.delta:>+6.2f} pp  {d.regressions:>5}{resources}   "
            f"{'pass' if result.accepted else 'block'}"
        )
        if m.errors:
            print(f"  {m.errors} execution errors (inspect run.json for codes)")
    if report.search:
        print(
            f"\n{report.search.considered} policies on {report.search.cases} tuning cases. Objective: {run.suite.objective}."
        )
    if report.policy:
        print(f"Selected: {report.policy.rule.label} ({report.policy.status})")
        if report.policy.rule.feature:
            print("Estimate from recorded outcomes. Recheck the bound route on fresh cases.")
    if decision:
        print("\n" + _describe(decision))
    print(f"\nOffline report  {(path / 'report.html').resolve()}")
    print("Contains case data. Use 'model-lens share' for an aggregate summary.")


def _finish(args: argparse.Namespace, run: Run, path: Path) -> int:
    report = write_bundle(run, path)
    target = getattr(args, "target", None)
    decision = None
    if target or report.search or len(run.systems) <= 2:
        decision = _decision(run, report, target)
    elif args.ci:
        raise ValueError("multiple alternatives: provide --target")
    if args.json:
        print(canonical({"out": str(path), "decision": decision, "summary": report.model_dump()}))
    else:
        _summary(run, report, path, decision)
    if args.open:
        webbrowser.open((path / "report.html").resolve().as_uri())
    return int(bool(args.ci and decision and not decision["accepted"]))


def _emit(output: str, path: Path | None) -> None:
    if path is None:
        sys.stdout.write(output)
    else:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output)


def _dispatch(args: argparse.Namespace) -> int:
    command = args.command
    if command in {"audit", "try", "install-skill", "history", "evidence", "confirm"}:
        from .audit.cli import dispatch as audit_dispatch

        return audit_dispatch(args)
    if command == "agent":
        from .agent.cli import dispatch

        return dispatch(args)
    if command in ("verify", "share", "gate") and (args.bundle / "agent.json").exists():
        from .agent.cli import saved

        return saved(args)
    if command == "init":
        init(args.directory)
        print(f'Next: model-lens run "{args.directory / "suite.toml"}" --open')
        return 0
    if command == "demo":
        out = _destination(args)
        return _finish(args, demo(), out)
    if command == "check":
        spec = load_experiment(args.config, check_only=True)
        calls = len(spec.cases) * spec.suite.repeats
        print(
            f"Valid: {len(spec.cases)} cases, {len(spec.config.systems)} systems, {calls} trials per system."
        )
        for adapter in spec.config.systems:
            print(
                f"  {adapter.name}  /  {adapter.kind}"
                + (
                    f"  /  {calls} requests to {adapter.endpoint}"
                    if isinstance(adapter, ChatConfig)
                    else ""
                )
            )
        return 0
    if command == "run":
        out = _destination(args)
        key = None
        if args.key_env:
            key = os.environ.get(args.key_env)
            if not key:
                raise ValueError("specified API key variable is empty or missing")
        prepared = load_experiment(
            args.config, allow_code=args.allow_code, allow_chat=args.allow_chat, api_key=key
        )
        tune = any(c.split == "tune" for c in prepared.cases)
        valid = {s.name for s in prepared.systems} | ({"selected"} if tune else set())
        if args.target and args.target not in valid:
            raise ValueError("unknown target")
        if not tune and args.ci and not args.target and len(prepared.systems) > 2:
            raise ValueError("multiple alternatives: provide --target")
        run = evaluate(prepared.suite, prepared.cases, prepared.systems, jobs=args.jobs)
        return _finish(args, run, out)
    if command == "compare":
        out = _destination(args)
        run = compare(
            load_bundle(args.before)[0], load_bundle(args.after)[0], args.system, args.candidate
        )
        return _finish(args, run, out)
    if command == "monitor":
        out = _destination(args)
        history = monitor(
            [load_bundle(path)[0] for path in args.windows],
            args.system,
            max_drop=args.max_drop,
            max_shift=args.max_shift,
        )
        write_history(history, out)
        latest = history.windows[-1]
        if args.json:
            print(canonical({"out": str(out), "history": history.model_dump()}))
        else:
            print(
                f"{history.system}: {len(history.windows)} windows. Latest pass rate {latest.metrics.rate:.1%} ({latest.pass_delta * 100:+.2f} pp)."
            )
            print("\n".join(latest.alerts) or "No alerts in latest window.")
            print((out / "report.html").resolve())
        if args.open:
            webbrowser.open((out / "report.html").resolve().as_uri())
        return int(args.ci and bool(latest.alerts))
    run, report = load_bundle(args.bundle)
    if command == "verify":
        print(
            canonical({"verified": True, "run_id": report.run_id})
            if args.json
            else f"Verified {report.run_id}"
        )
    elif command == "gate":
        decision = _decision(run, report, args.target)
        print(canonical(decision) if args.json else _describe(decision))
        return int(not decision["accepted"])
    elif command == "route":
        if not report.policy:
            raise ValueError("no selected routing policy")
        features = {}
        for pair in args.features:
            k, sep, v = pair.partition("=")
            if not k or not sep or not v or k in features:
                raise ValueError("supply unique KEY=VALUE features")
            features[k] = v
        print(report.policy.route(features))
    elif command == "share":
        _emit(markdown(run, report, aggregate=True), args.out)
    elif command == "focus":
        name = target_name(run, report, args.target)
        data = matrix(run, "test")
        rows = (
            apply_rule(report.policy.rule, data)
            if name == "selected" and report.policy
            else data[name]
        )
        _emit(
            "".join(
                canonical(r.case) + "\n"
                for r, b in zip(rows, data[run.suite.baseline], strict=True)
                if not r.passed and (not args.regressions or b.passed)
            ),
            args.out,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    if argv is None and os.name == "nt":
        # Redirected pipes on Windows can default to a legacy system code page.
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8")
    if not (sys.argv[1:] if argv is None else argv):
        print(f"""Model Lens {__version__}  /  Would your tests catch a regression?

  model-lens try --open          See an actual test improvement in a tiny example
  model-lens audit . --plan      Inspect a Git checkout without executing it
  model-lens audit . --open      Run trusted tests in temporary copies
  model-lens confirm REPORT --all  Recheck fixes against all recognized tests
  model-lens install-skill       Add $model-lens to Codex
  model-lens --help              See all commands including legacy experiments""")
        return 0
    args = _parser().parse_args(argv)
    try:
        return _dispatch(args)
    except (ValueError, OSError, RecursionError, subprocess.TimeoutExpired) as exc:
        print(f"model-lens: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("model-lens: interrupted", file=sys.stderr)
        return 130
