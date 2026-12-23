"""Thin CLI for a local repository and verified offline evidence."""

from __future__ import annotations

import argparse
import json
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..serde import canonical, digest
from .contract import Design
from .demo import benchmark_demo, replay
from .execute import plan, run
from .grading import calibrate, runtime
from .guidance import variants
from .repository import config, import_git, initialise, inspect, instructions, load, suggestions
from .runners import Provider
from .storage import compare, export, save, verify


def register(p: argparse.ArgumentParser) -> None:
    subs = p.add_subparsers(dest="action", required=True)
    from .benchmark import register as register_benchmark

    register_benchmark(
        subs.add_parser("benchmark", help="Compare reasoning levels or rank repository history")
    )
    subs.add_parser(
        "doctor", help="Probe installed providers and authentication without model calls"
    ).add_argument("--json", action="store_true")
    for cmd, help_text in {
        "demo": "Replay Parcel Desk offline; no agent, execution or credentials",
        "init": "Create an editable TOML with a frozen guidance revision",
        "inspect": "Inventory tracked guidance at HEAD, offline",
        "import-git": "Draft tasks from a SHA or START..END (up to 20)",
        "suggest": "Preview conservative overlays without running code",
        "rewrite": "Ask a live provider for one optional sentence, for review",
        "plan": "Validate reviewed tasks and show maximum exposure",
        "calibrate": "Test base failure and known fix twice",
        "run": "Select on tuning tasks then confirm once",
        "rerun": "Diagnose one previous attempt on a clean base",
        "replay": "Recompute a saved agent decision offline",
        "compare": "Pair held-out results across compatible model upgrades",
        "export": "Check hashes and export a unified guidance patch",
    }.items():
        s = subs.add_parser(cmd, help=help_text, description=help_text)
        s.add_argument("--json", action="store_true", help="Machine-readable output")
        if cmd in {"init", "inspect"}:
            s.add_argument("repo", type=Path, nargs="?", default=Path("."))
        elif cmd not in {"replay", "demo", "compare"}:
            s.add_argument("--repo", type=Path, default=Path("."), help="Source checkout root")
        if cmd == "inspect":
            s.add_argument(
                "--local", action="append", default=[], help="Include this local instruction path"
            )
        if cmd in {"calibrate", "run", "plan", "suggest", "rewrite"}:
            s.add_argument("config", type=Path)
        if cmd in {"replay", "export", "rerun", "rewrite"}:
            s.add_argument("bundle", type=Path)
        if cmd == "compare":
            s.add_argument("before", type=Path)
            s.add_argument("after", type=Path)
        if cmd in ("rerun", "compare", "rewrite"):
            s.add_argument("--profile", required=True)
        if cmd == "import-git":
            s.add_argument("--commit", required=True)
            s.add_argument("--parent")
        if cmd in {"demo", "run", "rerun", "replay", "export", "init", "import-git"}:
            s.add_argument(
                "-o", "--out", type=Path, required=cmd == "export", help="Fresh destination"
            )
        if cmd == "export":
            s.add_argument("--patch", action="store_true", required=True)
            s.add_argument("--experimental", metavar="PROFILE")
        if cmd == "demo":
            s.add_argument(
                "--benchmark",
                action="store_true",
                help="Explore synthetic reasoning-effort profiles",
            )
            s.add_argument("--positive", action="store_true", help="Test duplicate removal instead")
        if cmd == "rerun":
            s.add_argument("--task", required=True)
        if cmd in {"run", "rerun", "calibrate", "plan"}:
            s.add_argument(
                "--trusted-local",
                action="store_true",
                help="Use host instead of Docker. Only trusted code",
            )
        if cmd in {"run", "rerun", "calibrate"}:
            s.add_argument("--allow-exec", action="store_true", help="Permit code execution")
        if cmd in {"run", "rerun", "rewrite"}:
            s.add_argument(
                "--allow-live",
                action="store_true",
                help="Permit provider calls and possible charges",
            )
        if cmd in {"run", "rerun"}:
            s.add_argument(
                "--max-attempts",
                type=int,
                default=24,
                help="Hard invocation limit including retries (24)",
            )
            s.add_argument("--resume", action="store_true")
            s.add_argument(
                "--reconcile",
                action="store_true",
                help="Count interrupted call as failed without retry",
            )
            s.add_argument("--private", action="store_true", help="Include private source diffs")
        if cmd in {"run", "demo", "rerun", "replay"}:
            s.add_argument("--ci", action="store_true", help="0 recommended, 1 blocked, 2 invalid")
            s.add_argument("--open", action="store_true", help="Open the offline report")


