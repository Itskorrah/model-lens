"""Fresh histories, acceptance gates, offline integrity and executable grading."""

import json
import os
import runpy
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from modellens.agent import (
    Config,
    Design,
    Profile,
    Reply,
    Usage,
    analyse,
    compare,
    export,
    import_git,
    inspect,
    load,
    replay,
    save,
    verify,
)
from modellens.agent.contract import SECRET, paths, safe
from modellens.agent.decision import select
from modellens.agent.demo import GUIDE
from modellens.agent.execute import collect, observed, plan
from modellens.agent.grading import calibrated, classify, grade, reason, runtime
from modellens.agent.guidance import difference, kind, offers, variants
from modellens.agent.process import docker_args
from modellens.agent.repository import Snapshot, blobs, git, instructions, revision, snapshot, tree
from modellens.bundle import seal
from modellens.cli import main

CREATE = runpy.run_path(str(Path(__file__).parents[1] / "examples/agent/history.py"))["create"]


def cli(*args):
    return main(["agent", *map(str, args)])


def test_demo_gate_export_and_summary(tmp_path, capsys):
    out = tmp_path / "blocked"
    assert cli("demo", "--ci", "--json", "-o", out) == 1
    assert json.loads(capsys.readouterr().out)["verdict"] == "Keep current"
    assert main(["gate", str(out), "--json"]) == 1
    assert main(["gate", str(out), "--target", "concise"]) == 2
    assert main(["verify", str(out)]) == 0
    assert main(["share", str(out), "-o", str(tmp_path / "public")]) == 0
    shared = (tmp_path / "public").read_text(encoding="utf-8")
    assert "returns" not in shared and "concise" not in shared and "1 regressions" in shared
    assert cli("demo", "-o", out) == 2
    assert cli("replay", out, "--ci", "-o", tmp_path / "replayed") == 1
    assert cli("export", out, "--patch", "-o", tmp_path / "patch") == 2
    (tmp_path / "AGENTS.md").write_bytes(GUIDE.encode())
    assert (
        cli(
            "export",
            out,
            "--patch",
            "--repo",
            tmp_path,
            "--experimental",
            "concise",
            "-o",
            tmp_path / "test.patch",
        )
        == 0
    )
    assert "EXPERIMENTAL" in (tmp_path / "test.patch").read_text()
    win = tmp_path / "win"
    assert cli("demo", "--positive", "--ci", "-o", win) == 0
    e, d = verify(win)
    assert d.test["concise"].metrics.passed == 8
    assert d.test["concise"].paired.delta == 0 and d.test["concise"].paired.interval[0] < 0
    assert e.lock.name == "concise" and "verbose" not in d.test
    assert (
        cli("rerun", out, "--task", "returns", "--profile", "concise", "-o", tmp_path / "single")
        == 0
    )
    one, verdict = verify(tmp_path / "single")
    assert verdict.code == 1 and not one.attempts[0].passed
    assert cli("rerun", out, "--task", "missing", "--profile", "concise") == 2
    assert cli("compare", win, out, "--profile", "current") == 0
    with pytest.raises(ValueError):
        compare(e, replay(), "concise")
    assert cli("export", win, "--repo", tmp_path, "--patch", "-o", tmp_path / "good.patch") == 0
    (tmp_path / "AGENTS.md").write_bytes((GUIDE + "stale\n").encode())
    with pytest.raises(ValueError, match="stale"):
        export(win, tmp_path, tmp_path / "stale")


def test_integrity_does_more_than_checksums(tmp_path):
    folder = tmp_path / "run"
    save(replay(), folder)
    path = folder / "decision.json"
    path.write_bytes(path.read_bytes().replace(b"Keep current", b"Recommend"))
    with pytest.raises(ValueError, match="integrity"):
        verify(folder)
    (folder / "SHA256SUMS").unlink()
    seal(folder)
    with pytest.raises(ValueError, match="decision"):
        verify(folder)
    (folder / "unlisted").touch()
    with pytest.raises(ValueError, match="membership"):
        verify(folder)


