"""Lossless, portable JSON and content identities."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel


def canonical(obj: object) -> str:
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def digest(obj: object) -> str:
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def file_hash(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = val
    return result


def _invalid(_: str) -> None:
    raise ValueError("non-finite number")


def parse_json(text: str) -> Any:
    result = json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid)
    # Also reject float overflow (1e999) and invalid Unicode surrogate code points.
    canonical(result).encode()
    return result


def read_lines(path: Path) -> list[dict[str, Any]]:
    records = []
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = parse_json(line)
                if not isinstance(row, dict):
                    raise ValueError("object required")
            except (ValueError, RecursionError) as exc:
                raise ValueError(f"{path.name}:{number}: expected one valid JSON object") from exc
            records.append(row)
    return records


def write_json(path: Path, value: object) -> None:
    path.write_text(canonical(value) + "\n", encoding="utf-8", newline="\n")