def rewrite(args: argparse.Namespace) -> dict[str, Any]:
    if not args.allow_live:
        raise ValueError("rewrite requires --allow-live")
    c = config(args.config)
    e, decision = verify(args.bundle)
    p = next((p for p in c.profiles if p.name == args.profile), None)
    if (
        c.provider == "fixture"
        or c != e.design.config
        or not p
        or not p.path
        or len(p.lines) != 1
        or not decision.tune
    ):
        raise ValueError("select a matching single optional line and tuning evidence")
    base = instructions(args.repo, c.guidance, c.provider)
    variants(c, base)
    line = base[p.path].splitlines()[p.lines[0] - 1]
    if not line.startswith("Optional: "):
        raise ValueError("only rewrite marked optional guidance")
    # Deliberately no free text, groups or case data from the evidence.
    prompt = (
        "Return only one shorter simple preference beginning Prefer or Consider and ending with a full stop. "
        + canonical(
            {"line": line, "tuning_rates": {n: s.metrics.rate for n, s in decision.tune.items()}}
        )
    )
    try:
        provider = (
            Provider(c.provider, e.design.variants, subscription=True)
            if c.auth == "subscription"
            else Provider(c.provider, e.design.variants)
        )
        message, usage = provider.call(prompt, c.model, c.effort, c.seconds)
    except (TypeError, AttributeError, KeyError, ValueError) as exc:
        raise ValueError("provider rewrite unavailable") from exc
    if not isinstance(message, str) or len(message.strip()) >= len(line.removeprefix("Optional: ")):
        raise ValueError("expected one shorter sentence")
    if c.max_tokens and (
        usage.input is None or usage.output is None or usage.input + usage.output > c.max_tokens
    ):
        raise ValueError("rewrite token limit exceeded or unknown")
    replacement = p.model_copy(update={"replace": message.strip()})
    vs, _ = variants(c.model_copy(update={"profiles": [replacement]}), base)
    return {
        "experimental": replacement.model_dump(exclude_none=True),
        "diff": vs[-1].patch,
        "usage": usage.model_dump(),
        "invocations": 1,
    }


def dispatch(a: argparse.Namespace) -> int:
    def emit(obj: object) -> int:
        print(canonical(obj) if a.json else json.dumps(obj, ensure_ascii=False, indent=2))
        return 0

    cmd = a.action
    if cmd == "doctor":
        from .capabilities import doctor

        return emit(doctor())
    if cmd == "benchmark":
        from .benchmark import benchmark

        return benchmark(a)
    if cmd == "init":
        out = a.out or a.repo / ".model-lens"
        initialise(a.repo, out)
        return emit(
            {
                "config": str(out / "experiment.toml"),
                "next": "Import fixes and review the JSONL drafts.",
            }
        )
    if cmd == "inspect":
        return emit(inspect(a.repo, a.local))
    if cmd == "import-git":
        return emit(
            {
                "review_required": import_git(
                    a.repo, a.commit, a.out or a.repo / ".model-lens/tasks", a.parent
                )
            }
        )
    if cmd == "suggest":
        return emit(
            suggestions(config(a.config), a.repo)
            or {
                "next": "No safe edits. Mark a simple Optional: preference or supply a model or effort profile."
            }
        )
    if cmd == "rewrite":
        return emit(rewrite(a))
    if cmd == "export":
        return emit({"patch": export(a.bundle, a.repo, a.out, a.experimental)})
    if cmd == "compare":
        return emit(compare(verify(a.before)[0], verify(a.after)[0], a.profile))
    design: Design
    if cmd in {"plan", "calibrate", "run"}:
        design, _ = load(a.config, a.repo, "trusted" if a.trusted_local else "docker")
        if cmd == "plan":
            from .repository import snapshot

            for task in design.tasks:
                snapshot(a.repo, task)
            return emit(plan(design))
        if cmd == "calibrate":
            if not a.allow_exec:
                raise ValueError("calibration requires --allow-exec")
            results = calibrate(
                design.model_copy(update={"runtime": runtime(design)}),
                a.repo,
                a.config.with_name("calibration.json"),
            )
            emit(results)
            return 2 if set(results.values()) - {"validated", "manual"} else 0
    out = a.out or Path("lens-runs") / datetime.now(UTC).strftime("agent-%Y%m%dT%H%M%S-%fZ")
    if cmd == "demo":
        if a.positive and a.benchmark:
            raise ValueError("choose one demo")
        d = save(benchmark_demo() if a.benchmark else replay(a.positive), out)
    elif cmd == "replay":
        d = save(verify(a.bundle)[0], out)
    else:
        only = None
        receipt = None
        if cmd == "rerun":
            e, _ = verify(a.bundle)
            design = e.design
            only = (a.task, a.profile)
            if not any((row.task, row.profile) == only for row in e.attempts):
                raise ValueError("task and profile not present in the evidence")
        else:
            receipt = a.config.with_name("calibration.json")
        if design.backend == "replay":
            d = save(
                benchmark_demo(only)
                if design.config.experiment == "explore"
                else replay(design.config.profiles[0].lines == [3], only),
                out,
            )
        else:
            d = run(
                design.model_copy(update={"private": a.private}),
                a.repo,
                out,
                allow_exec=a.allow_exec,
                allow_live=a.allow_live,
                trusted_local=a.trusted_local,
                cap=a.max_attempts,
                resume=a.resume,
                reconcile=a.reconcile,
                only=only,
                receipt=receipt,
            )
    emit({"verdict": d.verdict, "reason": d.reason, "report": str(out / "report.html")})
    if a.open:
        webbrowser.open((out / "report.html").resolve().as_uri())
    return d.code if a.ci or d.code == 2 else 0


def saved(a: argparse.Namespace) -> int:
    from ..cli import _emit
    from .report import summary

    e, d = verify(a.bundle)
    if a.command == "share":
        _emit(summary(e, d), a.out)
        return 0
    if a.command == "gate" and a.target:
        raise ValueError("agent gate follows the locked decision only")
    print(
        canonical({"verified": True, "run_id": digest(e), "verdict": d.verdict})
        if a.json
        else f"Verified {digest(e)} · {d.verdict}"
    )
    return d.code if a.command == "gate" else 0
