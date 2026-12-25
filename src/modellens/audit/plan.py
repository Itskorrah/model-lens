"""Freeze an ordinary Git checkout without checking out or staging anything."""

from __future__ import annotations

import ast
import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

IGNORE = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "lens-runs",
    ".local",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
}
LIMIT = 128 * 1024**2


def git(root: Path, *args: str) -> str:
    p = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        capture_output=True,
        timeout=25,
    )
    if p.returncode:
        raise ValueError(
            "Git could not read the checkout or revision. Check the repository root and base."
        )
    return p.stdout.decode("utf8")


def files(root: Path) -> dict[str, bytes]:
    if (
        git(root, "rev-parse", "--show-prefix").strip()
        or git(root, "rev-parse", "--is-inside-work-tree").strip() != "true"
    ):
        raise ValueError("Specify the top-level Git working directory")
    paths = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0")
    result: dict[str, bytes] = {}
    size = 0
    for path in sorted(set(paths) - {""}):
        p = root / path
        parts = Path(path).parts
        if set(parts) & IGNORE or p.name.startswith(".env") or p.suffix in {".pem", ".key", ".pyc"}:
            continue
        if (
            not p.is_relative_to(root)
            or ".." in parts
            or p.resolve() != p
            or p.is_symlink()
            or not p.is_file()
        ):
            continue
        size += p.stat().st_size
        if size > LIMIT or len(result) >= 12000:
            raise ValueError(
                "Checkout exceeds the 128 MiB or 12,000 file limit. Ignore large generated files first."
            )
        result[path] = p.read_bytes()
    return result


