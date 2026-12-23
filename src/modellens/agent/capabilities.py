"""Passive CLI probes and fail-closed Codex argument negotiation."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .process import environment, execute

LEVELS = ("low", "medium", "high", "xhigh", "max")
STRATEGIES = (
    "Ultra delegation and Persistent sessions are incompatible with isolated single-agent attempts."
)


def session_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).resolve()


def clean_session() -> bool:
    home = session_home()
    return not any(
        (home / p).exists() for p in ("AGENTS.md", "AGENTS.override.md", "hooks.json")
    ) and not any(p.name != ".system" for p in (home / "skills").glob("*"))


SESSION_REMEDY = (
    "Use a dedicated CODEX_HOME with codex login and no personal guidance, hooks or skills"
)


def login(prefix: list[str], cwd: Path) -> str:
    env = environment(cwd)
    env["CODEX_HOME"] = str(session_home())
    code, message = execute([*prefix, "login", "status"], cwd, env, 10)
    if code:
        return "unavailable"
    if "logged in using chatgpt" in message.lower() or "logged in with chatgpt" in message.lower():
        return "subscription"
    return "api" if "api key" in message.lower() else "unknown"


def negotiate(
    flags: list[str], help_text: str, *, native: bool = False, subscription: bool = False
) -> tuple[list[str], bool]:
    available = set(re.findall(r"--[a-z-]+", help_text))
    args = flags.copy()
    overrides = "--config" in available
    if not overrides and "--effort" not in available:
        raise ValueError(
            "unsupported Codex version requires --effort or --config for effort control. Upgrade the CLI."
        )
    if overrides:
        for flag, setting in (
            ("--no-read-memories", "memories.use_memories=false"),
            ("--no-subagents", "features.multi_agent=false"),
            ("--web-search", 'web_search="disabled"'),
        ):
            if flag not in available:
                i = args.index(flag)
                args[i : i + (2 if flag == "--web-search" else 1)] = ["-c", setting]
        args += ["-c", 'forced_login_method="' + ("chatgpt" if subscription else "api") + '"']
    if native or subscription:
        args += ["--config", 'approval_policy="never"']
    missing = {f for f in args if f.startswith("--")} - available
    if missing:
        raise ValueError(
            "unsupported Codex isolation controls: "
            + ", ".join(sorted(missing))
            + ". Upgrade the CLI."
        )
    return args, "--effort" in available


def effort_levels(help_text: str) -> tuple[str, ...]:
    block = re.search(r"(?ms)^\s*--effort\b(.+?)(?=\n\s*(?:-\w,\s*)?--[a-z]|\Z)", help_text)
    if block and re.search(r"(?i)possible values|choices:|one of", block[1]):
        return tuple(level for level in LEVELS if re.search(rf"\b{level}\b", block[1].lower()))
    return LEVELS


def doctor() -> dict[str, Any]:
    from .runners import CLAUDE, CODEX

    report: dict[str, Any] = {
        "strategies": STRATEGIES,
        "git": bool(shutil.which("git")),
        "docker": False,
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("docker", "codex", "claude"):
            exe = shutil.which(name)
            item: dict[str, Any] = {"installed": bool(exe), "modes": []}
            if name != "docker":
                report[name] = item
            if not exe or exe.lower().endswith((".cmd", ".bat")):
                item["remedy"] = f"Install a native {name} executable on PATH."
                continue
            env = environment(root)
            try:
                if name == "docker":
                    status, os_type = execute(
                        [exe, "info", "--format", "{{.OSType}}"], root, env, 8
                    )
                    report["docker"] = status == 0 and os_type.strip() == "linux"
                    continue
                code, version = execute([exe, "--version"], root, env, 10)
                status, help_text = execute(
                    [exe, *(["exec"] if name == "codex" else []), "--help"], root, env, 10
                )
                match = re.search(r"\b\d+\.\d+\.\d+(?:-[\w.]+)?", version)
                if code or status or not match:
                    raise ValueError("Cannot identify CLI. Update the executable.")
                item.update(
                    version=match[0],
                    key_available=bool(
                        os.getenv("CODEX_API_KEY" if name == "codex" else "ANTHROPIC_API_KEY")
                    ),
                )
                if name == "codex":
                    item["login"] = login([exe], root)
                    if item["login"] == "subscription" and not clean_session():
                        item["subscription_remedy"] = SESSION_REMEDY
                    _, direct = negotiate(CODEX, help_text)
                    item["modes"] = ["structured"]
                    negotiate(CODEX, help_text, native=True)
                    item["modes"].append("native (requires Linux Docker)")
                    item["effort"] = "--effort" if direct else "model_reasoning_effort"
                else:
                    if any(f not in help_text for f in CLAUDE if f.startswith("--")):
                        raise ValueError(
                            "Missing Claude bare or tool isolation flags. Upgrade Claude Code."
                        )
                    item["modes"] = ["structured"]
                    item["effort"] = "--effort" if "--effort" in help_text else "unsupported"
                item["requestable_levels_model_dependent"] = (
                    effort_levels(help_text) if item["effort"] != "unsupported" else ()
                )
                if not item["key_available"] and item.get("login") != "subscription":
                    item["remedy"] = (
                        "Supply a provider API key or explicitly select a supported ChatGPT login."
                    )
            except (OSError, ValueError) as exc:
                item["remedy"] = (
                    str(exc) if isinstance(exc, ValueError) else "CLI probe failed or timed out."
                )
    if not report["docker"]:
        report["backend_remedy"] = "Start local Linux Docker and pre-pull your digest-pinned image."
    return report
