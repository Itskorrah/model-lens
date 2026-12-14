"""Produce replayable, real read-only workflow traces from a local model and synthetic index."""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from modellens import (
    Case,
    ChatConfig,
    Citation,
    Document,
    Prediction,
    Request,
    Step,
    System,
    chat,
    evaluate,
    load_experiment,
)
from modellens.models import Suite
from modellens.serde import canonical, digest, file_hash

HERE = Path(__file__).parent
SERVICES = json.loads((HERE / "services.json").read_text(encoding="utf-8"))
INDEX = {s["id"]: s for s in SERVICES}
CATALOGUE = "\n".join(f"{s['id']}: {s['purpose']}" for s in SERVICES)


def lookup(key: str) -> Document:
    service = INDEX[key]
    return Document(id=key, text=f"{key}: {service['purpose']}, owner: {service['team']}")


def match(text: str) -> str:
    names = set(re.findall("[a-z]+", text.lower())) & INDEX.keys()
    return next(iter(names)) if len(names) == 1 else ""


def cases() -> list[Case]:
    rows = []
    for s in SERVICES:
        questions = [
            f"Who owns {s['id']}?",
            f"Which team handles {s['purpose']}?",
            f"I need the owner of the {s['id']} service.",
            f"Who looks after {s['purpose']}?",
            f"Who do I ask about {s['alias']}?",
            f"Which team supports {s['id'].upper()}?",
        ]
        for i, question in enumerate(questions):
            rows.append(
                Case(
                    id=f"ticket-{len(rows) + 1:02}",
                    input=question,
                    expected=s["team"],
                    split="tune" if i < 2 else "test",
                    sources=[s["id"]],
                    features={"reference": "named" if match(question) else "described"},
                    groups={
                        "form": "name" if i in (0, 2, 5) else "paraphrase" if i == 4 else "purpose"
                    },
                )
            )
    return rows


def systems(endpoint: str, model: str) -> list[System]:
    def llm(name, system, context):
        return chat(
            ChatConfig(
                name=name,
                revision="qwen-0.5b-q4-1",
                model=model,
                endpoint=endpoint,
                system_prompt=system,
                prompt=f"{context}\nQuestion: {{{{input}}}}\nAnswer:",
                seed=42,
                temperature=0.0,
                max_tokens=12,
            )
        )

    all_docs = [lookup(key) for key in INDEX]
    full = llm(
        "context",
        "Read the service records. Reply with only the one-word owner name. Copy its spelling exactly.",
        "\n".join(d.text for d in all_docs),
    )
    choose = llm(
        "selector",
        "Choose a service ID from the list for the requested task. Reply with only the lower-case service ID. No explanation.",
        CATALOGUE,
    )

    def context(r: Request) -> Prediction:
        p = full.predict(r)
        answer = str(p.output).strip()
        citations = [
            Citation(source=d.id, quote=answer)
            for d in all_docs
            if answer and d.text.endswith(": " + answer)
        ]
        return Prediction(
            output={"owner": answer, "raw": p.output},
            input_tokens=p.input_tokens,
            output_tokens=p.output_tokens,
            retrieved=all_docs,
            citations=citations,
            steps=[
                Step(name="read", detail="All eight records."),
                Step(name="generate", kind="model", detail="Return a team name."),
            ],
        )

    def by_key(r: Request, with_model: bool) -> Prediction:
        if with_model:
            response = choose.predict(r)
            key = str(response.output).strip().casefold()
            step = Step(name="select", kind="model", detail="Choose an ID from the public index.")
        else:
            key = match(str(r.input))
            response = Prediction(output=key, input_tokens=0, output_tokens=0)
            step = Step(name="match", detail="Match exactly one service name.")
        # The model can only supply a key to a local, read-only dictionary.
        found = key in INDEX
        owner = INDEX[key]["team"] if found else None
        return Prediction(
            output={"owner": owner, "raw": response.output},
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            retrieved=[lookup(key)] if found else [],
            citations=[Citation(source=key, quote=owner)] if found else [],
            steps=[
                step,
                Step(
                    name="read",
                    status="ok" if found else "denied",
                    detail=key if found else "No recognised service ID.",
                ),
            ],
        )

    return [
        System("context", context, full.revision, "chat", fingerprint=full.fingerprint),
        System(
            "selector",
            lambda r: by_key(r, True),
            choose.revision,
            "agent",
            fingerprint=choose.fingerprint,
        ),
        System("direct", lambda r: by_key(r, False), "names-1", "rules"),
    ]


def record(destination: Path, endpoint: str, model: str) -> None:
    if urlsplit(endpoint).hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Only local endpoints are accepted by this example")
    if destination.exists():
        raise FileExistsError("Choose a new capture folder")
    spec = tomllib.loads((HERE / "suite.toml").read_text(encoding="utf-8"))
    suite = Suite.model_validate(spec["suite"])
    run = evaluate(suite, cases(), systems(endpoint, model))
    if any(
        t.error or t.prediction.tokens is None for trials in run.trials.values() for t in trials
    ):
        raise RuntimeError("Incomplete capture, no replay files written")
    destination.mkdir(parents=True)
    (destination / "suite.toml").write_bytes((HERE / "suite.toml").read_bytes())
    (destination / "cases.jsonl").write_text(
        "".join(canonical(c) + "\n" for c in run.cases), encoding="utf-8", newline="\n"
    )
    for name, trials in run.trials.items():
        records = [{"id": t.case_id, **t.prediction.model_dump(exclude_none=True)} for t in trials]
        (destination / f"{name}.jsonl").write_text(
            "".join(canonical(r) + "\n" for r in records), encoding="utf-8", newline="\n"
        )
    load_experiment(destination / "suite.toml", check_only=True)
    metadata = {
        "model": model,
        "created_at": run.created_at,
        "catalogue": digest(SERVICES),
        "files": {p.name: file_hash(p) for p in sorted(destination.iterdir())},
    }
    (destination / "capture.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        "Recorded",
        len(run.cases),
        "cases and",
        sum(len(ts) for ts in run.trials.values()),
        "workflow traces.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", default="qwen-local")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    record(args.out, args.endpoint, args.model)