def with_rows(e, rows):
    return e.model_copy(update={"attempts": rows})


def test_holdout_selection_independent_and_complete():
    e = replay(True)
    tune = e.attempts[:12]
    assert select(e.design, tune)[0] == e.lock
    for tamper in (e.attempts[:-1], e.attempts[::-1], [*e.attempts, e.attempts[0]]):
        with pytest.raises(ValueError):
            analyse(with_rows(e, tamper))
    with pytest.raises(ValueError, match="lock"):
        analyse(e.model_copy(update={"lock": None}))
    with pytest.raises(ValueError, match="budget"):
        analyse(e.model_copy(update={"cap": 1}))
    assert (
        analyse(e.model_copy(update={"design": e.design.model_copy(update={"reused": True})})).code
        == 1
    )
    for key, bad in (("variant", "0" * 64), ("checks", []), ("calls", [Usage(), Usage()])):
        with pytest.raises(ValueError):
            analyse(with_rows(e, [e.attempts[0].model_copy(update={key: bad}), *e.attempts[1:]]))
    failure = e.attempts[-1].model_copy(update={"status": "timeout", "checks": []})
    assert analyse(with_rows(e, [*e.attempts[:-1], failure])).code == 2
    bad = e.attempts[-1].model_copy(update={"calls": [Usage()]})
    assert analyse(with_rows(e, [*e.attempts[:-1], bad])).verdict == "Insufficient evidence"
    critical = analyse(replay())
    assert critical.test["concise"].metrics.critical == 1
    assert critical.verdict == "Keep current"


def test_ties_repeats_and_missing_data():
    e = replay(True)
    for cost, expected in ((0.1, "Keep current"), (None, "Insufficient evidence")):
        rows = [a.model_copy(update={"calls": [Usage(usd=cost)]}) for a in e.attempts[:12]]
        lock, _ = select(e.design, rows)
        assert lock.name is None
        assert analyse(e.model_copy(update={"attempts": rows, "lock": lock})).verdict == expected
    assert observed([], [Usage()]) is None
    assert observed([], [Usage(input=12, output=3)]) == 15
    c = e.design.config.model_copy(update={"repeats": 2})
    d = e.design.model_copy(update={"config": c})
    from modellens.agent.decision import schedule

    order = schedule(d, "tune", [v.name for v in d.variants])
    orig = {(r.task, r.profile): r for r in e.attempts}
    rows = [orig[t.id, n].model_copy(update={"repeat": i}) for t, n, i in order]
    rows[0] = rows[0].model_copy(update={"status": "invalid_patch", "checks": []})
    _, scores = select(d, rows)
    m = scores[rows[0].profile].metrics
    assert (m.unstable, m.cases, m.attempts) == (1, 4, 8)


def test_contract_and_overlays():
    e = replay()
    raw = e.design.model_dump()
    for key in ("id", "family", "description", "fix"):
        data = e.design.model_dump()
        data["tasks"][0][key] = data["tasks"][-1][key] = "0" * 40
        with pytest.raises(ValidationError):
            Design.model_validate(data)
    for bad in (
        {"budget_usd": 0.01},
        {"extra": True},
        {"profiles": [{"name": "current"}]},
        {"profiles": [{"name": "x", "lines": [1]}]},
    ):
        with pytest.raises(ValidationError):
            Config.model_validate(raw["config"] | bad)
    for line in (
        "Optional: Never skip tests.",
        "Optional: Run this command.",
        "Use hooks for new work.",
        "Optional: Consider secrets for access.",
        "Prefer \x60echo x\x60.",
        "Optional: Consider errors when testing.",
    ):
        assert not offers({"AGENTS.md": (line + "\n") * 2})
    assert not offers({"AGENTS.md": "~~~\n" + GUIDE + "~~~\n", "code.py": GUIDE})
    c = e.design.config
    for p in (
        Profile(name="bad", path="AGENTS.md", lines=[1]),
        Profile(name="bad", path="AGENTS.md", lines=[4], replace="Use external hooks."),
    ):
        with pytest.raises(ValueError):
            variants(c.model_copy(update={"profiles": [p]}), {"AGENTS.md": GUIDE})
    c = c.model_copy(update={"profiles": [Profile(name="x", effort="low", model="fresh")]})
    vs, _ = variants(c, {})
    assert len(vs[1].changes) == 2 and not vs[1].patch
    with pytest.raises(ValueError, match="no-op"):
        Design.model_validate(
            raw | {"variants": [raw["variants"][0], raw["variants"][0], raw["variants"][2]]}
        )
    assert SECRET.search("api_key=123456789")
    assert kind(".agents/skills/sort/SKILL.md") == "skill"
    assert kind("src/.codex/config.toml") == "settings"


