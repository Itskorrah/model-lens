"""Codex controls a networkless development container over a single stdio tool."""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from ..serde import canonical, parse_json
from .contract import Config, Event, Files, Usage, Variant, paths
from .grading import write_files
from .process import docker_args, environment, execute
from .runners import Provider, Reply, Request, validate_settings

DUMP = """import json,pathlib
root=pathlib.Path('.')
data={}
for path in root.rglob('*'):
    if path.is_symlink(): raise ValueError()
    if path.is_dir(): continue
    if not path.is_file() or path.stat().st_nlink!=1 or path.stat().st_size>64000 or len(data)>=256: raise ValueError()
    data[path.as_posix()]=path.read_bytes().decode()
print(json.dumps(data,ensure_ascii=False))
"""


def describe(command: str, files: list[str], ok: bool, ms: float | None) -> Event:
    # Never retain raw shell arguments, stdout or private reasoning.
    first = command.strip().split(" ", 1)[0]
    program = (
        first
        if first
        in (
            "ls",
            "find",
            "rg",
            "cat",
            "head",
            "tail",
            "grep",
            "sed",
            "python",
            "python3",
            "pytest",
            "npm",
            "cargo",
            "go",
            "git",
            "mkdir",
            "rm",
            "mv",
            "cp",
            "echo",
            "printf",
        )
        else "shell"
    )
    kind: Any = "command"
    if re.search(r"\b(pytest|unittest|test)\b", command):
        kind = "test"
    elif program in ("ls", "find", "rg", "grep"):
        kind = "explore"
    elif program in ("head", "tail", "cat") and ">" not in command:
        kind = "read"
    elif ">" in command or program in ("sed", "rm", "mv", "cp", "mkdir"):
        kind = "write"
    return Event(
        kind=kind, program=program, paths=[p for p in files if p in command][:10], ok=ok, ms=ms
    )


class RejectedActivity(ValueError):
    """A completed, metered turn whose workspace activity cannot be accepted."""

    def __init__(self, reason: str, usage: Usage, *, policy: bool):
        super().__init__(reason)
        self.usage = usage
        self.policy = policy


def activity(rows: list[dict[str, Any]], files: list[str]) -> list[Event]:
    log = []
    wrappers: dict[str, str] = {}
    for row in rows:
        if row["type"] not in (
            "thread.started",
            "turn.started",
            "turn.completed",
            "item.started",
            "item.updated",
            "item.completed",
        ):
            raise ValueError("failed Codex turn")
        if not row["type"].startswith("item."):
            continue
        item = row["item"]
        kind = item["type"]
        # Codex Code Mode brackets typed MCP events with a generic exec item.
        # Discovery and dispatch are not additional workspace commands. Never
        # accept a generic tool as evidence that the isolated terminal ran.
        if kind == "tool_call":
            tool = item["tool"]
            if tool == "tool_search" and row["type"] == "item.completed":
                continue
            if tool not in ("exec", "functions.exec") or not isinstance(item.get("id"), str):
                raise PermissionError("unapproved generic tool")
            key = item["id"]
            if row["type"] == "item.started" and key not in wrappers:
                wrappers[key] = tool
            elif row["type"] == "item.completed" and wrappers.pop(key, None) == tool:
                pass
            else:
                raise ValueError("unmatched tool dispatch")
            continue
        if kind == "mcp_tool_call":
            if item.get("server") != "lens" or item.get("tool") != "terminal":
                raise PermissionError("unapproved MCP tool")
            if row["type"] != "item.completed":
                continue
            arguments = item["arguments"]
            if isinstance(arguments, str):
                arguments = parse_json(arguments)
            ok = item.get("status") == "completed" and not (item.get("result") or {}).get("isError")
            result = item.get("result") or {}
            details = result.get("structured_content") or result.get("structuredContent") or {}
            log.append(
                describe(
                    arguments["command"],
                    files,
                    ok and details.get("ok", True),
                    item.get("duration_ms", details.get("ms")),
                )
            )
        elif kind == "context_compaction":
            if row["type"] == "item.completed":
                log.append(Event(kind="compact", program="context", ok=True, ms=None))
        elif kind not in ("agent_message", "reasoning", "plan", "todo_list"):
            raise PermissionError("unexpected agent activity")
    if wrappers:
        raise ValueError("incomplete tool dispatch")
    if not any(x.kind != "compact" for x in log):
        raise ValueError("no workspace events")
    return log


def telemetry(output: str, files: list[str]) -> Usage:
    rows = [parse_json(line) for line in output.splitlines() if line.strip()]
    if (
        not rows
        or rows[-1]["type"] != "turn.completed"
        or sum(r["type"] == "turn.completed" for r in rows) != 1
    ):
        raise ValueError("incomplete Codex turn")
    u = rows[-1].get("usage") or {}
    usage = Usage(
        input=u.get("input_tokens"),
        output=u.get("output_tokens"),
        cached=u.get("cached_input_tokens"),
        writing=u.get("cache_write_input_tokens"),
        reasoning=u.get("reasoning_output_tokens"),
        model=rows[-1].get("model"),
        effort=rows[-1].get("reasoning_effort"),
    )
    try:
        log = activity(rows, files)
        return Usage.model_validate(
            usage.model_dump()
            | {"actions": ["tool" for x in log if x.kind != "compact"], "events": log}
        )
    except PermissionError as exc:
        raise RejectedActivity("unapproved activity", usage, policy=True) from exc
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise RejectedActivity("invalid tool event", usage, policy=False) from exc


