"""Public value objects. Systems receive Request, never Case."""

from __future__ import annotations

import math
import re
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")]
Text = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[^\p{Cc}]+$")]
Rate = Annotated[float, Field(ge=0, le=1)]
Amount = Annotated[float, Field(ge=0, le=1e15)]
Count = Annotated[int, Field(ge=0, le=10**12)]
Objective = Literal["quality", "cost_usd", "latency_ms", "tokens", "steps", "operating_usd"]
Origin = Literal["python", "rules", "agent", "ml", "chat", "replay", "simulation", "policy"]
CheckKind = Literal[
    "exact",
    "contains",
    "absent",
    "one_of",
    "schema",
    "retrieval",
    "citations",
    "tools_allowed",
    "tools_required",
    "sequence",
    "max_steps",
    "review",
    "custom",
]


class Record(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


def _check_schema(schema: JsonValue) -> None:
    """Only inline schemas. Evaluation must never resolve network or filesystem references."""

    def walk(node: JsonValue) -> None:
        if isinstance(node, dict):
            if {"$ref", "$dynamicRef", "$recursiveRef", "$id"} & node.keys():
                raise ValueError("use inline JSON Schema without references or identifiers")
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    if not isinstance(schema, dict):
        raise ValueError("schema checks need a JSON Schema object")
    walk(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError("invalid Draft 2020-12 schema") from exc


class Check(Record):
    """A pass condition. The empty pointer addresses the entire output."""

    kind: CheckKind
    title: Text | None = None
    path: str = ""
    value: JsonValue = None
    critical: bool = False
    k: int = Field(default=5, ge=1, le=10000)
    min_recall: Rate = 1.0

    @model_validator(mode="after")
    def validate_kind(self) -> Self:
        arg = self.value
        if self.path and (
            not self.path.startswith("/")
            or re.search("~(?![01])", self.path)
            or self.kind not in {"exact", "contains", "absent", "one_of", "schema"}
        ):
            raise ValueError("path must be a JSON Pointer for an output check")
        if self.kind == "schema":
            _check_schema(arg)
        elif self.kind in {"contains", "absent", "custom"}:
            if not isinstance(arg, str) or not arg.strip():
                raise ValueError(f"{self.kind} needs a non-empty string value")
        elif self.kind == "one_of":
            if not isinstance(arg, list) or not arg:
                raise ValueError("one_of needs a non-empty list")
        elif self.kind in {"tools_allowed", "tools_required", "sequence"}:
            if not isinstance(arg, list) or not all(isinstance(s, str) and s for s in arg):
                raise ValueError("tool checks need a list of tool names")
            if not arg and self.kind != "tools_allowed":
                raise ValueError("supply at least one tool name")
        elif self.kind == "max_steps":
            if type(arg) is not int or arg < 0:
                raise ValueError("max_steps needs a non-negative integer")
        elif self.kind == "review" and type(arg) is not bool:
            raise ValueError("review needs true or false")
        elif self.kind in {"retrieval", "citations"} and arg is not None:
            raise ValueError("put relevant document IDs in Case.sources")
        if self.kind != "retrieval" and (self.k != 5 or self.min_recall != 1.0):
            raise ValueError("k and min_recall only apply to retrieval")
        return self


class Case(Record):
    id: Name
    input: JsonValue
    expected: JsonValue = None
    split: Literal["tune", "test"] = "test"
    groups: dict[Name, Text] = Field(default_factory=dict)
    features: dict[Name, Text] = Field(default_factory=dict)
    sources: list[Text] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)

    @field_validator("sources")
    @classmethod
    def unique_sources(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("expected sources must be unique")
        return value


class Request(Record):
    id: Name
    input: JsonValue
    features: dict[Name, Text] = Field(default_factory=dict)
    attempt: int = Field(default=1, ge=1)


class Step(Record):
    """One observed action. A failed step can be followed by successful recovery."""

    name: Text
    kind: Literal["tool", "delegate", "retry", "model"] = "tool"
    status: Literal["ok", "error", "denied"] = "ok"
    agent: Text | None = None
    latency_ms: Amount | None = None
    detail: str | None = None


class Document(Record):
    id: Text
    text: str


class Citation(Record):
    source: Text
    quote: str = Field(min_length=1)


class Prediction(Record):
    """None means unobserved. Empty lists and numeric zero are measurements."""

    output: JsonValue
    latency_ms: Amount | None = None
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    cost_usd: Amount | None = None
    steps: list[Step] | None = None
    retrieved: list[Document] | None = None
    citations: list[Citation] | None = None
    review: bool | None = None

    @model_validator(mode="after")
    def unique_documents(self) -> Self:
        ids = [doc.id for doc in self.retrieved or []]
        if len(ids) != len(set(ids)):
            raise ValueError("retrieved documents must have unique IDs")
        return self

    @property
    def tokens(self) -> int | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens


class Limits(Record):
    """All configured limits are conjunctive and missing measurements fail closed."""

    min_pass_rate: Rate = 0.90
    max_drop: Rate = 0.0
    max_regressions: Count | None = None
    min_delta_lower: float | None = Field(default=None, ge=-1, le=1)
    max_slice_drop: Rate | None = None
    max_group_gap: Rate | None = None
    min_macro_f1: Rate | None = None
    min_slice_size: int = Field(default=5, ge=1)
    min_cases: int = Field(default=1, ge=1)
    max_cost_usd: Amount | None = None
    max_p95_ms: Amount | None = None
    max_steps: Amount | None = None
    max_tokens: Amount | None = None
    max_review_rate: Rate | None = None
    max_operating_usd: Amount | None = None


Label = Text | int | bool


class Classification(Record):
    """An explicit label universe keeps confusion matrices comparable across runs."""

    labels: list[Label] = Field(min_length=2, max_length=100)
    path: str = ""
    positive: Label | None = None

    @model_validator(mode="after")
    def validate_labels(self) -> Self:
        if self.path and (not self.path.startswith("/") or re.search("~(?![01])", self.path)):
            raise ValueError("classification.path must be a JSON Pointer")
        if len(set(self.labels)) != len(self.labels) or len({type(v) for v in self.labels}) != 1:
            raise ValueError("supply distinct labels of the same type")
        if self.positive is not None and self.index(self.positive) is None:
            raise ValueError("positive must be one of the declared labels")
        return self

    def index(self, label: object) -> int | None:
        if type(label) is type(self.labels[0]) and label in self.labels:
            return self.labels.index(label)
        return None


class Suite(Record):
    name: Text
    baseline: Name
    version: Text = "1"
    repeats: int = Field(default=1, ge=1, le=100)
    checks: list[Check] = Field(default_factory=lambda: [Check(kind="exact")])
    limits: Limits = Field(default_factory=Limits)
    classification: Classification | None = None
    objective: Objective = "quality"
    route_features: list[Name] = Field(default_factory=list, max_length=16)
    min_route_cases: int = Field(default=5, ge=1)
    review_usd: Amount | None = None
    notes: str = ""

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        if len(set(self.route_features)) != len(self.route_features):
            raise ValueError("route_features must be unique")
        if self.limits.min_macro_f1 is not None and self.classification is None:
            raise ValueError("min_macro_f1 requires a classification label set")
        needs_review = (
            self.objective == "operating_usd" or self.limits.max_operating_usd is not None
        )
        if needs_review and self.review_usd is None:
            raise ValueError("operating_usd needs review_usd")
        return self


class SystemInfo(Record):
    name: Name
    revision: Text
    origin: Origin = "python"
    notes: str = ""
    fingerprint: str | None = None


class Finding(Record):
    kind: CheckKind
    passed: bool
    title: Text
    reason: str
    critical: bool = False
    metrics: dict[Name, float] = Field(default_factory=dict)

    @field_validator("metrics")
    @classmethod
    def finite(cls, value: dict[str, float]) -> dict[str, float]:
        if any(not math.isfinite(v) for v in value.values()):
            raise ValueError("metrics must be finite")
        return value


class Trial(Record):
    case_id: Name
    attempt: int = Field(ge=1)
    prediction: Prediction | None = None
    error: Text | None = None
    findings: list[Finding] = Field(default_factory=list)
    timing: Literal["wall", "reported", "unknown"] = "unknown"

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.error is None:
            if self.prediction is None or not self.findings:
                raise ValueError("successful execution requires a prediction and findings")
        elif self.prediction is not None or self.findings:
            raise ValueError("error trials cannot have a prediction or findings")
        return self

    @property
    def passed(self) -> bool:
        return self.error is None and all(f.passed for f in self.findings)

    @property
    def critical(self) -> bool:
        return any(f.critical and not f.passed for f in self.findings)


class Run(Record):
    format_version: Literal[1] = 1
    lens_version: Text
    created_at: Text
    suite: Suite
    cases: list[Case]
    systems: list[SystemInfo]
    trials: dict[Name, list[Trial]]
    parent_ids: list[str] = Field(default_factory=list)