@given(
    st.sampled_from(
        ["..", ".", ".git", ".model-lens", "nul", "a:b", "x.", "x\\y", ".env", "/", "COM1.txt"]
    ),
    st.text(max_size=24),
)
def test_paths_reject_unsafe_components(part, tail):
    with pytest.raises(ValueError):
        safe("lib/" + part + "/" + tail)


def test_edit_policy_and_secret_redaction(tmp_path):
    code = {"a.py": "a\n"}
    (tmp_path / "a.py").write_bytes(b"a\n")

    def changes(result):
        return collect(tmp_path, code, {}, ["a.py", "new.py"], Reply(result, Usage()))

    assert changes({"new.py": "b", "a.py": None}) == {"new.py": "b"}
    assert "No newline" in difference(code, {"new.py": "b"})
    for edits in ({"new.py": None}, {"a.py": "password = '12345678'"}, {"a.py": "\0"}, {}):
        with pytest.raises(ValueError):
            changes(edits)
    with pytest.raises(PermissionError):
        changes({"test.py": None})
    (tmp_path / "new-test.py").touch()
    with pytest.raises(PermissionError):
        changes({})
    with pytest.raises(ValueError):
        paths(["aa", "Aa"])
    if os.name != "nt":
        (tmp_path / "link").symlink_to(tmp_path.parent)
        with pytest.raises(ValueError):
            changes({})