def exchange(docker: str, name: str) -> list[str]:
    return [
        docker,
        "exec",
        "-i",
        "--workdir",
        "/tmp/project",
        name,
        "python",
        "-I",
        "-c",
        Path(__file__).with_name("bridge.py").read_text(encoding="utf-8"),
    ]


def native_prompt(req: Request) -> str:
    return (
        "Use only the lens terminal MCP tool for repository work. Inspect the project and applicable nested instructions, edit files in place and run visible tests. Leave no temporary files. Editable paths: "
        + canonical(req.editable)
        + "\nTask:\n"
        + req.description
    )


def fixture(docker: str, name: str, root: Path, req: Request, seconds: int) -> Usage:
    commands = [
        "ls",
        "cat AGENTS.md parcel.py",
        "python -m unittest discover",
        "sed -i 's/abs(units)/units/g' parcel.py",
        "python -m unittest discover",
    ]
    messages = [
        {
            "jsonrpc": "2.0",
            "id": i,
            "method": "tools/call",
            "params": {"name": "terminal", "arguments": {"command": cmd}},
        }
        for i, cmd in enumerate(commands)
    ]
    code, out = execute(
        exchange(docker, name),
        root,
        environment(root),
        seconds,
        "".join(canonical(m) + "\n" for m in messages),
    )
    rows = [parse_json(line) for line in out.splitlines()]
    if code or len(rows) != len(commands):
        raise ValueError("fixture terminal failed")
    return Usage(
        actions=["tool"] * len(rows),
        events=[
            describe(
                cmd,
                list(req.code | req.guidance),
                not row["result"]["isError"],
                row["result"]["structuredContent"]["ms"],
            )
            for cmd, row in zip(commands, rows, strict=True)
        ],
    )


class Native:
    def __init__(self, c: Config, variants: list[Variant]):
        if not c.image or not shutil.which("docker"):
            raise ValueError(
                "Native execution requires local Linux Docker and a pinned Python image"
            )
        self.image = c.image
        self.docker = str(shutil.which("docker"))
        self.provider = (
            Provider("codex", variants, subscription=c.auth == "subscription", native=True)
            if c.provider == "codex"
            else None
        )
        self.version = (
            self.provider.version if self.provider else "Parcel fixture"
        ) + " / terminal v1"

    def invoke(self, name: str, root: Path, req: Request, seconds: int) -> Usage:
        if not self.provider:
            return fixture(self.docker, name, root, req, seconds)
        agent = root / "instructions"
        agent.mkdir()
        write_files(agent, req.guidance)
        env = environment(root)
        self.provider.authenticate(env, root)
        command, *argv = exchange(self.docker, name)
        args = [*self.provider.prefix, *self.provider.flags]
        for k, value in {
            "command": command,
            "args": argv,
            "required": True,
            "default_tools_approval_mode": "approve",
        }.items():
            args += ["-c", f"mcp_servers.lens.{k}={canonical(value)}"]
        if req.model:
            args += ["--model", req.model]
        if req.effort:
            args += (
                ["--effort", req.effort]
                if self.provider.direct
                else ["-c", f'model_reasoning_effort="{req.effort}"']
            )
        code, output = execute([*args, "-"], agent, env, seconds, native_prompt(req), stream=True)
        if code:
            raise ValueError("Codex execution failed")
        usage = telemetry(output, list(req.code | req.guidance))
        validate_settings(usage, req.model, req.effort)
        return usage

    def run(self, request: Request, workspace: Path, seconds: int) -> Reply:
        workspace.chmod(0o755)
        for p in workspace.rglob("*"):
            p.chmod(0o755 if p.is_dir() else 0o644)
        # Initial copy and all writes are inside disposable tmpfs. Only read-only inputs are mounted.
        name, args = docker_args(
            self.image,
            workspace,
            ["python", "-I", "-c", "import time;time.sleep(" + str(seconds + 90) + ")"],
        )
        args[0] = self.docker
        args.insert(2, "--detach")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = environment(root)
            usage = Usage()
            try:
                if execute(args, root, env, 15)[0]:
                    return Reply(None, usage, "infrastructure")
                init = "import shutil;shutil.copytree('/work','/tmp/project')"
                if execute([self.docker, "exec", name, "python", "-I", "-c", init], root, env, 15)[
                    0
                ]:
                    return Reply(None, usage, "infrastructure")
                usage = self.invoke(name, root, request, seconds)
                status, raw = execute(
                    [
                        self.docker,
                        "exec",
                        "--workdir",
                        "/tmp/project",
                        name,
                        "python",
                        "-I",
                        "-c",
                        DUMP,
                    ],
                    root,
                    env,
                    15,
                )
                if status:
                    return Reply(None, usage, "policy")
                result: Files = parse_json(raw)
                if not isinstance(result, dict) or not all(
                    isinstance(v, str) for v in result.values()
                ):
                    raise ValueError("invalid snapshot")
                paths(list(result))
                initial = request.code | request.guidance
                return Reply(
                    {
                        p: result.get(p)
                        for p in initial.keys() | result.keys()
                        if initial.get(p) != result.get(p)
                    },
                    usage,
                )
            except RejectedActivity as exc:
                return Reply(None, exc.usage, "policy" if exc.policy else "provider")
            except TimeoutError:
                return Reply(None, usage, "timeout")
            except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError):
                return Reply(None, usage, "provider")
            finally:
                execute([self.docker, "rm", "-f", name], root, env, 15)
