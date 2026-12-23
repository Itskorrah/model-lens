"""Prepare a small, reviewable effort study without executing repository code."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path
from typing import Any

from ..serde import canonical, read_lines
from .contract import Config, Design, Files, Task
from .execute import plan, run
from .grading import calibrate, runtime
from .guidance import kind, variants
from .repository import git, import_git, instructions, revision, snapshot, tree
from .storage import read

IMAGE = "python@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534"


def discover(root: Path) -> Path:
    for p in (root.resolve(), *root.resolve().parents):
        if (p / ".git").exists():
            return p
    raise ValueError("run inside a Git checkout or specify its root")


def history(root: Path, count: int) -> list[dict[str, Any]]:
    if not 1 <= count <= 50:
        raise ValueError("choose 1 to 50 recent commits")
    result = []
    for line in git(root, "rev-list", "--parents", f"--max-count={count}", "HEAD").splitlines():
        fix, *parents = line.split()
        record: dict[str, Any] = {"fix": fix, "score": 0}
        result.append(record)
        if len(parents) != 1:
            record["quarantine"] = "root or merge (import explicitly with --parent)"
            continue
        base = parents[0]
        record["base"] = base
        try:
            old, new = tree(root, base), tree(root, fix)
            changed = sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p))
            if not 1 <= len(changed) <= 30 or any(
                not 0 <= index.get(p, ("", 0))[1] <= 64000 for p in changed for index in (old, new)
            ):
                raise ValueError("too many files, links or oversized blobs")
            tests = [p for p in changed if "test" in p.lower() and p in new]
            code = [
                p
                for p in changed
                if p not in tests
                and not kind(p)
                and p.endswith((".py", ".rs", ".js", ".ts", ".go", ".java", ".cpp"))
            ]
            deps = [
                p
                for p in (
                    "pyproject.toml",
                    "uv.lock",
                    "requirements.txt",
                    "package.json",
                    "Cargo.toml",
                    "go.mod",
                )
                if p in old
            ]
            context = [
                p
                for p in sorted(old)
                if any(Path(p).parent == Path(x).parent for x in code)
                and p not in changed
                and p.endswith(".py")
            ][:8]
            # Plain object reads avoid user-configured log formatting and signature helpers.
            subject = (
                git(root, "cat-file", "commit", fix).partition("\n\n")[2].partition("\n")[0].lower()
            )
            label = next(
                (
                    k
                    for k in ("regression", "fix", "perf", "refactor", "edge", "feat", "add")
                    if k in subject
                ),
                "change",
            )
            record.update(
                category=label,
                source=code,
                tests=tests,
                context=context,
                dependencies=deps,
                complexity_files=len(changed),
                risk="Check for answers in visible tests, dependencies, guidance and related commits.",
                commands=[["python", "-m", "unittest", p] for p in tests if p.endswith(".py")],
            )
            if not tests or not code or not any(p in old for p in code):
                raise ValueError("need existing code and changed independent tests")
            record.update(
                score=5 + int(len(changed) <= 4) * 2 + int(label != "change"),
                review="Separate regression and target checks. Verify dependencies and intended failure.",
            )
        except (ValueError, OSError) as exc:
            record["quarantine"] = str(exc)
    return sorted(result, key=lambda r: -r["score"])


def settings(root: Path, a: argparse.Namespace) -> str:
    levels = [s.strip().lower().replace("extra high", "xhigh") for s in a.efforts.split(",")]
    if len(levels) < 2 or len(set(levels)) != len(levels):
        raise ValueError("choose at least two distinct efforts")
    for level in levels:
        if level not in ("low", "medium", "high", "xhigh", "max"):
            raise ValueError(
                "Use low, medium, high, xhigh or max. Ultra and Persistent require separate unsupported strategies."
            )
    raw = {
        "version": 1,
        "provider": a.provider,
        "auth": a.auth,
        "mode": a.mode,
        "experiment": "explore",
        "guidance": revision(root, "HEAD"),
        "effort": levels[0],
        "seconds": a.seconds,
        "repeats": a.repeats,
        "image": a.image,
        "objective": "tokens",
    }
    if a.model:
        raw["model"] = a.model
    cfg = Config.model_validate(raw | {"profiles": [{"name": s, "effort": s} for s in levels[1:]]})
    return "".join(f"{k} = {json.dumps(v)}\n" for k, v in raw.items()) + "".join(
        f'\n[[profiles]]\nname = "{p.name}"\neffort = "{p.effort}"\n' for p in cfg.profiles
    )


def prepare(root: Path, c: Config, folder: Path) -> tuple[Design, dict[str, Files]]:
    tasks: list[Task] = []
    for path in sorted(folder.glob("*.jsonl")):
        read(path, 1_000_000)
        tasks.extend(Task.model_validate(t) for t in read_lines(path))
    if not tasks:
        raise ValueError("no tasks. Start with --history 20 --plan --prepare and review drafts")
    if any(not task.reviewed for task in tasks):
        raise ValueError(
            "unreviewed drafts. Set acceptance criteria, split, family, commands and reviewed=true"
        )
    vs, materials = variants(c, instructions(root, c.guidance, c.provider))
    d = Design(
        config=c,
        tasks=tasks,
        variants=vs,
        backend="docker",
        runtime="pending",
        adapter="pending",
        calibration="0" * 64,
    )
    for task in tasks:
        snapshot(root, task)
    return d, materials


def register(p: argparse.ArgumentParser) -> None:
    p.add_argument("repo", type=Path, nargs="?", default=Path("."))
    p.add_argument("--provider", choices=["codex", "claude", "fixture"], default="codex")
    p.add_argument("--auth", choices=["api", "subscription"], default="api")
    p.add_argument("--mode", choices=["native", "structured"], default="native")
    p.add_argument("--model", help="Exact provider ID. Omit to request the CLI default")
    p.add_argument(
        "--efforts",
        default="high,xhigh",
        help="Comma-separated levels, baseline first (low, medium, high, xhigh, max)",
    )
    p.add_argument(
        "--seconds",
        type=int,
        default=120,
        help="Per agent invocation timeout, excluding grading and setup",
    )
    p.add_argument(
        "--tasks", type=Path, help="Directory of reviewed JSONL tasks (default .model-lens/tasks)"
    )
    p.add_argument("--history", type=int, help="Rank recent commits without sending source")
    p.add_argument("--image", default=IMAGE)
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument(
        "--max-attempts",
        type=int,
        default=20,
        help="Maximum CLI invocations, not a cap on internal requests or billing",
    )
    p.add_argument("-o", "--out", type=Path, default=Path("lens-runs/benchmark"))
    for name in (
        "allow-exec",
        "allow-live",
        "resume",
        "reconcile",
        "private",
        "open",
        "plan",
        "prepare",
        "json",
        "ci",
    ):
        p.add_argument(
            "--" + name,
            action="store_true",
            help={
                "plan": "Inspect only. No model, grading or repository execution",
                "prepare": "Write editable benchmark.toml and eligible drafts, then stop",
                "allow-exec": "Run calibration, terminal and grading in local Linux Docker",
                "allow-live": "Send reviewed material to provider and consume allowance or incur charges",
                "resume": "Continue the identical interrupted benchmark",
                "reconcile": "Record interrupted invocation as failed without retry after checking billing",
                "private": "Include bounded source diffs in local evidence",
                "open": "Open completed HTML report",
                "json": "Machine-readable result without progress lines",
                "ci": "Exploration blocks adoption (1), invalid setup or evidence returns 2",
            }[name],
        )


def benchmark(a: argparse.Namespace) -> int:
    import tomllib

    root = discover(a.repo)
    folder = a.tasks or root / ".model-lens" / "tasks"
    if not 1 <= a.max_attempts <= 10000:
        raise ValueError("choose between 1 and 10000 invocations")
    if a.history is not None and not 1 <= a.history <= 50:
        raise ValueError("choose 1 to 50 recent commits")
    raw = settings(root, a)
    cfg = Config.model_validate(tomllib.loads(raw))

    def emit(data: object) -> None:
        print(canonical(data) if a.json else json.dumps(data, indent=2, ensure_ascii=False))

    if a.prepare:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.parent.name == ".model-lens" and not (folder.parent / ".gitignore").exists():
            with (folder.parent / ".gitignore").open("x", encoding="utf-8") as f:
                f.write("*\n")
        with (folder.parent / "benchmark.toml").open("x", encoding="utf-8") as output:
            output.write(raw)
    if a.history is not None:
        ranked = history(root, a.history)
        if a.prepare:
            for item in ranked:
                if item["score"]:
                    try:
                        item["draft"] = import_git(root, item["fix"], folder)
                    except (ValueError, OSError):
                        item["quarantine"] = "cannot project safely or draft already exists"
        emit(
            {
                "candidates": ranked,
                "rubric": "5 for code and tests, +2 for up to four files, +1 for a recognised subject. Review required.",
                "max_invocations_after_review": min(
                    a.max_attempts,
                    sum(bool(x["score"]) for x in ranked) * (1 + len(cfg.profiles)) * cfg.repeats,
                ),
                "config": raw,
                "next": "Review tasks, author acceptance criteria and protected checks. Re-plan without --history.",
            }
        )
        return 0
    d, _ = prepare(root, cfg, folder)
    forecast = plan(d)
    if a.plan or a.prepare or not a.allow_exec:
        emit(
            forecast
            | {
                "cap": a.max_attempts,
                "within_cap": forecast["max_invocations"] <= a.max_attempts,
                "tasks": [
                    {
                        "id": t.id,
                        "visible": t.files,
                        "editable": t.edit,
                        "grade": [t.target.argv, t.regression.argv],
                        "timeout": t.timeout,
                    }
                    for t in d.tasks
                ],
                "image": cfg.image,
                "next": "Review exposure and commands. Execution requires --allow-exec and live calls require --allow-live.",
            }
        )
        return 0
    if cfg.provider != "fixture" and not a.allow_live:
        raise ValueError("live benchmark requires --allow-live")
    if forecast["max_invocations"] > a.max_attempts:
        raise ValueError("attempt cap below planned matrix. Reduce tasks, efforts or repeats")
    if a.out.exists():
        raise ValueError("choose a fresh output folder")
    receipt = folder.parent / "benchmark-calibration.json"
    if not a.resume:
        outcomes = calibrate(d.model_copy(update={"runtime": runtime(d)}), root, receipt)
        if set(outcomes.values()) - {"validated", "manual"}:
            emit({"quarantine": outcomes})
            return 2
    decision = run(
        d.model_copy(update={"private": a.private}),
        root,
        a.out,
        receipt=receipt,
        allow_exec=True,
        allow_live=a.allow_live,
        cap=a.max_attempts,
        resume=a.resume,
        reconcile=a.reconcile,
        progress=None if a.json else lambda s: print(s, file=sys.stderr),
    )
    report = a.out / "report.html"
    emit({"report": str(report), "verdict": decision.verdict, "reason": decision.reason})
    if a.open:
        webbrowser.open(report.resolve().as_uri())
    return decision.code if a.ci or decision.code == 2 else 0
