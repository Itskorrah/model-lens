"""Exercise the real subprocess and malformed or incomplete evidence."""

import ast
import json
import subprocess
import sys

import pytest

from modellens.audit import plan, probe, run
from modellens.audit.cli import EXAMPLE
from modellens.cli import main


def git(root, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "user.name=Lens",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=root,
    )


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    git(root, "init", "-q")
    for path, body in EXAMPLE.items():
        (root / path).write_bytes(body)
    return root


def test_real_gap_roundtrip(repo, tmp_path, capsys):
    out = tmp_path / "report"
    assert main(["audit", str(repo), "--ci", "--json", "-o", str(out)]) == 1
    info = json.loads(capsys.readouterr().out)
    assert info == json.loads((out / "audit.json").read_bytes())
    assert [x["status"] for x in info["findings"]] == ["caught", "gap"]
    assert "Test improvement verified" in (out / "report.html").read_text(encoding="utf8")
    assert plan.files(repo) == EXAMPLE
    git(repo, "apply", str(out / "test-01.patch"))
    assert main(["audit", str(repo), "--ci", "--no-patches", "-o", str(tmp_path / "after")]) == 0
    assert main(["try", "-o", str(out)]) == 2


def test_custom_boundary_test(repo, tmp_path):
    (repo / "orders.py").write_text("def overdue(days):\n    return days > 30\n")
    (repo / "test_orders.py").write_text(
        "from orders import overdue\ndef test_old():\n    assert overdue(40)\n"
    )
    proposed = tmp_path / "test_boundary.py"
    args = ["audit", str(repo), "--extra-test", str(proposed), "--deep", "--ci", "-o"]
    proposed.write_bytes(
        b"from orders import overdue\ndef test_day():\n    assert not overdue(30)\n"
    )
    generated = tmp_path / "auto"
    assert main(["audit", str(repo), "-o", str(generated)]) == 0
    git(repo, "apply", "--check", str(generated / "test-01.patch"))
    assert b"assert overdue(30) is False" in (generated / "test-01.patch").read_bytes()
    out = tmp_path / "good"
    assert main([*args, str(out)]) == 1
    git(repo, "apply", "--check", str(out / "test-01.patch"))
    assert not (repo / "tests").exists()
    proposed.write_bytes(b"from orders import overdue\ndef test_day():\n    assert overdue(30)\n")
    assert main([*args, str(tmp_path / "bad")]) == 1
    assert not (tmp_path / "bad" / "test-01.patch").exists()


