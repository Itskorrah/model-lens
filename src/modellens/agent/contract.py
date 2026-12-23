"""The v1 experiment and observation contracts. No executable adapter imports."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Self

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from ..models import Amount, Count, Limits, Name, Record, Text
from ..serde import digest

Revision = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
Phase = Literal["tune", "test"]
Files = dict[str, str]
PathList = Annotated[list[str], Field(min_length=1, max_length=100)]
SECRET = re.compile(
    r"(?i)(?:-----BEGIN .*PRIVATE KEY|(?:password|secret|api[_-]?key|token)\s*[:=]\s*['\"]?\S{5,}|bearer\s+\S+|(?:sk-|gh[pousr]_|github_pat_|AKIA)[\w-]{10,}|[a-z]:\\users\\|/(?:home|Users)/[^/]+/)"
)


def safe(path: str) -> str:
    # One portable spelling, including on case-insensitive Windows volumes.
    if len(path) > 200 or any(
        not re.fullmatch(r"[A-Za-z0-9_.@+-]+", part)
        or part.endswith(".")
        or part.lower() in {".git", ".model-lens", "lens-runs", ".env", ".ssh", ".aws"}
        or part.lower().startswith(".env.")
        or part.lower().endswith((".key", ".pem", ".pfx"))
        or re.fullmatch(r"(?i:con|prn|aux|nul|com\d|lpt\d)", part.split(".")[0])
        for part in path.split("/")
    ):
        raise ValueError("unsafe or unsupported relative path")
    return path


def paths(names: list[str]) -> None:
    keys = {safe(p).lower() for p in names}
    if len(keys) != len(names) or any(k.startswith(p + "/") for k in keys for p in keys):
        raise ValueError("duplicate or conflicting paths")


class Check(Record):
    argv: Annotated[list[Text], Field(min_length=1, max_length=32)]
    success: Text
    failure: Text
    count: int = Field(ge=1, le=100000)


class Task(Record):
    version: Literal[1]
    id: Name
    base: Revision
    fix: Revision | None = None
    description: str = Field(min_length=8, max_length=4096)
    family: Name
    group: Name = "general"
    split: Phase
    files: PathList
    edit: PathList
    protected: PathList
    target: Check
    regression: Check
    timeout: int = Field(default=60, ge=1, le=600)
    critical: bool = False
    reviewed: bool = False
    manual: Text | None = None

    @model_validator(mode="after")
    def validate_task(self) -> Self:
        paths(self.files + self.protected + [p for p in self.edit if p not in self.files])
        paths(self.edit)
        if self.target.argv == self.regression.argv:
            raise ValueError("use independent target and regression commands")
        if self.reviewed and (
            self.description.startswith("REVIEW") or (self.fix is None) == (self.manual is None)
        ):
            raise ValueError(
                "write a description and provide exactly one reference fix or manual validation note"
            )
        if self.fix == self.base or not self.description.strip():
            raise ValueError("invalid base or task description")
        return self


class Profile(Record):
    name: Name
    # Optional line numbers refer to the immutable revision, never a previous overlay.
    path: str | None = None
    lines: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list, max_length=32)
    replace: Text | None = None
    omit_skill: str | None = None
    model: Name | None = None
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.omit_skill is not None:
            safe(self.omit_skill)
            if self.path or self.model or self.effort:
                raise ValueError("isolate one optional skill per profile")
        if len(set(self.lines)) != len(self.lines):
            raise ValueError("duplicate line number")
        if self.path is not None:
            safe(self.path)
        if bool(self.path) != bool(self.lines) or (self.replace and len(self.lines) != 1):
            raise ValueError("specify path with lines, one line for replacement")
        if self.name in ("selected", "current"):
            raise ValueError("reserved profile name")
        return self


class Price(Record):
    version: Literal[1]
    source: Text
    model: Name
    input: Amount
    cached: Amount
    output: Amount


class Config(Record):
    mode: Literal["structured", "native"] = "structured"
    auth: Literal["api", "subscription"] = "api"
    experiment: Literal["confirm", "explore"] = "confirm"
    prices: list[Price] = Field(default_factory=list, max_length=8)
    strategy: Literal["standard", "ultra", "persistent"] = "standard"

    version: Literal[1]
    guidance: Revision
    provider: Literal["codex", "claude", "fixture", "replay"] = "codex"
    model: Name | None = None
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    image: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}$")] | None = (
        None
    )
    profiles: list[Profile] = Field(default_factory=list, max_length=7)
    repeats: int = Field(default=1, ge=1, le=10)
    seed: int = Field(default=17, ge=0, le=2**31)
    objective: Literal[
        "quality", "cost_usd", "tokens", "latency_ms", "estimated_usd", "balanced"
    ] = "quality"
    min_gain: float = Field(default=0.0, ge=0)
    limits: Limits = Field(
        default_factory=lambda: Limits(min_cases=5, max_regressions=0, min_delta_lower=0)
    )
    retries: int = Field(default=0, ge=0, le=2)
    seconds: int = Field(default=120, ge=1, le=1800)
    max_tokens: int | None = Field(default=None, ge=1)
    budget_usd: Amount | None = None

    @model_validator(mode="after")
    def supported(self) -> Self:
        if self.strategy != "standard":
            raise ValueError(
                f"{self.strategy} is a separate strategy. Delegation and persistent state are unavailable under isolation"
            )
        if self.auth == "subscription" and self.provider != "codex":
            raise ValueError("subscription requires Codex")
        if self.mode == "native" and self.provider not in {"fixture", "codex"}:
            raise ValueError("native workspace support requires Codex or fixture")
        if len({p.model for p in self.prices}) != len(self.prices):
            raise ValueError("duplicate pricing model")
        if self.budget_usd is not None:
            raise ValueError("a hard financial ceiling cannot be guaranteed by these CLIs")
        if any(
            getattr(self.limits, k) is not None
            for k in ("min_macro_f1", "max_review_rate", "max_operating_usd")
        ):
            raise ValueError("classification and review limits do not apply")
        if len({p.name for p in self.profiles}) != len(self.profiles):
            raise ValueError("duplicate profile")
        return self


class Variant(Record):
    name: Name
    model: Name | None
    effort: str | None
    instructions: dict[str, Revision]
    patch: str = ""
    reason: str = "Frozen guidance"
    changes: list[str] = Field(default_factory=list)

    @property
    def identity(self) -> str:
        return digest([self.instructions, self.model, self.effort])


class Design(Record):
    config: Config
    tasks: list[Task] = Field(min_length=1, max_length=128)
    variants: list[Variant] = Field(min_length=2, max_length=8)
    backend: Literal["docker", "trusted", "replay"]
    runtime: Text
    adapter: Text
    calibration: Revision
    private: bool = False
    diagnostic: bool = False
    reused: bool = False

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if self.config.mode == "native" and self.backend != "docker":
            raise ValueError("Native development and grading require Docker")
        for seq in (
            [t.id for t in self.tasks],
            [t.fix for t in self.tasks if t.fix],
            [" ".join(t.description.casefold().split()) for t in self.tasks],
            [v.identity for v in self.variants],
        ):
            if len(set(seq)) != len(seq):
                raise ValueError("duplicate task, fix, input or no-op profile")
        if [v.name for v in self.variants] != ["current", *[p.name for p in self.config.profiles]]:
            raise ValueError("profile mismatch")
        for v in self.variants:
            paths(list(v.instructions))
            if len(v.patch) > 32000:
                raise ValueError("oversized instruction patch")
        groups: dict[str, str] = {}
        for t in self.tasks:
            if not t.reviewed or groups.setdefault(t.family.casefold(), t.split) != t.split:
                raise ValueError("unreviewed task or family crosses splits")
        for v in self.variants:
            for t in self.tasks:
                if {p.lower() for p in v.instructions} & {
                    p.lower() for p in t.files + t.edit + t.protected
                }:
                    raise ValueError("guidance overlaps task paths")
        if (self.backend == "replay") != (self.config.provider == "replay") or SECRET.search(
            self.model_dump_json()
        ):
            raise ValueError("invalid replay mode or potentially sensitive input")
        return self

    def variant(self, name: str) -> Variant:
        for item in self.variants:
            if item.name == name:
                return item
        raise ValueError("unknown profile")


class Event(Record):
    kind: Literal["command", "read", "write", "test", "explore", "compact", "delegate"]
    program: Text
    ms: Amount | None
    ok: bool
    paths: list[str] = Field(default_factory=list, max_length=10)


class Usage(Record):
    effort: Name | None = None
    events: list[Event] | None = Field(default=None, max_length=128)

    input: Count | None = None
    output: Count | None = None
    cached: Count | None = None
    writing: Count | None = None
    reasoning: Count | None = None
    usd: Amount | None = None
    estimate: Amount | None = None
    actions: list[Literal["read", "edit", "delete", "tool"]] | None = Field(
        default=None, max_length=256
    )
    model: Name | None = None

    @model_serializer(mode="wrap")
    def serialise(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # The v1 tuning lock hashes each call. Preserve its exact shape on Pydantic 2.10+.
        data: dict[str, Any] = handler(self)
        for key in ("effort", "events"):
            if data.get(key) is None:
                data.pop(key, None)
        return data

    def tokens_in(self, provider: str) -> int | None:
        if self.input is None:
            return None
        if provider == "claude":
            if self.writing is None or self.cached is None:
                return None
            return self.input + self.cached + self.writing
        return self.input


class Result(Record):
    status: Literal["passed", "assertion", "setup", "discovery", "timeout"]
    count: Count | None
    ms: Amount


class Change(Record):
    before: Revision | None
    after: Revision | None

    @model_validator(mode="after")
    def different(self) -> Self:
        if self.before == self.after:
            raise ValueError("unchanged file in edit inventory")
        return self


class Attempt(Record):
    task: Name
    profile: Name
    repeat: Count
    variant: Revision
    status: Literal[
        "graded", "policy", "invalid_patch", "provider", "timeout", "infrastructure", "budget"
    ]
    calls: list[Usage] = Field(min_length=1, max_length=3)
    checks: list[Result] = Field(default_factory=list, max_length=2)
    ms: Amount
    lines: Count = 0
    changes: dict[str, Change] = Field(default_factory=dict, max_length=100)
    truncated: bool = False
    diff: str = Field(default="", max_length=24000)
    request: Revision

    @property
    def passed(self) -> bool:
        return (
            self.status == "graded"
            and len(self.checks) == 2
            and all(c.status == "passed" for c in self.checks)
        )

    def tokens_in(self, provider: str) -> int | None:
        values = [call.tokens_in(provider) for call in self.calls]
        return None if None in values else sum(v for v in values if v is not None)

    def total(self, key: str) -> float | None:
        values = [getattr(c, key) for c in self.calls]
        return None if None in values else float(sum(values))

    @property
    def invalid(self) -> bool:
        return self.status != "graded" or any(
            c.status not in ("passed", "assertion") for c in self.checks
        )


class Lock(Record):
    name: Name | None
    identity: Revision | None
    reasons: dict[Name, str]
    tuning: Revision


class Evidence(Record):
    version: Literal[1, 2] = 2
    design: Design
    attempts: list[Attempt]
    lock: Lock | None
    cap: int = Field(ge=1, le=10000)
    stopped: Literal["attempts", "tokens", "unknown billing", "cancelled"] | None = None
    created: Text
