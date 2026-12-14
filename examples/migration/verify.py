"""Execute the actual selected route, including dispatch, on new and shifted inputs."""

from __future__ import annotations

import argparse
from pathlib import Path

from modellens import Case, bind, evaluate, write_bundle
from modellens.demo import demo, make_cases, workflows


def challenge() -> list[Case]:
    # One-line jobs can also contain comments, quoted examples and unrelated clients.
    templates = [
        "client.fetch(key, @=17)  # timeout=2 for local runs",
        'client.fetch("timeout=4", @=18)',
        "cache.open(timeout=25); client.fetch(url, @=40)",
        "client.fetch(get_key(timeout=12), @=16)",
        "client.fetch(url, @=25)",
        'client.fetch("/path", @=15, retries=2)',
        'client.fetch(url, **{"@": 10})',
        "client.fetch(\n    key, @=45\n)",
    ]
    return [
        Case(
            id=f"challenge-{i}",
            input=s.replace("@", "timeout"),
            expected=s.replace("@", "timeout_s"),
            features={"layout": "module" if "\n" in s else "single"},
        )
        for i, s in enumerate(templates, 1)
    ]


def verify(out: Path) -> None:
    if out.exists():
        raise FileExistsError("Choose a fresh output folder")
    run = demo()
    selected = write_bundle(run, out / "discovery")
    if not selected.policy:
        raise RuntimeError("No policy selected")
    systems = workflows()
    routed = bind(selected.policy, systems)
    suite = run.suite.model_copy(update={"route_features": []})
    for name, cases in [
        ("same-patterns", make_cases((81, 102), tune_batches=0)),
        ("new-patterns", challenge()),
    ]:
        experiment = evaluate(
            suite.model_copy(update={"version": name}), cases, [systems[0], routed, systems[2]]
        )
        report = write_bundle(experiment, out / name)
        for system in ("reviewed", "routed", "syntax"):
            result = report.assessments[system]
            print(
                f"{name:14} {system:9} {result.metrics.passed}/{len(cases)} passed, "
                f"{result.paired.regressions} regressions, {result.metrics.resources['steps']:.3f} actions"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("lens-runs/migration"))
    verify(parser.parse_args().out)