def test_git_selection_and_history(repo, capsys):
    (repo / ".env").write_text("secret")
    (repo / ".gitignore").write_text(".hidden\n")
    (repo / ".hidden").write_text("ignored")
    git(repo, "add", "orders.py", "test_orders.py")
    git(repo, "commit", "-qm", "first")
    assert main(["audit", str(repo), "--plan"]) == 0
    assert "Initial Python" in capsys.readouterr().out
    (repo / "orders.py").write_text("def receipt(event):\n    return event.get('x')\n")
    data = plan.files(repo)
    assert ".env" not in data and ".hidden" not in data
    assert plan.scope(repo, data, "HEAD", [])[1] == {"orders.py": {2}}
    assert plan.scope(repo, data, None, ["orders.py:2", "orders.py:3"])[1] == {"orders.py": {2, 3}}
    assert plan.scope(repo, data, None, ["orders.py"])[1] == {"orders.py": None}
    git(repo, "commit", "-qam", "fix refund")
    assert main(["history", str(repo)]) == 0
    assert "fix refund" in capsys.readouterr().out
    assert main(["history", str(repo), "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2
    assert main(["audit", str(repo), "--json", "--plan"]) == 0
    assert json.loads(capsys.readouterr().out)["candidates"] == 1
    with pytest.raises(ValueError):
        plan.scope(repo, data, "--help", [])
    with pytest.raises(ValueError):
        plan.files(repo.parent)


@pytest.mark.parametrize(
    "args",
    [
        ["--file", "../x.py"],
        ["--file", "orders.py:9000"],
        ["--test", "missing.py::test"],
        ["--limit", "0"],
        ["--python", "missing-venv"],
        ["--extra-test", "no.txt"],
    ],
)
def test_bad_input(repo, args):
    assert main(["audit", str(repo), "--plan", *args]) == 2


def test_blocked_and_partial(repo, tmp_path):
    p = repo / "test_orders.py"
    out = tmp_path / "out"
    p.write_text("import no_such_fixture_for_lens\n")
    assert main(["audit", str(repo), "-o", str(out)]) == 2
    assert json.loads((out / "audit.json").read_bytes())["status"] == "blocked"
    p.write_text("def test_bad():\n    assert False\n")
    assert main(["audit", str(repo), "-o", str(tmp_path / "failed")]) == 2
    p.write_text("import pytest\ndef test_other(): pass\ndef test_skipped(): pytest.skip()\n")
    assert main(["audit", str(repo), "--ci", "-o", str(tmp_path / "unreached")]) == 2
    info = json.loads((tmp_path / "unreached" / "audit.json").read_bytes())
    assert info["unreached"] == 2 and len(info["skipped"]) == 1
    p.write_text(
        "from orders import receipt\ndef test_output():\n    receipt({'units':3})['units']+1\n"
    )
    assert (
        main(["audit", str(repo), "--limit", "1", "--ci", "-o", str(tmp_path / "exception")]) == 2
    )


def test_observer_and_limits(monkeypatch):
    observer = probe.Observer([])

    class Thing:
        units = 0

    obj = Thing()
    obj.units = 2
    observer.current = "id"
    observer.capture({"n": 1, "a": {"refund": True}, "obj": obj, "_hidden": 1, "text": "private"})
    assert observer.observed == {"id": {"n": 1, "a['refund']": True, "obj.units": 2}}

    def timeout(*args):
        raise TimeoutError("out of time")

    monkeypatch.setattr(run, "execute", timeout)
    assert (
        "time" in run.trial(EXAMPLE, sys.executable, ["orders.py"], ["test_orders.py"], 1)["error"]
    )
    r, _ = run.audit(EXAMPLE, sys.executable, [], [], 1, 2, 0, 1)
    assert r["status"] == "blocked" and r["budget_exhausted"]
    assert (
        run.classify({"hits": {"x": ["a"]}, "nodes": ["b"], "exit": 0}, ["a"], "x")
        == "inconclusive"
    )


def test_proposals_keep_nested_folder_case():
    assert (
        run.proposal_path({}, ["Tests/unit/test_rules.py::test_sign"], "test_new.py")
        == "Tests/unit/test_new.py"
    )
    assert run.proposal_path({}, ["test_x.py"], "test_new.py") == "tests/test_new.py"


def test_unicode_operators_and_fields():
    b = "def f(café):\n    return (café >= 2 and café != 8) or False, café + 1, café * 2, café - 8, café is not None, café < 2 < 8, x.get('bad key')\n".encode()
    opts = plan.changes("x.py", b, {2})
    assert {c.original for c in opts} == {">=", "and", "!=", "or", "False", "+", "*", "-", "is not"}
    for c in opts:
        ast.parse(c.edit(b))
    assert plan.changes("x.py", b, {1}) == []
    assert plan.tests(EXAMPLE, {"orders.py"}, ["test_orders.py"]) == ["test_orders.py"]


def test_install_skill(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    assert main(["install-skill"]) == 0
    path = tmp_path / "skills/model-lens/SKILL.md"
    original = path.read_bytes()
    path.write_bytes(b"custom")
    assert main(["install-skill"]) == 2
    assert main(["install-skill", "--force"]) == 0
    assert path.read_bytes() == original


def test_example(tmp_path):
    assert main(["try", "-o", str(tmp_path / "demo")]) == 0
    assert (tmp_path / "demo" / "test-01.patch").is_file()


def test_local_evidence(tmp_path, monkeypatch, capsys):
    import sqlite3

    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    args = ["evidence", str(tmp_path), "--json"]
    assert main(args) == 2
    db = sqlite3.connect(tmp_path / "thread_history_1.sqlite")
    db.execute("CREATE TABLE thread_items(started_at_ms,completed_at_ms,item_type,item_json)")
    for folder, status in [
        (tmp_path, "1 failed, 4 passed, 3 skipped"),
        (tmp_path / "other", "99 passed"),
    ]:
        payload = json.dumps(
            {
                "cwd": str(folder),
                "command": "pytest private",
                "aggregatedOutput": f"private\n== {status} in 0.15s ==\n",
                "exitCode": 0,
            }
        )
        db.execute("INSERT INTO thread_items VALUES(1,2,'commandExecution',?)", (payload,))
    db.commit()
    db.close()
    capsys.readouterr()
    assert main(args) == 0
    raw = capsys.readouterr().out
    logs = json.loads(raw)
    assert len(logs) == 1 and logs[0]["conflict"]
    assert logs[0]["summaries"] == [{"failed": 1, "passed": 4, "skipped": 3}]
    assert "private" not in raw


def test_history_and_report_escaping(repo, tmp_path, capsys):
    from modellens.audit.report import report

    assert main(["history", str(repo)]) == 0
    assert main(["history", str(repo), "--count", "0"]) == 2
    assert main([]) == 0
    assert "model-lens try" in capsys.readouterr().out
    html = report(
        {
            "project": "<script>",
            "scope": "&",
            "created": "now",
            "status": "blocked",
            "tests": ["<img>"],
            "snapshot": "abc",
            "candidates": 0,
        },
        {},
    )
    assert "<script>" not in html and "<img>" not in html


def test_missed_target_and_control(monkeypatch):
    options = plan.changes("orders.py", EXAMPLE["orders.py"], None)
    control = {
        "nodes": ["t", "u"],
        "exit": 0,
        "outcomes": {"t": run.PASS, "u": run.PASS},
        "hits": {"orders.py:2": ["t"]},
    }
    trials = iter([control, {"error": "timeout"}])
    monkeypatch.setattr(run, "trial", lambda *a: next(trials))
    info, patches = run.audit(EXAMPLE, sys.executable, options, ["test_orders.py"], 1, 30, 90, 1)
    assert (
        info["status"] == "incomplete" and not patches and info["findings"][0]["error"] == "timeout"
    )


def test_nested_assertion_and_branch_generation(repo, tmp_path):
    (repo / "orders.py").write_text(
        "def receipt(event):\n    return {'rows': [{'count': event.get('count')}]}\n"
        "def bonus(n):\n    if n >= 10:\n        return 5\n    return 0\n"
    )
    (repo / "test_orders.py").write_text(
        "from orders import receipt, bonus\n"
        "def test_sale():\n    result = receipt({'count': 4})\n"
        "    assert len(result['rows']) == 1\n    assert bonus(12) == 5\n"
    )
    out = tmp_path / "generated"
    assert main(["audit", str(repo), "--deep", "-o", str(out)]) == 0
    rows = json.loads((out / "audit.json").read_bytes())["findings"]
    assert {row.get("assertion") for row in rows} == {
        "assert bonus(10) == 5",
        "assert result['rows'][0]['count'] == 4",
    }
    for row in rows:
        git(repo, "apply", "--check", str(out / row["patch"]))


def test_capture_bounds_and_conditional():
    observer = probe.Observer([])
    cycle = []
    cycle.append(cycle)
    observer.capture({"result": [{"token": 4, "fee": 2}], "cycle": cycle, "large": 10**12})
    assert observer.observed[""] == {"result[0]['fee']": 2}
    data = {"fee.py": b"def fee(n):\n    return 1 if n > 5 else 0\n"}
    change = plan.changes("fee.py", data["fee.py"], None)[0]
    assert b"fee(5) == 0" in run.boundary(data, change)[1]


def test_observer_matches_path_alias_but_not_a_different_module(tmp_path):
    import os
    from types import SimpleNamespace

    target = tmp_path / "orders.py"
    target.touch()
    other = tmp_path / "another"
    other.mkdir()
    (other / "orders.py").touch()
    observer = probe.Observer([str(target)])
    observer.current = "test_orders"

    def trace(filename, line):
        frame = SimpleNamespace(f_code=SimpleNamespace(co_filename=str(filename)), f_lineno=line)
        observer.trace(frame, "line", None)

    trace(os.path.join(str(other), "..", "orders.py"), 12)
    trace(other / "orders.py", 13)
    assert observer.hits == {f"{target}:12": {"test_orders"}}