@pytest.fixture
def history(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    cfg = CREATE(root)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return root, cfg


def test_history_to_patch(history, tmp_path):
    root, cfg = history
    common = ["--repo", root, "--trusted-local", "--allow-exec"]
    assert cli("suggest", cfg, "--repo", root) == 0
    assert cli("plan", cfg, "--repo", root, "--json") == 0
    assert cli("calibrate", cfg, "--repo", root) == 2
    assert cli("calibrate", cfg, *common) == 0
    out = tmp_path / "report"
    assert cli("run", cfg, *common, "--private", "--max-attempts", 4, "--ci", "-o", out) == 0
    e, d = verify(out)
    assert d.verdict == "Recommend" and len(e.attempts) == 4
    assert all(r.passed and "abs(units)" in r.diff for r in e.attempts)
    assert cli("run", cfg, *common, "--ci", "-o", tmp_path / "second") == 1
    assert (
        cli(
            "rerun",
            out,
            "--task",
            "test",
            "--profile",
            "current",
            *common,
            "-o",
            tmp_path / "diagnostic",
        )
        == 0
    )
    assert cli("replay", out, "--ci", "-o", tmp_path / "replayed") == 0
    patch = tmp_path / "proposed.patch"
    export(out, root, patch)
    for args in (["--check"], [], ["--reverse"]):
        subprocess.run(
            ["git", "-c", "core.autocrlf=false", "apply", *args, str(patch)], cwd=root, check=True
        )
    assert (root / "AGENTS.md").read_bytes() == GUIDE.encode()
    assert not git(root, "status", "--porcelain").strip()


def test_inventory_import_and_isolation(history, tmp_path):
    root, cfg = history
    assert cli("init", root, "--out", tmp_path / "starter") == 0
    index = inspect(root, [])
    assert "duplicate" in str(index)
    (root / "nested").mkdir()
    (root / "nested/AGENTS.md").write_bytes(
        b"Always run tests\nNever run tests\nSee \x60src/gone.py\x60\n"
    )
    (root / "nested/AGENTS.override.md").write_bytes(b"Nested\n")
    report = inspect(root, ["nested/AGENTS.md", "nested/AGENTS.override.md"])
    assert "shadowed" in str(report) and "conflict" in str(report) and "stale" in str(report)
    assert cli("inspect", root, "--local", "answer.txt") == 2
    assert cli("inspect", root) == 0
    r = revision(root, "HEAD")
    assert cli("import-git", "--commit", r, "--repo", root, "--out", tmp_path / "drafts") == 0
    parent = git(root, "rev-parse", "HEAD~1").strip()
    assert import_git(root, parent + ".." + r, tmp_path / "range")
    with pytest.raises(ValueError):
        import_git(root, r + ".." + r, tmp_path / "empty")
    with pytest.raises(ValueError):
        revision(root, "-invalid")
    d, _ = load(cfg, root, "trusted")
    assert plan(d)["max_invocations"] == 4
    assert set(instructions(root, r, "codex")) == {"AGENTS.md"}
    assert instructions(root, r, "claude") == {}
    s = snapshot(root, d.tasks[0])
    assert set(s.source) == {"parcel.py"} and set(s.harness) == {"test_review.py"}
    assert ".git" not in s.source and "answer.txt" not in s.source and s.source != s.solution
    for bad in ({"base": r}, {"files": [".github/workflows/do.yml"]}, {"files": ["missing"]}):
        with pytest.raises(ValueError):
            snapshot(root, d.tasks[1].model_copy(update=bad))
    with pytest.raises(ValueError):
        blobs(root, tree(root, r), ["parcel.py"], 1)
    with pytest.raises(ValueError):
        git(root, "rev-parse", "missing")


def test_calibration_quarantine_and_docker(history, tmp_path, monkeypatch):
    root, cfg = history
    d, _ = load(cfg, root, "trusted")
    t = d.tasks[0]
    c = t.target
    for code, log, want in [
        (0, "OK", "discovery"),
        (0, "Ran 2 tests\nOK", "discovery"),
        (0, "Ran 1 test\nOK (skipped=1)", "discovery"),
        (1, "Ran 1 test\nImportError", "setup"),
        (1, "Ran 1 test\nunrelated", "setup"),
        (0, "LENS_TESTS=1\nOK", "passed"),
    ]:
        assert classify(code, log, c, 1).status == want
    docker = d.model_copy(update={"backend": "docker"})
    with pytest.raises(ValueError, match="Docker"):
        runtime(docker)
    image = "python@sha256:" + "1" * 64
    name, args = docker_args(image, tmp_path, ["python", "-V"])
    assert (
        name.startswith("lens-")
        and "--network=none" in args
        and "--read-only" in args
        and "--privileged" not in args
        and "65534:65534" in args
    )
    assert not any("socket" in x or "docker.sock" in x for x in args)
    assert grade(d, t, {}, snapshot(root, t).harness)[0].status == "setup"
    s = Snapshot({}, {}, None)
    monkeypatch.setattr("modellens.agent.grading.execute", lambda *a, **k: (0, "Ran 1 test\nOK"))
    assert "base" in reason(d, t, s)
    answers = iter([(1, "Ran 1 test\nsigned adjustment"), (0, "Ran 1 test\nOK")] * 2)
    monkeypatch.setattr("modellens.agent.grading.execute", lambda *a, **k: next(answers))
    assert reason(d, t, s) == "manual"
    answers = iter([(1, "Ran 1 test\nsigned adjustment")] + [(0, "Ran 1 test\nOK")] * 3)
    assert "flaky" in reason(d, t, s)
    receipt = tmp_path / "receipt"
    receipt.write_text("{}")
    with pytest.raises(ValueError, match="quarantined"):
        calibrated(d, receipt)


def test_journal_budgets_and_interrupt(history, tmp_path, monkeypatch):
    from modellens.agent import run
    from modellens.agent.execute import exclusive
    from modellens.agent.grading import contract
    from modellens.agent.runners import Fixture
    from modellens.agent.storage import atomic

    root, cfg = history
    initial, _ = load(cfg, root, "trusted")
    d = initial.model_copy(update={"runtime": runtime(initial)})
    receipt = tmp_path / "calibration"
    atomic(
        receipt, {"contract": contract(d), "outcomes": dict.fromkeys(["tune", "test"], "validated")}
    )
    out = tmp_path / "stopped"
    with pytest.raises(ValueError, match="allow-exec"):
        run(d, root, out)
    live = d.model_copy(update={"config": d.config.model_copy(update={"provider": "codex"})})
    with pytest.raises(ValueError, match="allow-live"):
        run(live, root, out, allow_exec=True, trusted_local=True)

    def go(dest=out, design=d, **kw):
        return run(design, root, dest, allow_exec=True, trusted_local=True, receipt=receipt, **kw)

    with pytest.raises(ValueError, match="fresh"):
        go(cap=-1)

    class Interrupt(Fixture):
        count = 0

        def run(self, request, workspace, seconds):
            assert sorted(p.name for p in workspace.iterdir()) == ["AGENTS.md", "parcel.py"]
            assert (
                "Private answer" not in request.prompt() and "test_review" not in request.prompt()
            )
            self.count += 1
            if self.count == 2:
                raise KeyboardInterrupt
            return super().run(request, workspace, seconds)

    runner = Interrupt()
    with pytest.raises(KeyboardInterrupt):
        go(runner=runner)
    side = tmp_path / ".stopped.journal"
    with exclusive(side / "lock"), pytest.raises(OSError):
        go(resume=True)
    with pytest.raises(ValueError, match="fingerprint"):
        go(resume=True, cap=19)
    with pytest.raises(ValueError, match="billing"):
        go(resume=True)
    assert go(resume=True, runner=runner, reconcile=True).code == 2
    assert runner.count == 2 and not side.exists()
    assert go(tmp_path / "bounded", cap=1).code == 2
    assert (
        go(
            tmp_path / "token",
            design=d.model_copy(update={"config": d.config.model_copy(update={"max_tokens": 1})}),
        ).code
        == 2
    )

    class Retry(Fixture):
        def run(self, request, workspace, seconds):
            return Reply(None, Usage(usd=1), "provider")

    retry = d.model_copy(update={"config": d.config.model_copy(update={"retries": 1})})
    assert go(tmp_path / "failed", design=retry, runner=Retry(), cap=3).code == 2
    e, _ = verify(tmp_path / "failed")
    assert sum(len(a.calls) for a in e.attempts) == 3
    assert e.attempts[0].total("usd") == 2


def test_provider_rewrite_is_one_reviewable_line(history, tmp_path, monkeypatch):
    root, cfg = history
    source = replay()
    configured = cfg.read_text().replace("fixture", "codex").replace("[3]", "[4]")
    cfg.write_text(configured)
    d, _ = load(cfg, root, "trusted")
    monkeypatch.setattr(
        "modellens.agent.cli.verify",
        lambda folder: (source.model_copy(update={"design": d}), analyse(source)),
    )

    class Editor:
        def __init__(self, *args):
            pass

        def call(self, prompt, *args):
            assert (
                "tuning_rates" in prompt
                and "parcel.py" not in prompt
                and "returns in" not in prompt
            )
            return "Consider signed returns.", Usage(input=20, output=10)

    monkeypatch.setattr("modellens.agent.cli.Provider", Editor)
    args = ["rewrite", cfg, tmp_path, "--profile", "concise", "--repo", root]
    assert cli(*args) == 2
    assert cli(*args, "--allow-live") == 0


def test_optional_skill_isolation_and_usage():
    key = ".agents/skills/numbers/SKILL.md"
    p = Profile(name="without", omit_skill=key)
    cfg = Config(version=1, guidance="0" * 40, profiles=[p])
    base = {
        key: "<!-- model-lens: optional-skill -->\nPrefer rounded numbers.\n",
        "AGENTS.md": GUIDE,
    }
    vs, material = variants(cfg, base)
    assert key not in material["without"] and key in material["current"]
    assert vs[0].identity != vs[1].identity and not vs[1].patch
    with pytest.raises(ValueError, match="marked"):
        variants(cfg, {key: GUIDE})
    with pytest.raises(ValueError, match="isolate"):
        Profile(name="x", omit_skill=key, effort="low")
    assert Usage(input=3, cached=7, writing=1).tokens_in("claude") == 11
    assert Usage(input=3).tokens_in("claude") is None
    assert Usage(input=3, cached=2).tokens_in("codex") == 3


def test_hidden_guidance_and_boundaries(history):
    root, cfg = history
    for name, body in [
        ("AGENTS.override.md", "Scoped guidance\n"),
        (".codex/config.toml", 'model = "test"\n'),
        (".agents/skills/example/SKILL.md", "Prefer small steps.\n"),
    ]:
        target = root / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(body.encode())
    for args in (["add", "AGENTS.override.md", ".codex", ".agents"], ["commit", "-qm", "Guidance"]):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=root,
            check=True,
        )
    found = inspect(root, [])
    assert "model declared" in str(found)
    assert "AGENTS.md" not in instructions(root, revision(root, "HEAD"), "codex")
    d, _ = load(cfg, root, "trusted")
    assert "AGENTS.md" in d.variants[0].instructions
    with pytest.raises(ValueError):
        blobs(root, {"link": ("0" * 40, -1)}, ["link"])
    with pytest.raises(ValueError, match="parent"):
        import_git(root, git(root, "rev-list", "--max-parents=0", "HEAD").strip(), root / "unused")


