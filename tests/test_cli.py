import json
import subprocess
import sys

import pytest

from modellens import (
    Case,
    Limits,
    Prediction,
    Suite,
    System,
    analyze,
    evaluate,
    load_bundle,
    write_bundle,
)
from modellens.bundle import fresh_directory
from modellens.cli import main
from modellens.serde import file_hash


def test_entry_points():
    for command in [["model-lens"], [sys.executable, "-m", "modellens"]]:
        result = subprocess.run([*command, "--version"], capture_output=True, check=True, text=True)
        assert result.stdout.strip() == "Model Lens 2.0.0b2"


def test_complete_cli(tmp_path, capsys):
    out = tmp_path / "demo"
    assert main(["demo", "-o", str(out), "--ci", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["decision"]["accepted"]
    summary = result["summary"]
    assert summary["search"]["considered"] == 9
    selected = summary["assessments"]["selected"]
    assert selected["metrics"]["passed"] == 75
    assert selected["metrics"]["resources"]["steps"] == 2.125
    assert selected["paired"]["wins"] == 5
    assert main(["verify", str(out), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verified"]
    assert main(["gate", str(out), "--target", "direct", "--json"]) == 1
    assert "regressions" in json.loads(capsys.readouterr().out)["failed"]
    assert main(["gate", str(out)]) == 0
    assert "PASS" in capsys.readouterr().out
    assert main(["route", str(out), "layout=module"]) == 0
    assert capsys.readouterr().out.strip() == "syntax"
    assert main(["route", str(out), "layout=single"]) == 0
    assert capsys.readouterr().out.strip() == "direct"
    assert main(["route", str(out)]) == 2
    assert main(["route", str(out), "layout"]) == 2
    assert main(["focus", str(out), "--regressions", "--target", "direct"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 25
    assert main(["focus", str(out)]) == 0
    failures = [json.loads(s) for s in capsys.readouterr().out.splitlines()]
    assert len(failures) == 5 and failures[0]["groups"]["pattern"] == "alias chain"
    assert main(["demo", "-o", str(out)]) == 2
    assert main(["verify", str(out)]) == 0


def test_init_run_compare_monitor(tmp_path, capsys):
    cfg = str(tmp_path / "suite" / "suite.toml")
    a, b, c, d = (str(tmp_path / k) for k in "abcd")
    assert main(["init", str(tmp_path / "suite")]) == 0
    assert main(["check", cfg]) == 0
    assert main(["run", cfg, "--ci", "-o", a]) == 0
    pred = tmp_path / "suite" / "candidate.jsonl"
    pred.write_text(pred.read_text().replace('"bug"', '"support"'))
    assert main(["run", cfg, "--ci", "-o", b]) == 1
    assert main(["compare", a, b, "--system", "candidate", "--ci", "-o", c]) == 1
    _, r = load_bundle(c)
    assert r.assessments["after"].paired.regressions == 2
    assert main(["monitor", a, b, "--system", "candidate", "--ci", "-o", d]) == 1
    assert (tmp_path / "d" / "history.json").is_file()
    assert "Pass rate declined" in capsys.readouterr().out
    assert main(["run", cfg, "--key-env", "MODEL_LENS_TEST_NONEXISTENT"]) == 2
    assert main(["route", a]) == 2
    assert main(["verify", d]) == 2


def test_no_private_payload_in_shared_summary(tmp_path, capsys):
    secret = "secret-demo-value"
    injection = "</script><img src='x' onerror='alert(1)'>"
    run = evaluate(
        Suite(name=secret, baseline=secret, notes=secret),
        [Case(id=secret, input=injection, expected=secret, groups={"cohort": secret})],
        [System(secret, lambda _: Prediction(output=secret), secret)],
    )
    out = tmp_path / "sample"
    write_bundle(run, out)
    assert injection not in (out / "report.html").read_text(encoding="utf-8")
    assert main(["share", str(out)]) == 0
    shared = capsys.readouterr().out
    assert secret not in shared and "System 1" in shared
    name = tmp_path / "shared.md"
    assert main(["share", str(out), "-o", str(name)]) == 0
    assert main(["share", str(out), "-o", str(name)]) == 2


def test_bundle_fails_closed(tmp_path):
    folder = tmp_path / "destination"
    with pytest.raises(RuntimeError), fresh_directory(folder):
        raise RuntimeError
    assert not folder.exists() and not list(tmp_path.iterdir())
    assert main(["demo", "--out", str(folder)]) == 0
    file = folder / "run.json"
    old = file_hash(file)
    text = file.read_text(encoding="utf-8").replace('"passed":true', '"passed":false', 1)
    file.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="integrity"):
        load_bundle(folder)
    manifest = folder / "SHA256SUMS"
    manifest.write_text(manifest.read_text().replace(old, file_hash(file)))
    with pytest.raises(ValueError, match="saved finding"):
        load_bundle(folder)
    manifest.write_text("a" * 64 + "  ../run.json\n")
    with pytest.raises(ValueError, match="unexpected"):
        load_bundle(folder)


def test_no_candidate_and_missing_groups(tmp_path):
    suite = Suite(name="gap", baseline="single", limits=Limits(max_group_gap=0.1, min_slice_size=1))
    cases = [
        Case(
            id=f"x{i}",
            input=i,
            expected=0,
            split="tune" if i < 2 else "test",
            groups={"type": str(i % 2)},
        )
        for i in range(4)
    ]
    run = evaluate(suite, cases, [System("single", lambda r: Prediction(output=r.input % 2), "1")])
    report = analyze(run)
    assert report.search.eligible == 0
    assert not report.assessments["single"].gates[-1].passed
    assert report.assessments["single"].gates[-1].actual == 1
    path = tmp_path / "gap"
    write_bundle(run, path)
    assert main(["gate", str(path)]) == 1
    assert main(["gate", str(path), "--target", "selected"]) == 1
