"""Exercise public commands and examples from a separate working directory."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from modellens import evaluate, load_bundle, load_experiment
from modellens.optimize import analyze
from modellens.serde import digest, file_hash

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
ml = pytest.mark.skipif(importlib.util.find_spec("sklearn") is None, reason="Install the ml extra")


def example(path, out):
    return subprocess.run(
        [sys.executable, str(EXAMPLES / path), "--out", str(out)],
        check=True,
        cwd=out.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        env={**os.environ, "PYTHONUTF8": "1"},
    ).stdout


def test_directory_captures_are_complete():
    folder = EXAMPLES / "directory"
    meta = json.loads((folder / "capture.json").read_text(encoding="utf-8"))
    assert (
        digest(json.loads((folder / "services.json").read_text(encoding="utf-8")))
        == meta["catalogue"]
    )
    for name, sha in meta["files"].items():
        assert file_hash(folder / name) == sha
    prepared = load_experiment(folder / "suite.toml")
    report = analyze(evaluate(prepared.suite, prepared.cases, prepared.systems))
    assert report.policy is None
    full = report.assessments["context"].metrics
    selector = report.assessments["selector"].metrics
    assert full.scores["recall_at_8"] == 1 and full.passed == 8
    assert full.diagnostics["answer_failed_after_hit"] == 24
    assert selector.diagnostics["retrieval_miss"] == 12 and selector.passed == 20
    assert selector.resources["tokens"] < full.resources["tokens"]


def test_directory_candidate_transfer(tmp_path):
    example("directory/improve.py", tmp_path / "better")
    example("directory/challenge.py", tmp_path / "fresh")
    first, report = load_bundle(tmp_path / "better")
    second, check = load_bundle(tmp_path / "fresh")
    assert report.policy.rule.primary == "search"
    assert report.assessments["selected"].metrics.passed == 31
    assert not {c.input for c in first.cases} & {c.input for c in second.cases}
    assert check.assessments["search"].metrics.passed == 17
    assert check.assessments["search"].slices[0].rate == 0.125
    assert check.assessments["search"].accepted


def test_bound_policy_example(tmp_path):
    out = tmp_path / "migration"
    example("migration/verify.py", out)
    for name, n in (("same-patterns", 30), ("new-patterns", 3)):
        _, report = load_bundle(out / name)
        assert report.assessments["routed"].metrics.passed == n
        assert report.assessments["routed"].accepted == (n == 30)


@pytest.mark.ml
@ml
def test_workplace_replay_and_training(tmp_path):
    from sklearn.metrics import f1_score

    folder = tmp_path / "study"
    values = json.loads(example("workplace/study.py", folder))
    run, r = load_bundle(folder)
    assert r.search.eligible == 0
    assert values["tfidf"]["full_pass"] == 44 and values["tfidf"]["critical_misses"] == 2
    assert values["guarded"]["critical_misses"] == 0 and values["guarded"]["review_requests"] == 20
    assert values["guided"]["full_pass"] == 26
    assert values["brief"]["full_pass"] == 19
    for name, result in r.assessments.items():
        test = {c.id: c.expected for c in run.cases if c.split == "test"}
        seen = [t for t in run.trials[name] if t.case_id in test]
        expected = [test[t.case_id] for t in seen]
        predicted = [t.prediction.output["queue"] for t in seen]
        assert result.classification.macro_f1 == pytest.approx(
            f1_score(expected, predicted, average="macro")
        )


@pytest.mark.ml
@ml
def test_ml_study_and_temporal_separation(tmp_path):
    folder = tmp_path / "bike"
    example("bikeshare/study.py", folder)
    result = json.loads((folder / "study.json").read_text(encoding="utf-8"))
    assert [result[k] for k in ("train", "tune", "test")] == [449, 91, 184]
    assert result["tracked"] == "moving-mean"
    assert len(result["windows"][-1]["alerts"]) == 2
    run, r = load_bundle(folder / "comparison")
    assert max(c.id for c in run.cases if c.split == "tune") < min(
        c.id for c in run.cases if c.split == "test"
    )
    assert r.assessments["moving-mean"].metrics.passed == 156
    assert r.assessments["logistic"].metrics.passed == 161
    for name, stats in result["metrics"].items():
        overall = stats["overall"]
        assert r.assessments[name].classification.counts == [
            [overall["tn"], overall["fp"], 0],
            [overall["fn"], overall["tp"], 0],
        ]
    assert all("cnt" not in case.input and "temp" not in case.input for case in run.cases)


@pytest.mark.ml
@ml
def test_features_do_not_use_current_weather_or_counts(monkeypatch):
    spec = importlib.util.spec_from_file_location("bike_study", EXAMPLES / "bikeshare/study.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "bike_study", module)
    spec.loader.exec_module(module)
    raw = module.load_data()[:10]
    before = module.prepare(raw)
    raw[8].update({"cnt": "10000", "temp": "-1", "weathersit": "4", "windspeed": "5", "hum": "12"})
    after = module.prepare(raw)
    assert before[1].high != after[1].high
    assert before[1].features == after[1].features
    assert before[2].features != after[2].features