def test_recommendation_cannot_be_split_into_unconfirmed_parts(tmp_path):
    e = replay(True)
    c = e.design.config
    first, second = c.profiles
    both = first.model_copy(update={"effort": "low"})
    cfg = c.model_copy(update={"profiles": [both, second]})
    vs, _ = variants(cfg, {"AGENTS.md": GUIDE})
    d = e.design.model_copy(update={"config": cfg, "variants": vs})
    attempts = [a.model_copy(update={"variant": d.variant(a.profile).identity}) for a in e.attempts]
    lock, _ = select(d, attempts[:12])
    mixed = e.model_copy(update={"design": d, "attempts": attempts, "lock": lock})
    assert save(mixed, tmp_path / "mixed").code == 0
    (tmp_path / "AGENTS.md").write_bytes(GUIDE.encode())
    with pytest.raises(ValueError, match="cannot reproduce"):
        export(tmp_path / "mixed", tmp_path, tmp_path / "isolated.patch")
    export(tmp_path / "mixed", tmp_path, tmp_path / "labelled.patch", "concise")
    assert "EXPERIMENTAL" in (tmp_path / "labelled.patch").read_text()
    unsafe = Profile(
        name="broad", path="AGENTS.md", lines=[4], replace="Prefer unrestricted browsing."
    )
    with pytest.raises(ValueError, match="preference"):
        variants(cfg.model_copy(update={"profiles": [unsafe]}), {"AGENTS.md": GUIDE})
    row = e.attempts[-1]
    with pytest.raises(ValueError, match="forbidden edits"):
        analyse(
            with_rows(
                e,
                [
                    *e.attempts[:-1],
                    row.model_copy(update={"changes": {"checks.py": row.changes["parcel.py"]}}),
                ],
            )
        )
