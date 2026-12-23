"""Bounded Git object reads. Never checkout, run filters or copy a repository."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from ..bundle import fresh_directory
from ..serde import canonical, read_lines
from .contract import SECRET, Check, Config, Design, Files, Profile, Task, safe
from .guidance import kind, offers, variants
from .storage import read


def git(root: Path, *args: str) -> str:
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH") if k in os.environ}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
    )
    try:
        p = subprocess.run(
            [
                shutil.which("git") or "git",
                "--no-pager",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "log.showSignature=false",
                "-c",
                "core.hooksPath=" + os.devnull,
                *args,
            ],
            cwd=root,
            env=env,
            capture_output=True,
            timeout=20,
            check=True,
        )
    except subprocess.SubprocessError as exc:
        raise ValueError(
            "Git read failed. Check the repository, revision and local history."
        ) from exc
    if len(p.stdout) > 8_000_000:
        raise ValueError("Git listing too large")
    return p.stdout.decode("utf-8")


def revision(root: Path, ref: str) -> str:
    if not re.fullmatch("HEAD|[a-fA-F0-9]{7,64}", ref):
        raise ValueError("supply a local commit SHA")
    return git(root, "rev-parse", "--verify", ref + "^{commit}").strip()


def tree(root: Path, rev: str) -> dict[str, tuple[str, int]]:
    records = {}
    for entry in git(root, "ls-tree", "-rlz", rev).split("\0")[:-1]:
        data, _, name = entry.partition("\t")
        mode, _, oid, size = data.split()
        if mode == "160000":
            raise ValueError("submodules unsupported")
        records[name] = (oid, int(size) if mode in ("100644", "100755") else -1)
    return records


def blobs(
    root: Path, index: dict[str, tuple[str, int]], names: list[str], limit: int = 256000
) -> Files:
    result = {}
    for name in names:
        oid, size = index.get(safe(name), ("", -1))
        limit -= size
        if not 0 <= size <= 64000 or limit < 0:
            raise ValueError(f"missing, linked or oversized material: {name}")
        body = git(root, "cat-file", "blob", oid)
        if "\0" in body or SECRET.search(body):
            raise ValueError(f"binary or potentially sensitive material: {name}")
        result[name] = body
    return result


def instructions(root: Path, rev: str, provider: str) -> Files:
    index = tree(root, rev)

    def include(path: str) -> bool:
        if kind(path) in ("", "settings"):
            return False
        if provider == "claude":
            return kind(path) == "CLAUDE.md" or "/.claude/skills/" in "/" + path
        return kind(path) != "CLAUDE.md" and "/.claude/" not in "/" + path

    files = blobs(root, index, [p for p in index if include(p)], 64000)
    for p in list(files):
        override = str(PurePosixPath(p).with_name("AGENTS.override.md"))
        if p.endswith("AGENTS.md") and files.get(override, "").strip():
            del files[p]
    return files


def inspect(root: Path, local: list[str]) -> dict[str, Any]:
    rev = revision(root, "HEAD")
    index = tree(root, rev)
    files = blobs(root, index, [p for p in index if kind(p)], 256000)
    for p in local:
        path = root.resolve() / safe(p)
        if not kind(p) or path.resolve() != path:
            raise ValueError("opt in only to regular repository guidance files")
        files[p] = read(path, 64000)
    seen: dict[str, str] = {}
    issues = []
    records = []
    for p, s in sorted(files.items()):
        parent = PurePosixPath(p).parent
        override = str(parent / "AGENTS.override.md")
        active = "scope dependent"
        if kind(p) == "AGENTS.md" and files.get(override, "").strip():
            active = f"shadowed by {override}"
        if kind(p) == "settings":
            active = "inventory only"
        records.append(
            {
                "path": p,
                "kind": kind(p),
                "source": "opt-in" if p in local else rev,
                "bytes": len(s.encode()),
                "scope": str(parent),
                "inferred": active,
            }
        )
        for i, line in enumerate(s.splitlines(), 1):
            loc = f"{p}:{i}"
            key = " ".join(line.lower().split())
            if len(key) < 6:
                continue
            for pattern, label in (
                (r"always|mandatory|every time", "mandatory overhead"),
                (r"ask .*before|wait for|never proceed", "autonomy restriction"),
                (r"research|web search|browse", "research requirement"),
                (r"workaround|legacy|older model|gpt-", "possible model workaround"),
                (r"never|do not|only use", "restrictive scope"),
            ):
                if re.search(pattern, key):
                    issues.append(
                        f"Hypothesis at {loc} — {label}. Check intent before experimenting."
                    )
            if key in seen:
                issues.append(f"duplicate {seen[key]} and {loc}")
            opposite = re.sub(
                r"^(never|always) ", lambda m: "always " if m[1] == "never" else "never ", key
            )
            if opposite != key and opposite in seen:
                issues.append(f"possible conflict {seen[opposite]} and {loc}")
            seen[key] = loc
            for path in re.findall(r"\x60([\w./-]+/[\w.-]+)\x60", line):
                if path not in index and str(parent / path) not in index:
                    issues.append(f"possible stale path at {loc}")
            for command, dependency in (
                ("npm run", "package.json"),
                ("cargo test", "Cargo.toml"),
                ("go test", "go.mod"),
                ("make test", "Makefile"),
            ):
                if (
                    command in key
                    and dependency not in index
                    and str(parent / dependency) not in index
                ):
                    issues.append(f"Possible stale command at {loc} — check for {dependency}")
            if kind(p) == "settings" and "=" in line:
                field = line.split("=", 1)[0].strip()
                if field in (
                    "model",
                    "model_reasoning_effort",
                    "sandbox_mode",
                    "approval_policy",
                    "web_search",
                ):
                    issues.append(f"{field} declared at {loc} (excluded)")
    return {
        "observed": records,
        "findings": issues,
        "inferred": "Codex walks root to working directory. A nonempty override wins within each directory. Skills are conditional.",
        "unknown": "Runtime loading, hidden prompts and actual context use. Global files and credentials excluded.",
    }


def initialise(root: Path, out: Path) -> None:
    rev = revision(root, "HEAD")
    opts = offers(instructions(root, rev, "codex"))
    base = f'''version = 1
guidance = "{rev}"
provider = "codex"
# model = "your-model-id"
# effort = "medium"
# image = "your-prepared-image@sha256:..."
seconds = 120
retries = 0
repeats = 1
objective = "quality"
min_gain = 0.01
seed = 17

[limits]
min_cases = 5
min_pass_rate = 0.9
max_regressions = 0
max_drop = 0.0
min_delta_lower = 0.0

'''
    if opts:
        p = opts[0]
        base += f'[[profiles]]\nname = "{p.name}"\npath = "{p.path}"\nlines = {p.lines}\n'
    else:
        base += """# No safe automatic edit. Set the baseline effort above or supply a different model.
