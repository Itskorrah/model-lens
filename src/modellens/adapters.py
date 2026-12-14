"""Explicit adapters for strict replay, trusted Python, and chat-completions APIs."""

from __future__ import annotations

import http.client
import re
import runpy
import ssl
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, model_validator

from .engine import PredictionError, System, validate_design
from .models import Amount, Case, Name, Prediction, Record, Request, Suite, SystemInfo, Text
from .serde import canonical, digest, file_hash, parse_json, read_lines

MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class _Common(Record):
    name: Name
    revision: Text
    notes: str = ""


class ReplayConfig(_Common):
    kind: Literal["replay"]
    file: str = Field(min_length=1)


class PythonConfig(_Common):
    kind: Literal["python"]
    file: str = Field(min_length=1)
    function: Name = "predict"


class ChatConfig(_Common):
    kind: Literal["chat"] = "chat"
    endpoint: str
    model: Text
    system_prompt: str = ""
    prompt: str = "{{input}}"
    temperature: float | None = Field(default=0.0, ge=0, le=2)
    max_tokens: int = Field(default=256, ge=1, le=1_000_000)
    token_field: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    seed: int | None = None
    response: Literal["text", "json"] = "text"
    timeout_s: float = Field(default=60, gt=0, le=600)
    input_per_million_usd: Amount | None = None
    output_per_million_usd: Amount | None = None

    @model_validator(mode="after")
    def valid(self) -> Self:
        url = urlsplit(self.endpoint)
        if (
            not url.hostname
            or url.scheme not in {"https", "http"}
            or not url.path.startswith("/")
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or url.port == 0
            or not self.endpoint.isascii()
            or re.search(r"[\s\\\x00-\x1f\x7f]", self.endpoint)
        ):
            raise ValueError("use a full endpoint URL without credentials, query or fragment")
        if url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("only loopback endpoints can use plain HTTP")
        if "{{input}}" not in self.prompt:
            raise ValueError("prompt must contain {{input}}")
        if (self.input_per_million_usd is None) != (self.output_per_million_usd is None):
            raise ValueError("supply both input and output prices or neither")
        return self


Adapter = Annotated[ReplayConfig | PythonConfig | ChatConfig, Field(discriminator="kind")]


class Experiment(Record):
    suite: Suite
    cases: str = Field(min_length=1)
    systems: list[Adapter] = Field(min_length=1)


@dataclass(frozen=True)
class Prepared:
    suite: Suite
    cases: list[Case]
    systems: list[System]
    config: Experiment


def _decode_reply(config: ChatConfig, body: bytes) -> Prediction:
    try:
        data = parse_json(body.decode("utf-8"))
        text = data["choices"][0]["message"]["content"]
        if not isinstance(text, str):
            raise ValueError("no text content")
        output = text
        if config.response == "json":
            try:
                output = parse_json(text)
            except (ValueError, RecursionError) as exc:
                raise PredictionError("invalid_output_json") from exc
        usage = data.get("usage") or {}
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        cost = None
        if (
            type(prompt) is int
            and type(completion) is int
            and config.input_per_million_usd is not None
            and config.output_per_million_usd is not None
        ):
            cost = (
                prompt * config.input_per_million_usd + completion * config.output_per_million_usd
            ) / 1_000_000
        return Prediction(
            output=output, input_tokens=prompt, output_tokens=completion, cost_usd=cost
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
    ) as exc:
        raise PredictionError("invalid_provider_response") from exc


def chat(config: ChatConfig, *, api_key: str | None = None) -> System:
    """Calling this SDK function explicitly authorizes the given endpoint. No redirects or retries."""
    url = urlsplit(config.endpoint)
    if api_key is not None and (not api_key or not api_key.isascii() or not api_key.isprintable()):
        raise ValueError("expected a non-empty printable API key")

    def predict(r: Request) -> Prediction:
        content = r.input if isinstance(r.input, str) else canonical(r.input)
        messages = []
        if config.system_prompt:
            messages.append({"role": "system", "content": config.system_prompt})
        messages.append({"role": "user", "content": config.prompt.replace("{{input}}", content)})
        payload: dict[str, Any] = {
            "model": config.model,
            "messages": messages,
            config.token_field: config.max_tokens,
        }
        if config.temperature is not None:
            payload["temperature"] = config.temperature
        if config.seed is not None:
            payload["seed"] = config.seed
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key is not None:
            headers["Authorization"] = "Bearer " + api_key
        client = (
            http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        )
        conn = client(str(url.hostname), url.port, timeout=config.timeout_s)
        try:
            conn.request("POST", url.path, body=canonical(payload).encode(), headers=headers)
            reply = conn.getresponse()
            if not 200 <= reply.status < 300:
                raise PredictionError(f"HTTP_{reply.status}")
            body = reply.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise PredictionError("response_too_large")
            return _decode_reply(config, body)
        except TimeoutError as exc:
            raise PredictionError("timeout") from exc
        except ssl.SSLError as exc:
            raise PredictionError("tls_error") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise PredictionError("connection_error") from exc
        finally:
            conn.close()

    return System(config.name, predict, config.revision, "chat", config.notes, digest(config))