def fingerprint(data: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for path, body in sorted(data.items()):
        h.update(path.encode() + b"\0" + hashlib.sha256(body).digest())
    return h.hexdigest()


JS = (".js", ".cjs", ".mjs", ".ts", ".mts", ".cts")
PATTERNS = ["*.py", *("*" + suffix for suffix in JS)]


def test_file(path: str) -> bool:
    name = Path(path).stem
    if path.endswith(JS):
        return (
            name.endswith((".test", ".spec"))
            or name == "test"
            or name.startswith("test-")
            or ("test" in Path(path).parts[:-1] and not name.startswith("_"))
        )
    return path.endswith(".py") and (
        name.startswith("test_") or name.endswith("_test") or name == "test"
    )


def source(path: str) -> bool:
    return (
        path.endswith((".py", *JS))
        and not path.endswith((".d.ts", ".d.cts", ".d.mts", ".min.js"))
        and not test_file(path)
        and not {"test", "tests", "__tests__"} & set(path.lower().split("/"))
        and Path(path).stem not in {"setup", "conftest", "__init__"}
    )


def history(root: Path, count: int) -> list[dict[str, str]]:
    if not git(root, "rev-list", "--all", "-1").strip():
        return []
    out = []
    for rev in git(
        root, "log", "--no-merges", "-n", str(count), "--format=%H", "--", *PATTERNS
    ).splitlines():
        names = git(
            root, "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "-z", rev
        ).split("\0")
        targets = [p for p in names if source(p) and (root / p).is_file()]
        if targets:
            out.append(
                {
                    "commit": rev,
                    "subject": git(root, "show", "-s", "--format=%s", rev).strip(),
                    "target": targets[0],
                    "tests": ", ".join(p for p in names if test_file(p)),
                }
            )
    return out


def scope(
    root: Path, data: dict[str, bytes], base: str | None, focus: list[str]
) -> tuple[str, dict[str, set[int] | None]]:
    chosen: dict[str, set[int] | None] = {}
    if focus:
        for arg in focus:
            path, _, n = arg.replace("\\", "/").partition(":")
            path = Path(path).as_posix()
            if path not in data or not source(path) or (n and int(n) < 1):
                raise ValueError(
                    "Use a production file relative to the Git root, optionally followed by :LINE"
                )
            if not n:
                chosen[path] = None
            else:
                lines = chosen.setdefault(path, set())
                if lines is not None:
                    lines.add(int(n))
        return "Selected files", chosen
    if not base and not git(root, "rev-list", "--all", "-1").strip():
        return "First checkout", {p: None for p in data if source(p)}
    rev = git(
        root, "rev-parse", "--verify", "--end-of-options", (base or "HEAD") + "^{commit}"
    ).strip()
    changed = git(
        root, "diff", "--no-ext-diff", "--no-textconv", "--name-only", "-z", rev, "--", *PATTERNS
    )
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *PATTERNS)
    names = set((changed + untracked).split("\0")) - {""}
    if not base and not names:
        recent = history(root, 20)
        if recent:
            change = recent[0]["commit"]
            parents = git(root, "rev-list", "--parents", "-1", change).split()
            if len(parents) == 1:
                return "Initial Python commit" if all(
                    p.endswith(".py") for p in data if source(p)
                ) else "Initial commit", {p: None for p in data if source(p)}
            rev = parents[1]
            names = set(
                git(root, "diff", "--no-ext-diff", "--name-only", "-z", rev, "--", *PATTERNS).split(
                    "\0"
                )
            )
    for path in sorted(names):
        if path in data and source(path):
            if path in untracked.split("\0"):
                chosen[path] = None
                continue
            diff = git(
                root,
                "--literal-pathspecs",
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--unified=0",
                rev,
                "--",
                path,
            )
            chosen[path] = {
                i
                for a, b in re.findall(r"(?m)^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff)
                for i in range(int(a), int(a) + int(b or 1))
            }
    return "Changes since " + rev[:10], chosen


@dataclass(frozen=True)
class Change:
    file: str
    line: int
    start: int
    end: int
    original: str
    replacement: str
    reason: str
    priority: int
    field: str = ""

    def edit(self, body: bytes) -> bytes:
        assert body[self.start : self.end] == self.original.encode()
        return body[: self.start] + self.replacement.encode() + body[self.end :]


SWAPS = {
    "<": "<=",
    "<=": "<",
    ">": ">=",
    ">=": ">",
    "==": "!=",
    "!=": "==",
    "is": "is not",
    "is not": "is",
    "+": "-",
    "-": "+",
    "*": "+",
    "and": "or",
    "or": "and",
}


def changes(path: str, body: bytes, lines: set[int] | None) -> list[Change]:
    prefix = 3 if body.startswith(b"\xef\xbb\xbf") else 0
    tree = ast.parse(body.decode("utf-8-sig"), filename=path)
    offsets = [prefix]
    for row in body.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(row) - (prefix if len(offsets) == 1 else 0))
    result = []
    aliases = {k.value: k.arg for k in ast.walk(tree) if isinstance(k, ast.keyword) and k.arg}
    for node in ast.walk(tree):
        if not isinstance(node, ast.expr) or (lines is not None and node.lineno not in lines):
            continue
        if node.lineno != node.end_lineno:
            continue
        start = offsets[node.lineno - 1] + node.col_offset
        end = offsets[node.lineno - 1] + int(node.end_col_offset or 0)
        old = body[start:end].decode()
        field = ""
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and len(old) < 100
        ):
            field = node.args[0].value
            if not field.isidentifier() or len(field) > 48:
                continue
            new = "None"
            reason = f"Drop the {field} field"
            field = aliases.get(node) or field
            rank = 1 if node in aliases else 3
        elif isinstance(node, ast.Constant) and type(node.value) is bool:
            new = str(not node.value)
            reason = "Reverse a boolean"
            rank = 5
        elif isinstance(node, (ast.Compare, ast.BinOp, ast.BoolOp)):
            if isinstance(node, ast.Compare):
                if len(node.ops) != 1:
                    continue
                left, right = node.left, node.comparators[0]
            elif isinstance(node, ast.BoolOp):
                left, right = node.values[:2]
            else:
                left, right = node.left, node.right
            off = offsets[node.lineno - 1]
            start = off + int(left.end_col_offset or 0)
            end = off + right.col_offset
            raw = body[start:end]
            mid = raw.strip(b" \t)(")
            old = mid.decode()
            if old not in SWAPS:
                continue
            start += raw.index(mid)
            end = start + len(old)
            new = SWAPS[old]
            rank = 2 if old[0] in "<>" else 4
            reason = "Shift the boundary" if rank == 2 else "Change the operator"
        else:
            continue
        result.append(Change(path, node.lineno, start, end, old, new, reason, rank, field))
    return sorted(result, key=lambda x: (x.priority, x.line, x.start))


def tests(data: dict[str, bytes], targets: set[str], requested: list[str]) -> list[str]:
    available = [p for p in data if p.endswith(".py") and test_file(p)]
    if requested:
        requested = [
            Path(p.split("::", 1)[0].replace("\\", "/")).as_posix() + p[len(p.split("::", 1)[0]) :]
            for p in requested
        ]
        for spec in requested:
            if spec.split("::")[0] not in available or spec.startswith("-"):
                raise ValueError(f"Unknown pytest file or selector: {spec}")
        return list(dict.fromkeys(requested))
    stems = {Path(p).stem for p in targets}
    stems.update(Path(p).parent.name for p in targets if Path(p).parent.name)
    matched = [
        p
        for p in available
        if Path(p).stem in {s for name in stems for s in ("test_" + name, name + "_test")}
    ]
    if not matched:
        matched = [
            p
            for p in available
            if any(re.search(rb"\b" + re.escape(s.encode()) + rb"\b", data[p]) for s in stems)
        ]
    return (matched or (available if len(available) <= 3 else []))[:4]
