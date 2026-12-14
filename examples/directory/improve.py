"""Diagnose the recorded run, then evaluate a local search alternative under identical limits."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from modellens import (
    Citation,
    Document,
    Prediction,
    Request,
    Step,
    System,
    evaluate,
    load_experiment,
    write_bundle,
)
from modellens.serde import file_hash

HERE = Path(__file__).parent
SERVICES = json.loads((HERE / "services.json").read_text(encoding="utf-8"))


def terms(text: str) -> set[str]:
    # Fixed prefix matching handles some inflections. Alias fields are deliberately excluded.
    return {word[:5] for word in re.findall("[a-z]+", text.lower()) if len(word) >= 4}


def search(request: Request) -> Prediction:
    query = terms(str(request.input))
    hits = [(len(query & terms(row["id"] + " " + row["purpose"])), row) for row in SERVICES]
    score = max(n for n, _ in hits)
    matches = [row for n, row in hits if n == score and score > 0]
    match = matches[0] if len(matches) == 1 else None
    owner = match["team"] if match else None
    return Prediction(
        output={"owner": owner},
        input_tokens=0,
        output_tokens=0,
        steps=[
            Step(name="match", detail=f"{len(matches)} best matches"),
            Step(name="read", status="ok" if match else "denied"),
        ],
        retrieved=[
            Document(id=match["id"], text=f"{match['id']}: {match['purpose']}, owner: {owner}")
        ]
        if match
        else [],
        citations=[Citation(source=match["id"], quote=owner)] if match else [],
    )


def main(out: Path) -> None:
    prepared = load_experiment(HERE / "suite.toml")
    candidate = System(
        "search",
        search,
        "1",
        "rules",
        "Prefix overlap on ID and purpose, reject ties.",
        fingerprint=file_hash(Path(__file__)),
    )
    run = evaluate(prepared.suite, prepared.cases, [*prepared.systems, candidate])
    report = write_bundle(run, out)
    for name, assessment in report.assessments.items():
        m = assessment.metrics
        print(
            f"{name}: {m.passed}/{m.cases} pass, {m.resources['tokens']} mean tokens, "
            f"{assessment.paired.regressions} regressions"
        )
    print(report.policy or "No tuning policy qualified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("lens-runs/directory-improved"))
    main(parser.parse_args().out)