def replay(config: ReplayConfig, path: Path, cases: Sequence[Case], repeats: int) -> System:
    """Join by (id, attempt), rejecting incomplete files, surplus rows and duplicate observations."""
    index: dict[tuple[str, int], Prediction | str] = {}
    for i, row in enumerate(read_lines(path), 1):
        case_id = row.pop("id", None)
        attempt = row.pop("attempt", 1)
        if type(attempt) is not int or not isinstance(case_id, str):
            raise ValueError(f"{path.name}: row {i} needs a case id and integer attempt")
        key = (case_id, attempt)
        if key in index:
            raise ValueError(f"{path.name}: duplicate id/attempt on row {i}")
        if "error" in row:
            if (
                set(row) != {"error"}
                or not isinstance(row["error"], str)
                or not re.fullmatch(r"[\w.-]{1,64}", row["error"])
            ):
                raise ValueError(f"{path.name}: use an error code alone on row {i}")
            index[key] = row["error"]
        else:
            try:
                index[key] = Prediction.model_validate(row)
            except ValidationError as exc:
                raise ValueError(f"{path.name}: invalid prediction on row {i}: {exc}") from exc
    expected = {(case.id, i) for case in cases for i in range(1, repeats + 1)}
    if expected != index.keys():
        raise ValueError(
            f"{path.name}: {len(expected - index.keys())} missing and {len(index.keys() - expected)} extra observations"
        )

    def predict(r: Request) -> Prediction:
        entry = index[r.id, r.attempt]
        if isinstance(entry, str):
            raise PredictionError(entry)
        return entry

    return System(config.name, predict, config.revision, "replay", config.notes, file_hash(path))


def _resolve(folder: Path, path: str) -> Path:
    target = (folder / path).resolve()
    if not target.is_relative_to(folder) or not target.is_file():
        raise ValueError("referenced files must be regular files inside the experiment folder")
    return target


def load_experiment(
    path: Path,
    *,
    check_only: bool = False,
    allow_code: bool = False,
    allow_chat: Sequence[str] = (),
    api_key: str | None = None,
) -> Prepared:
    """Validate all data and approvals before importing user code or sending any requests."""
    path = path.resolve()
    with path.open("rb") as source:
        config = Experiment.model_validate(tomllib.load(source))
    root = path.parent
    cases = []
    for i, row in enumerate(read_lines(_resolve(root, config.cases)), 1):
        try:
            cases.append(Case.model_validate(row))
        except ValidationError as exc:
            raise ValueError(f"invalid case at record {i}: {exc}") from exc
    infos = [SystemInfo(name=s.name, revision=s.revision, origin=s.kind) for s in config.systems]
    validate_design(config.suite, cases, infos, {})
    endpoints = {s.endpoint for s in config.systems if isinstance(s, ChatConfig)}
    if not check_only and not endpoints.issubset(set(allow_chat)):
        raise ValueError(
            "chat requires --allow-chat with each exact endpoint URL (network and billing opt-in)"
        )
    if api_key is not None and len(endpoints) != 1:
        raise ValueError("only supply an API key for exactly one endpoint")
    loaded: dict[str, System] = {}
    pending: list[tuple[PythonConfig, Path]] = []
    for spec in config.systems:
        if isinstance(spec, ChatConfig):
            loaded[spec.name] = chat(spec, api_key=api_key)
        elif isinstance(spec, ReplayConfig):
            loaded[spec.name] = replay(spec, _resolve(root, spec.file), cases, config.suite.repeats)
        else:
            source_path = _resolve(root, spec.file)
            if not allow_code and not check_only:
                raise ValueError("trusted Python adapters require --allow-code")
            pending.append((spec, source_path))
    for python_spec, source_path in pending:
        if check_only:
            continue
        fingerprint = digest({"file": file_hash(source_path), "function": python_spec.function})
        namespace = runpy.run_path(str(source_path))
        predictor: Callable[[Request], Prediction] = namespace.get(python_spec.function)  # type: ignore[assignment]
        if not callable(predictor):
            raise ValueError(f"{python_spec.name}: function not found")
        loaded[python_spec.name] = System(
            python_spec.name,
            predictor,
            python_spec.revision,
            "python",
            python_spec.notes,
            fingerprint,
        )
    return Prepared(
        config.suite, cases, [] if check_only else [loaded[s.name] for s in config.systems], config
    )
