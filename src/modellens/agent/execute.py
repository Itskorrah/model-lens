"""A serial scheduler. Each invocation reserves its slot durably before launch."""

from __future__ import annotations

import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ..models import Record
from ..serde import digest, parse_json
from .contract import SECRET, Attempt, Design, Evidence, Files, Lock, Task, Usage, paths, safe
from .decision import Decision, schedule, select, validate_attempt
from .grading import calibrated, grade, runtime, write_files
from .guidance import difference, inventory, sha, variants
from .native import Native, native_prompt
from .repository import Snapshot, instructions, snapshot
from .runners import Fixture, Provider, Reply, Request, Runner
from .storage import atomic, read, save

Stop = Literal["attempts", "tokens", "unknown billing", "cancelled"]


class Journal(Record):
    key: str
    run_id: str
    created: str
    completed: list[Attempt]
    lock: Lock | None = None
    pending: bool = False
    reused: bool = False
    partial: list[Usage] = Field(default_factory=list)


@contextmanager
def exclusive(path: Path) -> Iterator[None]:
    with path.open("a+b") as f:
        f.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def plan(d: Design) -> dict[str, Any]:
    c = d.config
    phases = {}
    attempts = 0
    wall = 0
    for phase in ("all",) if c.experiment == "explore" else ("tune", "test"):
        tasks = [t for t in d.tasks if phase == "all" or t.split == phase]
        profiles = len(d.variants) if phase != "test" else 2
        count = len(tasks) * profiles * c.repeats
        attempts += count
        wall += sum(
            (2 * t.timeout + c.seconds * (c.retries + 1)) * profiles * c.repeats for t in tasks
        )
        phases[phase] = {
            "tasks": len(tasks),
            "profiles": profiles,
            "repeats": c.repeats,
            "attempts": count,
        }
    return {
        "phases": phases,
        "max_invocations": attempts * (1 + c.retries),
        "retries": c.retries,
        "concurrency": 1,
        "seed": c.seed,
        "max_process_seconds_excluding_setup": wall,
        "runner_seconds": c.seconds,
        "observed_token_stop": c.max_tokens,
        "cost": "Unknown. No hard USD cap. Provider-internal requests and retries are not bounded by invocation count.",
        "backend": d.backend,
        "provider": c.provider,
        "mode": c.mode,
        "auth": c.auth,
        "experiment": c.experiment,
        "objective": c.objective,
        "exposure": "None"
        if c.provider == "fixture"
        else "Task description, edit names, selected source, instructions and visible terminal output",
        "guidance": c.guidance,
        "profiles": [
            v.model_dump() | {"multiple_variables": len(v.changes) > 1} for v in d.variants
        ],
    }


def projected(work: Path) -> Files:
    files: Files = {}
    for p in work.rglob("*"):
        name = safe(p.relative_to(work).as_posix())
        if p.is_symlink() or p.resolve() != p or getattr(p, "is_junction", lambda: False)():
            raise ValueError("link in edited snapshot")
        if p.is_dir():
            continue
        if p.stat().st_nlink != 1 or len(files) >= 256:
            raise ValueError("unsafe workspace")
        files[name] = read(p, 64000)
    paths(list(files))
    return files


def collect(
    work: Path, original: Files, guidance: Files, editable: list[str], reply: Reply
) -> Files:
    after = projected(work)
    for p, v in (reply.edits or {}).items():
        safe(p)
        if p not in editable:
            raise PermissionError("protected edit")
        if v is None:
            if p not in original:
                raise ValueError("unknown deletion")
            after.pop(p, None)
        else:
            after[p] = v
    paths(list(after))
    for p in (original | guidance).keys() | after.keys():
        if p not in editable and after.get(p) != (original | guidance).get(p):
            raise PermissionError("unexpected change")
    result = {p: s for p, s in after.items() if p not in guidance}
    if (
        result == original
        or any(len(s.encode()) > 64000 or "\0" in s or SECRET.search(s) for s in result.values())
        or sum(len(s.encode()) for s in result.values()) > 256000
    ):
        raise ValueError("empty or oversized changes")
    return result


def observed(rows: list[Attempt], partial: list[Usage], provider: str = "codex") -> int | None:
    calls = [call for a in rows for call in a.calls] + partial
    if any(c.tokens_in(provider) is None or c.output is None for c in calls):
        return None
    return sum((c.tokens_in(provider) or 0) + (c.output or 0) for c in calls)