[[profiles]]
name = "lower-effort"
effort = "low"
"""
    with fresh_directory(out) as folder:
        (folder / "experiment.toml").write_text(base, encoding="utf-8")
        (folder / "tasks").mkdir()
        (folder / ".gitignore").write_text("*\n", encoding="utf-8")


def import_git(root: Path, commit: str, out: Path, parent: str | None = None) -> list[str]:
    commits = []
    if ".." in commit:
        a, b = commit.split("..", 1)
        commits = git(
            root, "rev-list", "--max-count=21", revision(root, a) + ".." + revision(root, b)
        ).splitlines()
        if not 1 <= len(commits) <= 20:
            raise ValueError("import one to twenty fixes at a time")
    else:
        commits = [revision(root, commit)]
    tasks: list[Task] = []
    for fix in commits:
        parents = git(root, "rev-list", "--parents", "-n", "1", fix).split()[1:]
        if not parents or (len(parents) > 1 and not parent):
            raise ValueError("need a parent tree; for merges specify --parent SHA")
        base = revision(root, parent) if len(parents) > 1 and parent else parents[0]
        if base not in parents:
            raise ValueError("not a parent")
        changed = git(
            root,
            "diff-tree",
            "--no-commit-id",
            "--no-renames",
            "--no-ext-diff",
            "--name-only",
            "-r",
            "-z",
            base,
            fix,
        ).split("\0")[:-1]
        if not changed or len(changed) > 50:
            raise ValueError("empty or oversized fix")
        old, new = tree(root, base), tree(root, fix)
        for idx in (old, new):
            blobs(root, idx, [p for p in changed if p in idx])
        tests = [p for p in changed if "test" in p.lower() and p in new]
        edit = [p for p in changed if p not in tests and not kind(p)]

        def check(name: str) -> Check:
            return Check(
                argv=["python", "-m", "unittest", name],
                success="OK",
                failure="AssertionError",
                count=1,
            )

        tasks.append(
            Task(
                version=1,
                id="fix-" + fix[:12],
                base=base,
                fix=fix,
                description="REVIEW describe expected behaviour and edge cases for "
                + ", ".join(edit[:4] or ["the changed module"]),
                family="review",
                split="tune",
                edit=edit or ["review.py"],
                files=[p for p in edit if p in old] or ["review.py"],
                protected=tests or ["test_review.py"],
                target=check("test_review.Target"),
                regression=check("test_review.Existing"),
            )
        )
    out.mkdir(parents=True, exist_ok=True)
    with (out / (tasks[0].id + ".jsonl")).open("x", encoding="utf-8") as f:
        f.writelines(canonical(t) + "\n" for t in tasks)
    return [t.id for t in tasks]


def config(path: Path) -> Config:
    c = Config.model_validate(tomllib.loads(read(path, 64000)))
    if c.provider == "replay":
        raise ValueError("use agent demo or replay for offline observations")
    return c


def suggestions(c: Config, root: Path) -> list[dict[str, Any]]:
    base = instructions(root, c.guidance, c.provider)
    result = []
    options = offers(base)
    bundles: list[Profile] = []
    for path, body in sorted(base.items()):
        for prefix in ("optional", "duplicate"):
            numbers = [p.lines[0] for p in options if p.path == path and p.name.startswith(prefix)]
            if len(numbers) > 1 and any(
                line.strip() and i not in numbers for i, line in enumerate(body.splitlines(), 1)
            ):
                bundles.append(
                    Profile(name=f"{prefix}-group-{len(bundles) + 1}", path=path, lines=numbers)
                )
    for p in (bundles[:2] + options)[:7]:
        vs, _ = variants(c.model_copy(update={"profiles": [p]}), base)
        result.append(
            {
                "profile": p.model_dump(exclude_none=True),
                "diff": vs[-1].patch,
                "reason": vs[-1].reason,
            }
        )
    return result


@dataclass(frozen=True)
class Snapshot:
    source: Files
    harness: Files
    solution: Files | None


def snapshot(root: Path, t: Task) -> Snapshot:
    if any(
        kind(p)
        or set(p.lower().split("/"))
        & {
            ".github",
            ".codex",
            ".claude",
            ".agents",
            ".gitmodules",
            ".gitattributes",
            ".mcp.json",
            "conftest.py",
            "pytest.ini",
            "sitecustomize.py",
            "usercustomize.py",
        }
        for p in t.files + t.edit
    ):
        raise ValueError("exclude controls, configuration and guidance from code")
    old = tree(root, t.base)
    new = tree(root, t.fix) if t.fix else old
    if t.fix and t.base not in git(root, "rev-list", "--parents", "-n", "1", t.fix).split()[1:]:
        raise ValueError("base must be a direct parent")
    if any(p in old and p not in t.files for p in t.edit):
        raise ValueError("existing editable paths must appear in files")
    source = blobs(root, old, t.files)
    harness = blobs(root, new, t.protected)
    solution = None
    if t.fix:
        solution = {k: v for k, v in source.items() if k not in t.edit}
        solution.update(blobs(root, new, [p for p in t.edit if p in new]))
    return Snapshot(source, harness, solution)


def load(path: Path, root: Path, backend: str) -> tuple[Design, dict[str, Files]]:
    c = config(path)
    if not c.profiles:
        raise ValueError("add [[profiles]] entries from suggest")
    tasks: list[Task] = []
    for src in sorted((path.parent / "tasks").glob("*.jsonl")):
        read(src, 1_000_000)
        tasks.extend(Task.model_validate(r) for r in read_lines(src))
    if not tasks:
        raise ValueError("import or author tasks in tasks/*.jsonl, then review them")
    vs, materials = variants(c, instructions(root, c.guidance, c.provider))
    d = Design(
        config=c,
        tasks=tasks,
        variants=vs,
        backend="trusted" if backend == "trusted" else "docker",
        runtime="pending",
        adapter="pending",
        calibration="0" * 64,
    )
    return d, materials
