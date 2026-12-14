"""Atomic evidence directories. Content hashes detect corruption, not forgery."""

from __future__ import annotations

import math
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .checks import evaluate_check
from .models import Run
from .optimize import Report, analyze
from .render import failures, markdown, render_html
from .serde import canonical, file_hash, parse_json, write_json

_FILES = {"run.json", "summary.json", "report.html", "decision.md", "failures.jsonl"}


@contextmanager
def fresh_directory(destination: Path) -> Iterator[Path]:
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".lens-", dir=destination.parent))
    try:
        yield work
        if destination.exists() or destination.is_symlink():
            raise FileExistsError("destination appeared during export")
        work.rename(destination)
    finally:
        if work.exists():
            shutil.rmtree(work)


def seal(folder: Path) -> None:
    lines = [f"{file_hash(item)}  {item.name}\n" for item in sorted(folder.iterdir())]
    (folder / "SHA256SUMS").write_text("".join(lines), encoding="ascii", newline="\n")


def write_bundle(run: Run, destination: str | Path) -> Report:
    report = analyze(run)
    with fresh_directory(Path(destination)) as folder:
        write_json(folder / "run.json", run)
        write_json(folder / "summary.json", report)
        if report.policy is not None:
            write_json(folder / "policy.json", report.policy)
        (folder / "decision.md").write_text(markdown(run, report), encoding="utf-8", newline="\n")
        (folder / "failures.jsonl").write_text(
            failures(run, report), encoding="utf-8", newline="\n"
        )
        (folder / "report.html").write_text(
            render_html(run, report), encoding="utf-8", newline="\n"
        )
        seal(folder)
    return report


def verify_files(folder: Path, expected: set[str]) -> None:
    manifest = folder / "SHA256SUMS"
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError("missing or invalid SHA256SUMS manifest")
    found = set()
    for line in manifest.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([a-zA-Z0-9_.-]+)", line)
        if not match or match[2] not in expected or match[2] in found:
            raise ValueError("unexpected or duplicate checksum entry")
        item = folder / match[2]
        if item.is_symlink() or not item.is_file() or file_hash(item) != match[1]:
            raise ValueError(f"integrity check failed for {item.name}")
        found.add(match[2])
    if found != expected:
        raise ValueError("incomplete checksum manifest")


def _agree(expected: object, saved: object) -> bool:
    """Allow tiny platform math-library differences, never different decisions."""
    if type(expected) is not type(saved):
        return False
    if isinstance(expected, float) and isinstance(saved, float):
        return math.isclose(expected, saved, rel_tol=1e-10, abs_tol=1e-12)
    if isinstance(expected, dict) and isinstance(saved, dict):
        return expected.keys() == saved.keys() and all(
            _agree(v, saved[k]) for k, v in expected.items()
        )
    if isinstance(expected, list) and isinstance(saved, list):
        return len(expected) == len(saved) and all(
            _agree(a, b) for a, b in zip(expected, saved, strict=True)
        )
    return expected == saved


def _verify_findings(run: Run) -> None:
    cases = {case.id: case for case in run.cases}
    for trials in run.trials.values():
        for trial in trials:
            if trial.prediction is None:
                continue
            case = cases[trial.case_id]
            for check, finding in zip(run.suite.checks + case.checks, trial.findings, strict=True):
                if check.kind == "custom":
                    continue
                if evaluate_check(check, case, trial.prediction, {}) != finding:
                    raise ValueError(f"{case.id}: saved finding differs from the built-in check")


def load_bundle(path: str | Path) -> tuple[Run, Report]:
    """Verify bytes, completeness and derived decisions. Never invoke systems or custom code."""
    folder = Path(path)
    policy = folder / "policy.json"
    verify_files(folder, _FILES | ({"policy.json"} if policy.exists() else set()))
    run = Run.model_validate(parse_json((folder / "run.json").read_text(encoding="utf-8")))
    report = analyze(run)
    _verify_findings(run)
    saved = parse_json((folder / "summary.json").read_text(encoding="utf-8"))
    if not _agree(report.model_dump(mode="json"), saved):
        raise ValueError("saved analysis differs from recomputed results")
    if (report.policy is not None) != policy.exists() or (
        report.policy is not None
        and canonical(report.policy) != canonical(parse_json(policy.read_text(encoding="utf-8")))
    ):
        raise ValueError("saved policy differs from recomputed selection")
    return run, report