def attempt(
    d: Design,
    t: Task,
    name: str,
    r: int,
    s: Snapshot,
    guidance: Files,
    runner: Runner,
    state: Journal,
    journal: Path,
    cap: int,
) -> Attempt:
    v = d.variant(name)
    if {k: sha(val) for k, val in guidance.items()} != v.instructions:
        raise ValueError("guidance identity mismatch")
    req = Request(t.description, t.edit.copy(), s.source.copy(), guidance.copy(), v.model, v.effort)
    request = digest(
        [native_prompt(req), v.identity, s.source] if d.config.mode == "native" else req.prompt()
    )
    start = time.monotonic()

    def finish(
        status: Literal[
            "provider", "policy", "timeout", "graded", "invalid_patch", "budget", "infrastructure"
        ],
        after: Files | None = None,
    ) -> Attempt:
        ms = (time.monotonic() - start) * 1000
        diff = difference(s.source, after) if after is not None else ""
        return Attempt(
            task=t.id,
            profile=name,
            repeat=r,
            variant=v.identity,
            request=request,
            ms=ms,
            calls=state.partial.copy(),
            status=status,
            diff=diff[:24000] if d.private else "",
            truncated=d.private and len(diff) > 24000,
            changes=inventory(s.source, after) if after is not None else {},
            lines=sum(
                line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
                for line in diff.splitlines()
            ),
            checks=grade(d, t, after, s.harness) if after is not None else [],
        )

    if state.pending:
        state.partial.append(Usage())
        return finish("infrastructure")
    for retry in range(len(state.partial), d.config.retries + 1):
        if sum(len(a.calls) for a in state.completed) + len(state.partial) >= cap:
            return finish("budget")
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            write_files(work, s.source | guidance)
            if projected(work) != s.source | guidance:
                raise ValueError("workspace differs from pinned inputs")
            atomic(journal, state.model_copy(update={"pending": True}))
            reply = runner.run(req, work, d.config.seconds)
            state.partial.append(reply.usage)
            total = observed(state.completed, state.partial, d.config.provider)
            if d.config.max_tokens and (total is None or total > d.config.max_tokens):
                return finish("budget")
            if reply.failure == "provider" and d.config.max_tokens and total == d.config.max_tokens:
                return finish("budget")
            if reply.failure == "provider" and retry < d.config.retries:
                atomic(journal, state)
                continue
            if reply.failure == "policy":
                return finish("policy")
            if reply.failure == "infrastructure":
                return finish("infrastructure")
            if reply.failure:
                return finish(
                    "invalid_patch"
                    if reply.failure == "invalid_patch"
                    else "timeout"
                    if reply.failure == "timeout"
                    else "provider"
                )
            try:
                after = collect(work, s.source, guidance, t.edit, reply)
            except PermissionError:
                return finish("policy")
            except (ValueError, OSError):
                return finish("invalid_patch")
            return finish("graded", after)
    raise ValueError("invalid retry journal")


def consume(tasks: list[Task], run_id: str) -> bool:
    # Keep only one-way identities, outside the benchmark and its working tree.
    home = Path.home() / ".local" / "state" / "model-lens" / "observed-v1"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    reused = False
    for t in tasks:
        if t.split != "test":
            continue
        for value in (
            t.fix or t.base + t.id,
            " ".join(t.description.casefold().split()),
            "family:" + t.family.casefold(),
        ):
            marker = home / digest(value)
            try:
                with marker.open("x", encoding="ascii") as f:
                    f.write(run_id)
            except FileExistsError:
                if read(marker, 64) != run_id:
                    reused = True
    return reused


