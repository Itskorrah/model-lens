"""Local, bounded evidence and review-only export."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ..bundle import _agree, fresh_directory, seal, verify_files
from ..serde import canonical, digest, parse_json, write_json
from .contract import SECRET, Attempt, Evidence, safe
from .decision import Decision, analyse
from .guidance import kind, sha
from .report import render, summary

MEMBERS = {"agent.json", "decision.json", "report.html", "decision.md"}


def atomic(path: Path, obj: object) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write((canonical(obj) + "\n").encode())
        f.flush()
        os.fsync(f.fileno())
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path: Path, maximum: int = 32_000_000) -> str:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
        raise ValueError(f"invalid or oversized file {path.name}")
    return path.read_bytes().decode("utf-8")


def save(e: Evidence, out: Path) -> Decision:
    decision = analyse(e)
    raw = canonical(e)
    if len(raw.encode()) > 32_000_000 or SECRET.search(raw):
        raise ValueError("oversized evidence or suspected secret")
    with fresh_directory(out) as folder:
        write_json(folder / "agent.json", e)
        write_json(folder / "decision.json", decision)
        (folder / "decision.md").write_bytes(summary(e, decision).encode())
        (folder / "report.html").write_bytes(render(e, decision).encode())
        seal(folder)
    return decision


def verify(folder: Path) -> tuple[Evidence, Decision]:
    if (
        folder.is_symlink()
        or {p.name for p in folder.iterdir()} != MEMBERS | {"SHA256SUMS"}
        or any(p.stat().st_size > 64_000_000 for p in folder.iterdir())
    ):
        raise ValueError("unexpected evidence membership or size")
    verify_files(folder, MEMBERS)
    e = Evidence.model_validate(parse_json(read(folder / "agent.json")))
    d = analyse(e)
    saved = Decision.model_validate(parse_json(read(folder / "decision.json")))
    report = read(folder / "report.html", 64_000_000)
    if (
        not _agree(d.model_dump(), saved.model_dump())
        or read(folder / "decision.md") != summary(e, saved)
        or (
            report != render(e, saved)
            and not (
                e.version == 2
                and e.design.config.experiment == "explore"
                and d.verdict == "Invalid"
                and report == render(e, saved, legacy_invalid=True)
            )
        )
    ):
        raise ValueError("decision or report differs from recomputed evidence")
    return e, d


def compare(before: Evidence, after: Evidence, profile: str) -> dict[str, object]:
    from .decision import phase_scores

    a, b = before.design, after.design
    if (
        (a.config.mode, a.config.auth, a.config.experiment, a.config.prices)
        != (b.config.mode, b.config.auth, b.config.experiment, b.config.prices)
        or a.tasks != b.tasks
        or (
            a.backend,
            a.runtime,
            a.config.image,
            a.config.repeats,
            a.config.provider,
            a.config.seconds,
            a.config.retries,
            a.config.limits,
        )
        != (
            b.backend,
            b.runtime,
            b.config.image,
            b.config.repeats,
            b.config.provider,
            b.config.seconds,
            b.config.retries,
            b.config.limits,
        )
        or a.variant(profile).instructions != b.variant(profile).instructions
    ):
        raise ValueError("incompatible tasks, instructions, grading or resources")
    if not all(analyse(e).test and not analyse(e).code == 2 for e in (before, after)):
        raise ValueError("need complete comparable held-out runs")
    by_pair: dict[tuple[str, str, int], Attempt] = {}
    for label, e in (("before", before), ("after", after)):
        for row in e.attempts:
            if row.profile == profile:
                by_pair[row.task, label, row.repeat] = row.model_copy(update={"profile": label})
    from .decision import schedule

    left = a.variant(profile).model_copy(update={"name": "before"})
    right = b.variant(profile).model_copy(update={"name": "after"})
    pair = a.model_copy(update={"variants": [left, right]})
    rows = [
        by_pair[t.id, n, r]
        for t, n, r in schedule(
            pair, "all" if a.config.experiment == "explore" else "test", ["before", "after"]
        )
        if (t.id, n, r) in by_pair
    ]
    return {
        "exploratory": True,
        "before": left.model,
        "after": right.model,
        "paired": phase_scores(
            pair, "all" if a.config.experiment == "explore" else "test", ["before", "after"], rows
        )["after"].model_dump(),
    }


def export(folder: Path, root: Path, out: Path, experimental: str | None = None) -> str:
    from .guidance import variants

    e, d = verify(folder)
    if not experimental and (d.code or not e.lock or not e.lock.name):
        raise ValueError("no confirmed recommendation; use --experimental PROFILE for review")
    name = experimental or (e.lock.name if e.lock else None)
    v = e.design.variant(name or "")
    current = e.design.variants[0]
    if not experimental and (v.model, v.effort) != (current.model, current.effort):
        raise ValueError(
            "a text patch cannot reproduce runner settings. Use --experimental PROFILE or confirm the isolated text change"
        )
    if not v.patch:
        raise ValueError("settings-only change has no instruction patch")
    root = root.resolve()
    base = {}
    for p, h in e.design.variant("current").instructions.items():
        path = root / safe(p)
        if not kind(p) or path.resolve() != path or sha(read(path, 64000)) != h:
            raise ValueError("stale or unsafe guidance, check the original hashes")
        base[p] = read(path, 64000)
    rebuilt, _ = variants(e.design.config, base)
    if rebuilt != e.design.variants:
        raise ValueError("patch inconsistent with original overlay")
    label = "EXPERIMENTAL" if experimental else "RECOMMENDED"
    with out.open("x", encoding="utf-8", newline="\n") as f:
        f.write(
            f"Model Lens {label} {v.identity}\nBase SHA256 {canonical(e.design.variants[0].instructions)}\n\n{v.patch}"
        )
    return label + " " + digest(e)
