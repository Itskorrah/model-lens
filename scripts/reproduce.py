"""Regenerate the four studies from packaged inputs, without any inference services."""

from __future__ import annotations

import argparse
import difflib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from modellens import __version__, load_bundle, monitor
from modellens.bundle import fresh_directory, verify_files
from modellens.serde import parse_json

ROOT = Path(__file__).resolve().parents[1]


def snapshot(folder: Path) -> dict:
    """Keep outcomes, routing decisions and denominators independent of clocks and paths."""
    experiments = {}
    for path in sorted(folder.rglob("run.json")):
        _, report = load_bundle(path.parent)
        experiments[path.parent.relative_to(folder).as_posix()] = {
            "test_id": report.test_id,
            "cases": next(iter(report.assessments.values())).metrics.cases,
            "search": [report.search.eligible, report.search.considered] if report.search else None,
            "policy": [report.policy.rule.label, report.policy.status] if report.policy else None,
            "systems": {
                name: {
                    "pass": a.metrics.passed,
                    "wins": a.paired.wins,
                    "lost": a.paired.regressions,
                    "critical": a.metrics.critical,
                    "accepted": a.accepted,
                    **{
                        key: a.metrics.resources[key]
                        for key in ("steps", "tokens", "review_rate")
                        if a.metrics.resources[key] is not None
                    },
                }
                for name, a in report.assessments.items()
            },
        }
    bike = folder / "bikeshare"
    study = parse_json((bike / "study.json").read_text(encoding="utf-8"))
    trend = bike / "trend"
    verify_files(trend, {"history.json", "report.html"})
    runs = [load_bundle(bike / w["period"])[0] for w in study["windows"]]
    history = monitor(runs, study["tracked"], max_drop=0.08, max_shift=0.2)
    if history.model_dump() != parse_json((trend / "history.json").read_text(encoding="utf-8")):
        raise ValueError("Monitoring results changed during verification")
    return {
        "version": __version__,
        "experiments": experiments,
        "alerts": {w.version: w.alerts for w in history.windows},
    }


def build(folder: Path, expect: Path | None) -> None:
    def execute(name, *args):
        result = subprocess.run(
            [sys.executable, *args, "--out", str(folder / name)],
            check=True,
            cwd=ROOT,
            stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        print("Built", name, flush=True)
        return result.stdout

    execute("migration", "examples/migration/verify.py")
    execute("directory", "-m", "modellens", "run", "examples/directory/suite.toml")
    execute("directory-improved", "examples/directory/improve.py")
    execute("directory-challenge", "examples/directory/challenge.py")
    workplace = execute("workplace", "examples/workplace/study.py")
    (folder / "workplace-study.json").write_text(workplace, encoding="utf-8", newline="\n")
    execute("bikeshare", "examples/bikeshare/study.py")
    record = snapshot(folder)
    (folder / "evidence.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    if expect and record != parse_json(expect.read_text(encoding="utf-8")):
        print(
            "".join(
                difflib.unified_diff(
                    expect.read_text(encoding="utf-8").splitlines(keepends=True),
                    (folder / "evidence.json")
                    .read_text(encoding="utf-8")
                    .splitlines(keepends=True),
                    fromfile="expected",
                    tofile="observed",
                )
            ),
            file=sys.stderr,
        )
        raise ValueError(
            "Study results differ from the reference. Run without --expect to inspect."
        )
    for name in ("NOTICE.md", "LICENSE"):
        shutil.copyfile(ROOT / name, folder / name)
    (folder / "README.txt").write_text(
        "Model Lens " + __version__ + " | Offline study results\n\n"
        "Start with migration/discovery/report.html, then migration/new-patterns/report.html.\n"
        "Open any report.html locally. Each run.json folder supports model-lens verify.\n"
        "Directory and workplace model outputs are replays. Other systems run locally.\n"
        "All cases are synthetic except the CC BY 4.0 Bike Sharing data (see NOTICE.md).\n"
        "These studies do not establish production safety. No legal advice or endorsement.\n"
        "Methods, source and notice links: https://github.com/Itskorrah/model-lens/tree/v"
        + __version__
        + "/docs\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Verified {len(record['experiments'])} experiments and one monitoring report.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expect", type=Path, help="Fail if stable outcomes differ")
    args = parser.parse_args()
    with fresh_directory(args.out) as path:
        build(path, args.expect)