def run(
    design: Design,
    root: Path,
    out: Path,
    *,
    allow_exec: bool = False,
    allow_live: bool = False,
    trusted_local: bool = False,
    cap: int = 24,
    resume: bool = False,
    reconcile: bool = False,
    only: tuple[str, str] | None = None,
    receipt: Path | None = None,
    runner: Runner | None = None,
    progress: Callable[[str], None] | None = None,
) -> Decision:
    if not allow_exec or (design.backend == "trusted" and not trusted_local):
        raise ValueError("require --allow-exec and explicit --trusted-local for host execution")
    c = design.config
    if c.provider != "fixture" and not allow_live:
        raise ValueError("provider requires --allow-live")
    if not 1 <= cap <= 10000 or out.exists() or out.is_symlink():
        raise ValueError("choose a fresh output folder and 1-10000 maximum attempts")
    d = design.model_copy(
        update={"runtime": runtime(design), "diagnostic": bool(only), "reused": False}
    )
    if only and d.runtime != design.runtime:
        raise ValueError("rerun requires the recorded grading environment")
    if receipt:
        d = d.model_copy(update={"calibration": calibrated(d, receipt)})
    elif not only:
        raise ValueError("calibrate before execution")
    vs, materials = variants(c, instructions(root, c.guidance, c.provider))
    if vs != d.variants:
        raise ValueError("frozen instructions changed")
    if c.mode == "native":
        if d.backend != "docker" or runner is not None:
            raise ValueError("Native benchmarks require the isolated Docker runner")
        runner = Native(c, d.variants)
    elif not runner:
        runner = (
            Fixture()
            if c.provider == "fixture"
            else Provider(c.provider, d.variants, subscription=c.auth == "subscription")
        )
    if only and design.adapter != runner.version:
        raise ValueError("adapter changed, plan a new experiment for this upgrade")
    d = d.model_copy(update={"adapter": runner.version})
    explore = c.experiment == "explore"
    tune = list(schedule(d, "all" if explore else "tune", [v.name for v in vs]))
    if only:
        tune = [(t, only[1], 1) for t in d.tasks if t.id == only[0]]
        d.variant(only[1])
    if not tune:
        raise ValueError("missing task or tuning phase")
    key = digest([d.model_dump(), cap, only])
    side = out.with_name("." + out.name + ".journal")
    if not resume:
        side.mkdir(mode=0o700, parents=True)
    if side.is_symlink() or not side.is_dir():
        raise ValueError("missing journal")
    journal = side / "state.json"
    with exclusive(side / "lock"):
        if resume:
            state = Journal.model_validate(parse_json(read(journal)))
            if state.key != key:
                raise ValueError("resume fingerprint differs")
            if state.pending and not reconcile:
                raise ValueError(
                    "interrupted invocation, billing unknown. Reconcile and pass --reconcile to count as failed without retry"
                )
        else:
            state = Journal(
                key=key,
                run_id=uuid.uuid4().hex,
                created=datetime.now(UTC).isoformat(),
                completed=[],
            )
            atomic(journal, state)
        rows = state.completed

        def phase(order: list[tuple[Task, str, int]], start: int) -> Stop | None:
            for i, (t, name, r) in enumerate(order, start):
                if i < len(rows):
                    validate_attempt(d, t, name, r, rows[i])
                    continue
                if sum(len(a.calls) for a in rows) >= cap:
                    return "attempts"
                tokens = observed(rows, state.partial, c.provider)
                if c.max_tokens and (tokens is None or tokens >= c.max_tokens):
                    return "tokens"
                if progress:
                    progress(
                        f"{i + 1}/{start + len(order)} · {t.id} · {name} · repeat {r} · {len(order) + start - i - 1} remaining in phase"
                    )
                a = attempt(
                    d, t, name, r, snapshot(root, t), materials[name], runner, state, journal, cap
                )
                rows.append(a)
                state.partial.clear()
                atomic(journal, state.model_copy(update={"pending": False}))
                if state.pending:
                    return "unknown billing"
                if a.status == "budget":
                    return "tokens" if c.max_tokens else "attempts"
            return None

        if explore or only or c.provider in ("codex", "claude"):
            consume(
                [
                    t.model_copy(update={"split": "test"})
                    for t in d.tasks
                    if (t.id == only[0] if only else explore or t.split == "tune")
                ],
                state.run_id,
            )
        stopped = phase(tune, 0)
        lock = None
        if not explore and not only and len(rows) >= len(tune):
            lock, _ = select(d, rows[: len(tune)])
            if state.lock and state.lock != lock:
                raise ValueError("journal selection mismatch")
            state = state.model_copy(update={"lock": lock})
            atomic(journal, state)
            if lock.name and not stopped:
                tokens = observed(rows, [], c.provider)
                available = sum(len(a.calls) for a in rows) < cap and (
                    c.max_tokens is None or (tokens is not None and tokens < c.max_tokens)
                )
                # A crash after the last confirmation row may leave no budget for another
                # call. Those held-out families must still be checked on resume.
                if available or len(rows) > len(tune):
                    reused = consume(d.tasks, state.run_id) or state.reused
                    state = state.model_copy(update={"reused": reused})
                    atomic(journal, state)
                    d = d.model_copy(update={"reused": reused})
                stopped = phase(list(schedule(d, "test", ["current", lock.name])), len(tune))
        evidence = Evidence(
            design=d, attempts=rows, lock=lock, cap=cap, created=state.created, stopped=stopped
        )
        decision = save(evidence, out)
        journal.unlink()
    (side / "lock").unlink()
    side.rmdir()
    return decision
