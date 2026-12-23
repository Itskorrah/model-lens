"""Use new read-only snapshots for each grader, including during calibration."""

from __future__ import annotations

import platform
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from ..serde import digest, parse_json
from .contract import Check, Design, Files, Result, Task, safe
from .process import docker_args, environment, execute
from .repository import Snapshot, snapshot
from .storage import atomic, read


def runtime(d: Design) -> str:
    if d.backend == "trusted":
        return f"{platform.system()}-{platform.machine()}-Python-{platform.python_version()}"
    if not d.config.image or not shutil.which("docker"):
        raise ValueError(
            "need Docker and a locally prepared image pinned by digest; no automatic fallback"
        )
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        status, identity = execute(
            ["docker", "image", "inspect", "--format", "{{.Id}}", d.config.image],
            root,
            environment(root),
            15,
        )
        if status or not re.fullmatch(r"sha256:[0-9a-f]{64}", identity.strip()):
            raise ValueError("pinned Docker image unavailable locally")
        return identity.strip()


def write_files(root: Path, files: Files) -> None:
    for name, body in files.items():
        target = root / safe(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body.encode())


def classify(code: int, log: str, c: Check, ms: float) -> Result:
    matches = re.findall(r"(?im)(?:^Ran |^LENS_TESTS=)(\d+)(?: tests?\b|\s*$)", log)
    count = int(matches[0]) if len(matches) == 1 and len(matches[0]) <= 8 else None
    result = Result(status="setup", count=count, ms=ms)
    if code not in (0, 1) or re.search(
        r"(?im)^(?:ERROR[: ]|ImportError|ModuleNotFoundError|SyntaxError|Traceback.*setup)", log
    ):
        return result
    if count != c.count or re.search(
        r"(?i)\b(?:skipped|xfailed|expected failures|unexpected successes|deselected)\b", log
    ):
        return Result(status="discovery", count=count, ms=ms)
    if (
        code == 0
        and c.success in log
        and c.failure not in log
        and not re.search(r"(?m)^FAILED", log)
    ):
        return Result(status="passed", count=count, ms=ms)
    if code == 1 and c.failure in log:
        return Result(status="assertion", count=count, ms=ms)
    return result


def grade(d: Design, t: Task, source: Files, harness: Files) -> list[Result]:
    results = []
    for check in (t.target, t.regression):
        start = time.monotonic()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / "work"
            work.mkdir(mode=0o755)
            work.chmod(0o755)
            write_files(work, source | harness)
            args = check.argv.copy()
            name = None
            if d.backend == "docker":
                if not d.config.image:
                    raise ValueError("missing image")
                for path in work.rglob("*"):
                    path.chmod(0o755 if path.is_dir() else 0o644)
                name, args = docker_args(d.config.image, work, args)
            elif d.backend == "trusted":
                if args[0] == "python":
                    args[0] = sys.executable
            else:
                raise ValueError("cannot execute replay")
            try:
                code, log = execute(
                    args, work if not name else root, environment(root), t.timeout, container=name
                )
                results.append(classify(code, log, check, (time.monotonic() - start) * 1000))
            except TimeoutError:
                results.append(Result(status="timeout", count=None, ms=t.timeout * 1000))
            except (ValueError, OSError):
                results.append(Result(status="setup", count=None, ms=0))
    return results


def reason(d: Design, t: Task, s: Snapshot) -> str:
    for label, source, want in (
        ("base", s.source, ["assertion", "passed"]),
        ("fix", s.solution, ["passed", "passed"]),
    ):
        if source is None:
            return "manual"
        observations = [[r.status for r in grade(d, t, source, s.harness)] for _ in range(2)]
        if observations[0] != observations[1]:
            return f"{label} flaky"
        if observations[0] != want:
            return label + " target/regression " + " / ".join(observations[0])
    return "validated"


def contract(d: Design) -> str:
    return digest([d.backend, d.runtime, d.config.image, [t.model_dump() for t in d.tasks]])


def calibrate(d: Design, root: Path, path: Path) -> dict[str, str]:
    outcomes = {t.id: reason(d, t, snapshot(root, t)) for t in d.tasks}
    atomic(path, {"contract": contract(d), "outcomes": outcomes})
    return outcomes


def calibrated(d: Design, path: Path) -> str:
    result = parse_json(read(path, 100000))
    expected = {t.id: "validated" if t.fix else "manual" for t in d.tasks}
    if result != {"contract": contract(d), "outcomes": expected}:
        raise ValueError("quarantined tasks or changed grader. Review and calibrate again")
    return digest(result)
