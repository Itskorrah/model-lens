"""Conservative single-scope prose edits. Numeric lines always use the pinned base."""

from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import PurePosixPath

from .contract import SECRET, Change, Config, Files, Profile, Variant, safe

OPTIONAL = "Optional: "
# Positive grammar, not a general Markdown or shell sanitiser.
PROSE = re.compile(r"(?:Prefer|Consider|Explain|Describe|Mention|Include|Use) [a-zA-Z ,]{8,160}\.")
SENSITIVE = re.compile(
    r"(?i)\b(?:always|must|only|never|not|do|except|unless|if|when|without|required?|all|every|avoid|safety|safe|security|permissions?|approv\w*|tests?|testing|checks?|verify|run|build|install|commands?|tools?|access|network|hooks?|mcp|plugins?|ignore|disable|allow|enable|bypass|credentials?|secrets?|shell|files?|delete|execute|code|git|scripts?|instructions?|rules?|polic\w*|protected|auth\w*)\b"
)


def kind(path: str) -> str:
    p = PurePosixPath(path)
    if p.name in {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md"}:
        return p.name
    if p.name == "SKILL.md" and any(
        x in "/" + path for x in ("/.agents/skills/", "/.claude/skills/", "/.codex/skills/")
    ):
        return "skill"
    if path == ".codex/config.toml" or path.endswith("/.codex/config.toml"):
        return "settings"
    return ""


def bounded_rewrite(original: str, replacement: str) -> bool:
    # Neither an authored nor a model-assisted replacement may introduce
    # new capabilities, command names, paths or imperative vocabulary.
    vocabulary = set(re.findall("[a-z]+", original.lower())) | {
        "prefer",
        "consider",
        "explain",
        "describe",
        "mention",
        "include",
        "the",
        "a",
        "an",
        "and",
        "or",
        "for",
        "of",
        "in",
        "each",
        "short",
        "shorter",
        "clear",
        "simple",
        "concise",
        "detailed",
        "explanation",
        "explanations",
        "changes",
        "summary",
        "summaries",
        "signed",
        "prose",
        "values",
        "examples",
        "response",
        "responses",
    }
    return set(re.findall("[a-z]+", replacement.lower())) <= vocabulary


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def offers(files: Files) -> list[Profile]:
    out: list[Profile] = []
    for path, body in sorted(files.items()):
        if (
            kind(path) in ("", "settings")
            or not body.endswith("\n")
            or "\r" in body
            or SECRET.search(body)
        ):
            continue
        lines = body.splitlines()
        seen: set[str] = set()
        fenced = False
        for i, line in enumerate(lines, 1):
            if line.startswith(("#", "---", ">", "<", " ", "-", "*")) or line.rstrip().endswith(
                ":"
            ):
                seen.clear()
            if line.lstrip().startswith(("\x60\x60\x60", "~~~")):
                fenced = not fenced
                seen.clear()
            prose = line.removeprefix(OPTIONAL)
            if fenced or not PROSE.fullmatch(prose) or SENSITIVE.search(prose):
                continue
            optional = line.startswith(OPTIONAL)
            if (optional and body.strip() != line) or line in seen:
                label = "optional" if optional else "duplicate"
                out.append(Profile(name=f"{label}-{len(out) + 1}", path=path, lines=[i]))
            seen.add(line)
    return out[:32]


def inventory(before: Files, after: Files) -> dict[str, Change]:
    return {
        p: Change(
            before=sha(before[p]) if p in before else None,
            after=sha(after[p]) if p in after else None,
        )
        for p in sorted(before.keys() | after.keys())
        if before.get(p) != after.get(p)
    }


def difference(before: Files, after: Files) -> str:
    parts = []
    for p in sorted(before.keys() | after.keys()):
        safe(p)
        if before.get(p) == after.get(p):
            continue
        for line in difflib.unified_diff(
            before.get(p, "").splitlines(True),
            after.get(p, "").splitlines(True),
            "a/" + p if p in before else "/dev/null",
            "b/" + p if p in after else "/dev/null",
        ):
            parts.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(parts)


def variants(config: Config, base: Files) -> tuple[list[Variant], dict[str, Files]]:
    allowed = {(p.path, p.lines[0]) for p in offers(base)}
    material = {"current": base}
    result = [
        Variant(
            name="current",
            model=config.model,
            effort=config.effort,
            instructions={p: sha(v) for p, v in base.items()},
        )
    ]
    for p in config.profiles:
        body = base.copy()
        changes = []
        reason = []
        if p.omit_skill:
            skill = p.omit_skill
            if kind(skill) != "skill" or skill not in body:
                raise ValueError("unknown skill")
            # Suppression is a runner setting, never a proposal to delete a file.
            if "<!-- model-lens: optional-skill -->" not in body[skill].splitlines():
                raise ValueError("skill must be explicitly marked optional")
            del body[skill]
            changes.append(f"Withhold skill {skill}")
            reason.append("Test skill contribution. May lose task-specific context.")
        if p.path:
            if any((p.path, i) not in allowed for i in p.lines):
                raise ValueError("only recognised optional or duplicate prose can change")
            lines = body[p.path].splitlines(True)
            for i in p.lines:
                optional = lines[i - 1].startswith(OPTIONAL)
                if p.replace:
                    if (
                        not optional
                        or not PROSE.fullmatch(p.replace)
                        or SENSITIVE.search(p.replace)
                        or not bounded_rewrite(lines[i - 1], p.replace)
                    ):
                        raise ValueError("only replace optional prose with a simple preference")
                    lines[i - 1] = OPTIONAL + p.replace + "\n"
                else:
                    lines[i - 1] = ""
                reason.append(
                    "Test an optional preference. May lose edge-case guidance."
                    if optional
                    else "Remove repeated prose. May reduce emphasis."
                )
                changes.append(f"{p.path} line {i}")
            body[p.path] = "".join(lines)
            if not body[p.path].strip():
                raise ValueError("keep non-empty instructions")
        model, effort = p.model or config.model, p.effort or config.effort
        for key, before, after in (
            ("model", config.model, model),
            ("effort", config.effort, effort),
        ):
            if before != after:
                changes.append(f"{key} {before or 'default'} → {after}")
                reason.append("Compare runner settings. Usage and latency may change.")
        material[p.name] = body
        patch = "" if p.omit_skill else difference(base, body)
        if len(patch) > 32000:
            raise ValueError("instruction patch too large")
        result.append(
            Variant(
                name=p.name,
                model=model,
                effort=effort,
                instructions={k: sha(v) for k, v in body.items()},
                patch=patch,
                changes=changes,
                reason=" ".join(dict.fromkeys(reason)),
            )
        )
    return result, material
