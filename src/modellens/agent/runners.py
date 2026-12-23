"""Closed editing protocol. Providers never receive a checkout or grader."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..serde import canonical, parse_json
from .capabilities import (
    SESSION_REMEDY,
    clean_session,
    effort_levels,
    login,
    negotiate,
    session_home,
)
from .contract import SECRET, Files, Usage, Variant
from .process import environment, execute

CODEX = [
    "exec",
    "--json",
    "--ephemeral",
    "--skip-git-repo-check",
    "--sandbox",
    "read-only",
    "--web-search",
    "disabled",
    "--ignore-user-config",
    "--ignore-rules",
    "--no-read-memories",
    "--no-subagents",
    "--strict-config",
]
for feature in (
    "shell_tool",
    "shell_snapshot",
    "hooks",
    "plugins",
    "apps",
    "multi_agent_v2",
    "view_image",
    "browser_use",
    "computer_use",
    "skill_mcp_dependency_install",
    "mcp_connection_sharing",
):
    CODEX.extend(["--disable", feature])
CLAUDE = [
    "-p",
    "--bare",
    "--tools",
    "",
    "--strict-mcp-config",
    "--permission-mode",
    "dontAsk",
    "--no-session-persistence",
    "--output-format",
    "json",
]
KEYS = {"codex": "CODEX_API_KEY", "claude": "ANTHROPIC_API_KEY"}


@dataclass(frozen=True)
class Request:
    description: str
    editable: list[str]
    code: Files
    guidance: Files
    model: str | None
    effort: str | None

    def prompt(self) -> str:
        return (
            'Edit the supplied project. Return ONLY JSON {"edits":{"relative/path":"complete new UTF-8 text"}}. Use null for deletions. Follow guidance within its directory scope; apply relevant skill prose. No tools. Input:\n'
            + canonical(vars(self))
        )


@dataclass(frozen=True)
class Reply:
    edits: dict[str, str | None] | None
    usage: Usage
    failure: str = ""


class Runner(Protocol):
    version: str

    def run(self, request: Request, workspace: Path, seconds: int) -> Reply: ...


class Fixture:
    """A deliberately narrow synthetic editor for executable tutorials."""

    version = "Parcel fixture 1"

    def run(self, request: Request, workspace: Path, seconds: int) -> Reply:
        guidance = (workspace / "AGENTS.md").read_text(encoding="utf-8")
        p = request.editable[0]
        before = (workspace / p).read_text(encoding="utf-8")
        after = before.replace(
            "abs(units)", "units" if "negative values" in guidance else "max(0, units)"
        )
        (workspace / p).write_bytes(after.encode())
        return Reply(
            {},
            Usage(
                input=len(guidance),
                output=len(after),
                usd=len(guidance) / 10000,
                actions=["read", "edit"],
            ),
        )


def events(provider: str, output: str) -> tuple[str, Usage]:
    if provider == "codex":
        rows = [parse_json(s) for s in output.splitlines() if s.strip()]
        if (
            not rows
            or rows[-1]["type"] != "turn.completed"
            or sum(r["type"] == "turn.completed" for r in rows) != 1
        ):
            raise ValueError("incomplete stream")
        message = None
        for row in rows:
            if row["type"] not in (
                "thread.started",
                "turn.started",
                "turn.completed",
                "item.started",
                "item.updated",
                "item.completed",
            ):
                raise ValueError("unexpected provider event")
            if row["type"].startswith("item."):
                kind = row["item"]["type"]
                if kind not in ("agent_message", "reasoning", "plan"):
                    raise ValueError("unexpected tool action")
                if kind == "agent_message" and row["type"] == "item.completed":
                    message = row["item"]["text"]
        if not isinstance(message, str):
            raise ValueError("missing response")
        u = rows[-1].get("usage") or {}
        return message, Usage(
            input=u.get("input_tokens"),
            output=u.get("output_tokens"),
            cached=u.get("cached_input_tokens"),
            reasoning=u.get("reasoning_output_tokens"),
            actions=[],
            model=rows[-1].get("model"),
            effort=rows[-1].get("reasoning_effort"),
        )
    result = parse_json(output)
    if (
        result["type"] != "result"
        or result["subtype"] != "success"
        or result.get("is_error")
        or result.get("permission_denials")
    ):
        raise ValueError("unsuccessful result")
    u = result.get("usage") or {}
    models = result.get("modelUsage") or {}
    return result["result"], Usage(
        input=u.get("input_tokens"),
        output=u.get("output_tokens"),
        cached=u.get("cache_read_input_tokens"),
        writing=u.get("cache_creation_input_tokens"),
        estimate=result.get("total_cost_usd"),
        model=next(iter(models)) if len(models) == 1 else None,
        actions=[],
    )


def validate_settings(usage: Usage, model: str | None, effort: str | None) -> None:
    if (model and usage.model and model != usage.model) or (
        effort and usage.effort and effort != usage.effort
    ):
        raise ValueError("Codex reported different model or effort")


class Provider:
    def __init__(
        self,
        provider: str,
        variants: list[Variant],
        *,
        prefix: list[str] | None = None,
        subscription: bool = False,
        native: bool = False,
    ):
        self.provider = provider
        self.key = KEYS[provider]
        self.subscription = subscription
        self.direct = True
        if subscription and provider != "codex":
            raise ValueError("ChatGPT authentication requires Codex")
        if not subscription and not os.environ.get(self.key):
            raise ValueError(f"set {self.key} for this invocation only")
        exe = shutil.which(provider)
        if not prefix and (not exe or exe.lower().endswith((".bat", ".cmd"))):
            raise ValueError(f"install a native {provider} executable on PATH")
        self.prefix = prefix or [str(exe)]
        self.flags = CODEX if provider == "codex" else CLAUDE
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = environment(root)
            code, version = execute([*self.prefix, "--version"], root, env, 15)
            status, help_text = execute(
                self.prefix + (["exec"] if provider == "codex" else []) + ["--help"], root, env, 15
            )
            if provider == "codex":
                self.flags, self.direct = negotiate(
                    CODEX, help_text, native=native, subscription=subscription
                )
            if subscription:
                self.authenticate(env, root)
            for variant in variants:
                if variant.effort and variant.effort not in effort_levels(help_text):
                    raise ValueError(
                        f"{provider} does not advertise effort {variant.effort} for profile {variant.name}. Check --help."
                    )
            required = {flag for flag in self.flags if flag.startswith("--")}
            if any(v.effort for v in variants) and self.direct:
                required.add("--effort")
            if any(v.model for v in variants):
                required.add("--model")
            match = re.search(r"\b\d+\.\d+\.\d+(?:-[\w.]+)?", version)
            if (
                code
                or status
                or not match
                or not required.issubset(re.findall(r"--[a-z-]+", help_text))
            ):
                raise ValueError(
                    f"unsupported {provider} version or missing safety/setting flags; check --help"
                )
            self.version = f"{provider} {match[0]}"

    def authenticate(self, env: dict[str, str], root: Path) -> None:
        if self.subscription:
            if login(self.prefix, root) != "subscription":
                raise ValueError(
                    "No confirmed ChatGPT login in CODEX_HOME. Run codex login. API fallback disabled."
                )
            if not clean_session():
                raise ValueError(SESSION_REMEDY)
            env["CODEX_HOME"] = str(session_home())
        else:
            env[self.key] = os.environ[self.key]

    def call(
        self, prompt: str, model: str | None, effort: str | None, seconds: int
    ) -> tuple[str, Usage]:
        args = self.prefix + self.flags
        if model:
            args += ["--model", model]
        if effort:
            args += (
                ["--effort", effort]
                if self.direct
                else ["-c", f'model_reasoning_effort="{effort}"']
            )
        if self.provider == "codex":
            args += ["-"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = environment(root)
            self.authenticate(env, root)
            status, output = execute(args, root, env, seconds, prompt, stream=True)
            if status:
                raise ValueError("provider exited unsuccessfully")
        message, usage = events(self.provider, output)
        if self.provider == "codex":
            validate_settings(usage, model, effort)
        return message, usage

    def run(self, request: Request, workspace: Path, seconds: int) -> Reply:
        try:
            message, usage = self.call(request.prompt(), request.model, request.effort, seconds)
        except TimeoutError:
            return Reply(None, Usage(), "timeout")
        except (ValueError, TypeError, AttributeError, OSError, KeyError, RecursionError):
            return Reply(None, Usage(), "provider")
        try:
            raw: Any = parse_json(message)
            if (
                not isinstance(raw, dict)
                or set(raw) != {"edits"}
                or not isinstance(raw["edits"], dict)
                or any(v is not None and not isinstance(v, str) for v in raw["edits"].values())
                or SECRET.search(message)
            ):
                raise ValueError
            return Reply(raw["edits"], usage)
        except (TypeError, ValueError, RecursionError):
            return Reply(None, usage, "invalid_patch")
