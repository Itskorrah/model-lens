"""Test the fixed search candidate on a new set of questions. No policy fitting here."""

from __future__ import annotations

import argparse
import csv
import json
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from improve import search
from record import HERE, INDEX, match, systems

from modellens import Case, Suite, System, evaluate, write_bundle
from modellens.adapters import ReplayConfig, replay
from modellens.serde import canonical, file_hash


def challenge() -> list[Case]:
    with (HERE / "challenge.tsv").open(encoding="utf-8") as source:
        questions = list(csv.DictReader(source, delimiter="\t"))
    return [
        Case(
            id=q["id"],
            input=q["message"],
            expected=INDEX[q["service"]]["team"],
            features={"reference": "named" if match(q["message"]) else "described"},
            sources=[q["service"]],
            groups={"form": q["style"]},
        )
        for q in questions
    ]


def study(out: Path, endpoint: str | None = None) -> None:
    cfg = tomllib.loads((HERE / "suite.toml").read_text(encoding="utf-8"))["suite"]
    suite = Suite.model_validate(
        {**cfg, "name": "Directory follow-up", "version": "2", "route_features": []}
    )
    data = challenge()
    if endpoint:
        if urlsplit(endpoint).hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Only local model endpoints are allowed")
        if out.exists():
            raise FileExistsError("Choose a new output folder")
        run = evaluate(suite, data, systems(endpoint, "qwen-local")[:2])
        if any(t.error for trials in run.trials.values() for t in trials):
            raise RuntimeError("Incomplete local recording")
        out.mkdir(parents=True)
        for name, trials in run.trials.items():
            rows = [{"id": t.case_id, **t.prediction.model_dump(exclude_none=True)} for t in trials]
            (out / f"{name}.jsonl").write_text(
                "".join(canonical(row) + "\n" for row in rows), encoding="utf-8", newline="\n"
            )
        meta = {
            "created_at": run.created_at,
            "questions": file_hash(HERE / "challenge.tsv"),
            "files": {p.name: file_hash(p) for p in sorted(out.iterdir())},
        }
        (out / "capture.json").write_text(
            json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        return
    recordings = HERE / "challenge"
    manifest = json.loads((recordings / "capture.json").read_text(encoding="utf-8"))
    if manifest["questions"] != file_hash(HERE / "challenge.tsv"):
        raise ValueError("Questions differ from captured inputs")
    candidates = []
    for name in ("context", "selector"):
        path = recordings / f"{name}.jsonl"
        if file_hash(path) != manifest["files"][path.name]:
            raise ValueError("Recording hash mismatch")
        candidates.append(
            replay(
                ReplayConfig(kind="replay", file=path.name, name=name, revision="qwen-0.5b-q4-1"),
                path,
                data,
                1,
            )
        )
    candidates.append(
        System("search", search, "1", "rules", fingerprint=file_hash(HERE / "improve.py"))
    )
    report = write_bundle(evaluate(suite, data, candidates), out)
    for name, a in report.assessments.items():
        print(name, a.metrics.passed, a.paired.regressions, {s.value: s.rate for s in a.slices})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--endpoint", help="Record new local responses into --out instead of replaying"
    )
    args = parser.parse_args()
    study(args.out, args.endpoint)
