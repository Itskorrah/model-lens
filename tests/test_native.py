"""Non-billable contract tests. The real development shell runs only in Docker CI."""

import json
import runpy
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from modellens.agent import (
    Config,
    Reply,
    Request,
    Usage,
    analyse,
    benchmark,
    benchmark_demo,
    bridge,
    capabilities,
    compare,
    comparison,
    execute,
    history,
    native,
    plan,
    prepare,
    replay,
    suggestions,
    verify,
)
from modellens.agent.benchmark import IMAGE
from modellens.agent.contract import Price, Result
from modellens.agent.decision import estimate, gain, rejection
from modellens.agent.execute import observed
from modellens.agent.repository import snapshot
from modellens.agent.runners import CLAUDE, CODEX, Provider
from modellens.cli import main

create = runpy.run_path(str(Path(__file__).parents[1] / "examples/agent/history.py"))["create"]
OLDER = (
    " ".join([*CODEX, "--model", "--config"])
    .replace("--web-search", "")
    .replace("--no-subagents", "")
    .replace("--no-read-memories", "")
)
REQUEST = Request(
    "Repair signs",
    ["parcel.py"],
    {"parcel.py": "before"},
    {"AGENTS.md": "check"},
    "parcel",
    "xhigh",
)


def cli(*args):
    return main(["agent", *map(str, args)])


def stream(server="lens", command="cat parcel.py", model="parcel"):
    return "\n".join(
        map(
            json.dumps,
            [
                {"type": "thread.started"},
                {"type": "item.completed", "item": {"type": "reasoning", "text": "private"}},
                {"type": "item.completed", "item": {"type": "context_compaction"}},
                {
                    "type": "item.completed",
                    "item": {
                        "type": "mcp_tool_call",
                        "server": server,
                        "tool": "terminal",
                        "arguments": {"command": command},
                        "status": "completed",
                        "result": {"structuredContent": {"ms": 72, "ok": False}},
                    },
                },
                {
                    "type": "turn.completed",
                    "usage": {
                        "input_tokens": 200,
                        "output_tokens": 100,
                        "cached_input_tokens": 120,
                        "reasoning_output_tokens": 15,
                    },
                    "reasoning_effort": "xhigh",
                    "model": model,
                },
            ],
        )
    )


def test_negotiation_and_doctor(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_API_KEY", "not-displayed")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(capabilities.shutil, "which", str)

    def probe(argv, *_):
        if argv[0] == "docker":
            return 0, "linux\r\n"
        if "login" in argv:
            return 0, "Logged in using ChatGPT"
        if "--version" in argv:
            return 0, "cli 0.180.0-alpha.5"
        return 0, OLDER if argv[0] == "codex" else " ".join([*CLAUDE, "--effort"])

    monkeypatch.setattr(capabilities, "execute", probe)
    assert cli("doctor", "--json") == 0
    raw = capsys.readouterr().out
    assert "not-displayed" not in raw
    data = json.loads(raw)
    assert data["docker"] and data["codex"]["login"] == "subscription"
    assert data["claude"]["modes"] == ["structured"] and "remedy" in data["claude"]
    assert data["codex"]["effort"] == "model_reasoning_effort"
    (tmp_path / "AGENTS.md").touch()
    assert "subscription_remedy" in capabilities.doctor()["codex"]
    monkeypatch.setattr(capabilities, "execute", lambda *_: (0, "API key"))
    assert capabilities.login(["codex"], tmp_path) == "api"
    assert "remedy" in capabilities.doctor()["codex"]
    monkeypatch.setattr(capabilities, "execute", lambda *_: (1, ""))
    assert capabilities.login(["codex"], tmp_path) == "unavailable"
    monkeypatch.setattr(capabilities.shutil, "which", lambda _: None)
    assert "backend_remedy" in capabilities.doctor()
    with pytest.raises(ValueError, match="--ignore-rules"):
        capabilities.negotiate(CODEX, OLDER.replace("--ignore-rules", ""))
    with pytest.raises(ValueError, match="--config"):
        capabilities.negotiate(CODEX, " ".join(CODEX))


def test_subscription_subprocess_and_native_negotiation(tmp_path, monkeypatch):
    home = tmp_path / "session"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setenv("CODEX_API_KEY", "never-inherit")
    script = tmp_path / "probe.py"
    script.write_text(
        r"""
import sys,os,pathlib
args=sys.argv[1:]
assert 'CODEX_API_KEY' not in os.environ
if "--help" in args:print(HELP)
elif "--version" in args:print("codex 1.2.3")
elif "login" in args:
    print("Logged in using ChatGPT" if pathlib.Path(os.getenv("CODEX_HOME")).exists() else "Logged in with an API key",file=sys.stderr)
else:
    assert 'forced_login_method="chatgpt"' in args
    assert 'model_reasoning_effort="xhigh"' in args and 'web_search="disabled"' in args
    assert 'memories.use_memories=false' in args and 'features.multi_agent=false' in args
    assert 'parcel' in args and 'read-only' in args
    assert not pathlib.Path('parcel.py').exists() and pathlib.Path('AGENTS.md').read_text()=='check'
    assert 'before' not in sys.stdin.read()
    assert any(a.startswith('mcp_servers.lens.args=') and '/tmp/project' in a for a in args)
    print("diagnostic",file=sys.stderr)
    print(STREAM)
""".replace("HELP", repr(OLDER)).replace("STREAM", repr(stream())),
        encoding="utf-8",
    )

    def provider():
        return Provider(
            "codex",
            benchmark_demo().design.variants,
            prefix=[sys.executable, str(script)],
            subscription=True,
            native=True,
        )

    caller = provider()
    monkeypatch.setattr(native.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(native, "Provider", lambda *args, **kwargs: caller)
    adapter = native.Native(
        Config(version=1, guidance="a" * 40, auth="subscription", image=IMAGE), []
    )
    usage = adapter.invoke("lens-container", tmp_path, REQUEST, 10)
    assert usage.effort == "xhigh" and usage.events[-1].ms == 72 and not usage.events[-1].ok
    assert usage.events[0].kind == "compact" and usage.events[-1].paths == ["parcel.py"]
    assert "private" not in repr(usage)
    assert observed([], [usage]) == 300
    (home / "hooks.json").touch()
    with pytest.raises(ValueError, match="dedicated"):
        provider()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="fallback disabled"):
        provider()


@pytest.mark.parametrize(
    "raw",
    [
        "",
        stream("other"),
        stream() + "\n" + stream(),
        stream().replace("context_compaction", "command_execution"),
        stream().replace("thread.started", "turn.failed"),
        '{"type":"turn.completed"}',
    ],
)
def test_unapproved_events(raw):
    with pytest.raises(ValueError):
        native.telemetry(raw, [])


def test_terminal_protocol(monkeypatch):
    def call(method, **params):
        return bridge.respond({"method": method, "id": 1, "params": params})

    assert bridge.respond({}) is None
    assert (
        call("initialize", protocolVersion="2025-03-26")["result"]["protocolVersion"]
        == "2025-03-26"
    )
    assert call("tools/list")["result"]["tools"] == [bridge.TOOL]
    assert call("ping")["result"] == {}
    assert call("tools/call", name="other")["error"]
    assert call("tools/call", name="terminal", arguments={"command": ""})["result"]["isError"]

    class Child:
        returncode = 0
        pid = 42

        def wait(self, timeout=None):
            if timeout and self.slow:
                raise subprocess.TimeoutExpired("standin", 30)

        def __init__(self, args, **kwargs):
            self.slow = args[-1] == "timeout"
            kwargs["stdout"].write(b"x" * 20000)

    killed = []
    monkeypatch.setattr(bridge.subprocess, "Popen", Child)
    monkeypatch.setattr(bridge.os, "killpg", lambda pid, _: killed.append(pid), raising=False)
    monkeypatch.setattr(bridge.signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(bridge.sys, "platform", "linux")
    assert bridge.terminal("fixture") == (True, "x" * 16000)
    assert bridge.terminal("timeout")[0] is False
    assert killed == [42, 42]


@pytest.mark.parametrize(
    "state", ["success", "initial", "setup", "dump", "timeout", "empty", "malformed"]
)
def test_native_workspace_lifecycle(monkeypatch, tmp_path, state):
    c = Config(version=1, provider="fixture", guidance="f" * 40, mode="native", image=IMAGE)
    monkeypatch.setattr(native.shutil, "which", lambda _: None)
    with pytest.raises(ValueError, match="Docker"):
        native.Native(c, [])
    monkeypatch.setattr(native.shutil, "which", lambda _: "docker")
    adapter = native.Native(c, [])
    calls = []

    def docker(args, root, env, seconds, prompt=""):
        calls.append(args)
        assert not {"CODEX_API_KEY", "ANTHROPIC_API_KEY", "DOCKER_HOST"} & env.keys()
        if "run" in args:
            assert "--detach" in args and "--network=none" in args
            return int(state == "initial"), ""
        if "rm" in args:
            return 0, ""
        if "copytree" in args[-1]:
            return int(state == "setup"), ""
        if prompt:
            if state == "timeout":
                raise TimeoutError
            if state == "empty":
                return 0, ""
            return 0, "\n".join(
                json.dumps(bridge.respond(json.loads(line))) for line in prompt.splitlines()
            )
        if state == "malformed":
            return 0, "[]"
        assert args[-1] == native.DUMP
        return int(state == "dump"), json.dumps({"AGENTS.md": "check", "new.txt": "hello"})

    monkeypatch.setattr(bridge, "terminal", lambda cmd: (True, ""))
    monkeypatch.setattr(native, "execute", docker)
    reply = adapter.run(REQUEST, tmp_path, 20)
    assert calls[-1] == ["docker", "rm", "-f", calls[0][calls[0].index("--name") + 1]]
    if state == "success":
        assert reply.edits == {"parcel.py": None, "new.txt": "hello"}
        assert [e.kind for e in reply.usage.events] == ["explore", "read", "test", "write", "test"]
    else:
        assert reply.failure == {
            "initial": "infrastructure",
            "setup": "infrastructure",
            "dump": "policy",
            "timeout": "timeout",
        }.get(state, "provider")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "lens-runs" / "parcel"
    create(root, IMAGE, native=True)
    return root


def test_rank_prepare_plan(repo, tmp_path, capsys):
    assert benchmark.discover(repo / ".model-lens") == repo
    with pytest.raises(ValueError):
        benchmark.discover(tmp_path)
    with pytest.raises(ValueError):
        history(repo, 51)
    ranked = history(repo, 10)
    assert len(ranked) == 4 and [item["score"] for item in ranked] == [7, 7, 0, 0]
    assert ranked[0]["source"] == ["parcel.py"] and ranked[0]["tests"] == ["test_review.py"]
    assert "test_visible.py" in ranked[0]["context"]
    tasks = tmp_path / "controls" / "tasks"
    assert (
        cli(
            "benchmark",
            repo,
            "--tasks",
            tasks,
            "--history",
            10,
            "--plan",
            "--prepare",
            "--efforts",
            "high,Extra High,max",
            "--model",
            "demo",
            "--json",
        )
        == 0
    )
    info = json.loads(capsys.readouterr().out)
    assert info["max_invocations_after_review"] == 6 and "Private answer" not in repr(info)
    cfg = Config.model_validate(tomllib.loads(info["config"]))
    assert cfg.profiles[-1].effort == "max" and cfg.mode == "native"
    assert (tasks.parent / "benchmark.toml").read_text() == info["config"]
    assert len(list(tasks.glob("*.jsonl"))) == 2
    with pytest.raises(ValueError, match="unreviewed"):
        prepare(repo, cfg, tasks)
    d, _ = prepare(repo, cfg, repo / ".model-lens/tasks")
    assert plan(d)["max_invocations"] == 6
    for t in d.tasks:
        s = snapshot(repo, t)
        assert set(s.source) == {"parcel.py", "test_visible.py"}
        assert set(s.harness) == {"test_review.py"}
        assert "abs(units)" in s.source["parcel.py"] and not any("answer" in p for p in s.source)
    assert cli("benchmark", repo, "--plan", "--repeats", 2, "--auth", "subscription", "--json") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["max_invocations"] == 8 and result["within_cap"]
    assert result["tasks"][0]["grade"][0][0] == "python"
    for flags in (
        ["--history", 0],
        ["--efforts", "high,high"],
        ["--efforts", "high,ultra"],
        ["--max-attempts", 0],
        ["--tasks", tmp_path / "empty"],
        ["--allow-exec"],
        ["--allow-exec", "--allow-live", "--max-attempts", 1],
        ["--allow-exec", "--allow-live", "-o", tmp_path],
    ):
        assert cli("benchmark", repo, *flags) == 2


def test_native_contract_and_bundled_suggestions(repo, monkeypatch):
    raw = {"version": 1, "guidance": "a" * 40}
    for invalid in [
        {"strategy": "ultra"},
        {"strategy": "persistent"},
        {"provider": "claude", "mode": "native"},
        {"provider": "claude", "auth": "subscription"},
    ]:
        with pytest.raises(ValueError):
            Config(**raw, **invalid)
    import modellens.agent.repository as repository

    monkeypatch.setattr(
        repository,
        "instructions",
        lambda *_: {
            "AGENTS.md": "# Root\nOptional: Prefer shorter summaries.\nOptional: Consider concise responses.\nAlways run tests.\n"
        },
    )
    option = suggestions(Config(**raw), repo)[0]
    assert option["profile"]["lines"] == [2, 3] and "-Always run" not in option["diff"]


def test_native_run_permissions_reconciliation_and_quarantine(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for mod in (execute, benchmark):
        monkeypatch.setattr(mod, "runtime", lambda _: "linux")
    monkeypatch.setattr(benchmark, "calibrate", lambda *_: {"one": "flaky"})
    dest = tmp_path / "trial"
    args = [
        "benchmark",
        repo,
        "--provider",
        "fixture",
        "--allow-exec",
        "--max-attempts",
        4,
        "-o",
        dest,
    ]
    assert cli(*args) == 2
    assert "flaky" in capsys.readouterr().out

    def validated(d, root, receipt):
        from modellens.agent.grading import contract

        results = {t.id: "validated" for t in d.tasks}
        receipt.write_text(json.dumps({"contract": contract(d), "outcomes": results}))
        return results

    monkeypatch.setattr(benchmark, "calibrate", validated)
    monkeypatch.setattr(execute, "grade", lambda *_: [Result(status="passed", count=1, ms=10)] * 2)
    invocations = []

    class Control:
        version = "native simulation"

        def run(self, request, workspace, seconds):
            invocations.append(request.effort)
            assert not (workspace / "test_review.py").exists()
            if len(invocations) == 2:
                raise KeyboardInterrupt
            return Reply({"parcel.py": "updated"}, Usage())

    monkeypatch.setattr(execute, "Native", lambda *_: Control())
    assert cli(*args) == 130
    assert cli(*args, "--resume") == 2
    assert cli(*args, "--resume", "--reconcile") == 2
    assert len(invocations) == 2
    e, decision = verify(dest)
    assert e.stopped == "unknown billing" and decision.code == 2
    args[-1] = tmp_path / "other"
    assert cli(*args, "--ci") == 1
    e, decision = verify(args[-1])
    assert len(e.attempts) == 4 and e.lock is None and decision.verdict == "Exploratory"
    assert comparison(e, decision)["frontier"] == []
    assert e.attempts[0].profile != e.attempts[2].profile


def test_comparison_and_compatibility(tmp_path):
    e = benchmark_demo()
    d = analyse(e)
    cmp = comparison(e, d)
    assert d.code == 1 and cmp["order"] == ["xhigh", "max", "current"]
    assert cmp["paired"]["current"]["xhigh"]["wins"] == 1
    assert cmp["paired"]["max"]["current"]["losses"] == 1
    assert cmp["results"]["current"]["critical"] == 1
    assert cmp["frontier"] == ["current", "xhigh"]
    assert cmp["results"]["current"]["per_success"]["tokens"] > cmp["results"]["current"]["tokens"]
    assert cmp["results"]["max"]["per_success"]["cost_usd"] is None
    assert compare(e, e, "xhigh")["paired"]["paired"]["delta"] == 0
    out = tmp_path / "study"
    assert cli("demo", "--benchmark", "-o", out) == 0
    assert verify(out)[0] == e
    assert (
        cli("rerun", out, "--task", "returns", "--profile", "current", "-o", tmp_path / "diag") == 0
    )
    assert verify(tmp_path / "diag")[0].design.diagnostic
    assert cli("demo", "--benchmark", "--positive") == 2
    bad = e.model_copy(deep=True)
    bad.attempts[2] = bad.attempts[2].model_copy(update={"status": "provider", "checks": []})
    assert analyse(bad).code == 2
    bad.attempts.pop()
    with pytest.raises(ValueError):
        analyse(bad)
    bad = bad.model_copy(update={"stopped": "attempts"})
    assert analyse(bad).code == 2
    bad = bad.model_copy(update={"lock": replay().lock})
    with pytest.raises(ValueError):
        analyse(bad)


def test_pricing_evidence_and_efficiency():
    e = benchmark_demo()
    d = e.design
    first = e.attempts[0]
    u = first.calls[0]
    price = Price(
        version=1, source="synthetic", model="parcel-simulation", input=2, cached=1, output=3
    )

    def setup(e, **kwargs):
        cfg = e.design.config.model_copy(update=kwargs)
        return e.model_copy(update={"design": e.design.model_copy(update={"config": cfg})})

    e = setup(
        e, prices=[price], limits=d.config.limits.model_copy(update={"min_delta_lower": None})
    )
    d = e.design
    assert estimate(d, first) == (2 * u.input - u.cached + 3 * u.output) / 1e6
    with pytest.raises(ValueError):
        Config.model_validate(d.config.model_dump() | {"prices": [price, price]})
    scores = analyse(e).test
    assert gain(d, scores, "max") == -900
    for k in ("latency_ms", "balanced", "estimated_usd"):
        d = setup(e, objective=k).design
        assert gain(d, scores, "max") < 0
    first.calls[0] = u.model_copy(update={"cached": None})
    assert estimate(d, first) is None
    first.calls[0] = u.model_copy(update={"input": None})
    scores = analyse(e).test
    assert "Missing" in rejection(d, scores, "max")
    d = setup(e, objective="balanced").design
    assert gain(d, scores, "max") is None
    positive = replay(True)
    positive = setup(positive, provider="codex")
    assert analyse(positive).verdict == "Insufficient evidence"
    positive = setup(
        positive, limits=positive.design.config.limits.model_copy(update={"max_drop": 0.5})
    )
    assert analyse(positive).verdict == "Recommend"


def test_provider_limits_and_mismatches():
    from modellens.agent.runners import validate_settings

    assert capabilities.effort_levels(
        "--effort <level>\n    [possible values: low, high, xhigh]\n --model max"
    ) == ("low", "high", "xhigh")
    with pytest.raises(ValueError, match="different"):
        validate_settings(Usage(model="older"), "new", None)
    with pytest.raises(ValueError, match="different"):
        validate_settings(Usage(effort="low"), None, "max")
    validate_settings(Usage(), "new", "high")
    assert native.describe("unknown command", [], True, None).program == "shell"
    assert "effort" not in Usage().model_dump()
    assert Usage(effort="xhigh").model_dump()["effort"] == "xhigh"


def test_crash_before_save_preserves_spent_holdout(repo, tmp_path, monkeypatch):
    from modellens.agent import load, run, save
    from modellens.agent.grading import contract

    d, _ = load(repo / ".model-lens/experiment.toml", repo, "docker")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(execute, "runtime", lambda _: "linux")
    monkeypatch.setattr(execute, "grade", lambda *_: [Result(status="passed", count=1, ms=10)] * 2)
    receipt = tmp_path / "receipt"
    receipt.write_text(
        json.dumps(
            {
                "contract": contract(d.model_copy(update={"runtime": "linux"})),
                "outcomes": dict.fromkeys(["tune", "test"], "validated"),
            }
        )
    )
    execute.consume(d.tasks, "previous")
    out = tmp_path / "resume"

    def stop(e, path):
        assert e.design.reused and len(e.attempts) == e.cap == 4
        raise KeyboardInterrupt

    monkeypatch.setattr(execute, "save", stop)
    with pytest.raises(KeyboardInterrupt):
        run(d, repo, out, cap=4, receipt=receipt, allow_exec=True)
    monkeypatch.setattr(execute, "save", save)
    monkeypatch.setattr(execute, "attempt", lambda *_: pytest.fail("attempt duplicated"))
    decision = run(d, repo, out, cap=4, receipt=receipt, allow_exec=True, resume=True)
    assert decision.verdict == "Insufficient evidence" and verify(out)[0].design.reused


def test_evidence_rejects_downgrade_and_contradictory_telemetry():
    original = benchmark_demo()
    with pytest.raises(ValueError, match="v2"):
        analyse(original.model_copy(update={"version": 1}))
    cfg = original.design.config.model_copy(update={"provider": "codex", "mode": "native"})
    e = original.model_copy(
        update={"design": original.design.model_copy(update={"config": cfg, "backend": "docker"})}
    )
    call = e.attempts[0].calls[0]
    e.attempts[0].calls[0] = call.model_copy(update={"effort": "low"})
    with pytest.raises(ValueError, match="conflict"):
        analyse(e)
    e.attempts[0].calls[0] = call.model_copy(update={"events": None})
    with pytest.raises(ValueError, match="terminal"):
        analyse(e)


def test_confirmation_comparison_uses_only_held_out_observations():
    e = replay()
    d = analyse(e)
    result = comparison(e, d)
    paired = result["paired"]["current"]["concise"]
    assert paired["losses"] == 1
    assert paired["delta"] == d.test["concise"].paired.delta == -0.125
    assert paired["interval"] == d.test["concise"].paired.interval
    assert set(result["outcomes"]["current"]) == {t.id for t in e.design.tasks if t.split == "test"}
    assert result["results"]["current"]["cases"] == 8
    assert result["results"]["current"]["grading"] == 30
    # Even extreme timing on tuning tasks cannot contaminate held-out resources.
    tune = {t.id for t in e.design.tasks if t.split == "tune"}
    for a in e.attempts:
        if a.task in tune:
            a.checks[0] = a.checks[0].model_copy(update={"ms": 99999})
    assert comparison(e, d) == result


def dispatch_stream(tool="exec"):
    rows = [json.loads(line) for line in stream().splitlines()]
    turn = rows.pop()
    turn["usage"]["cache_write_input_tokens"] = 10
    call = rows.pop()
    call["item"]["result"] = {"structured_content": {"ms": 41, "ok": True}}

    def event(type_, id):
        return {"type": "item." + type_, "item": {"type": "tool_call", "id": id, "tool": tool}}

    return [
        *rows,
        event("started", "lookup"),
        event("completed", "lookup"),
        event("started", "dispatch"),
        call,
        event("completed", "dispatch"),
        turn,
    ]


def test_code_mode_dispatch_and_metering():
    rows = dispatch_stream()
    usage = native.telemetry("\n".join(map(json.dumps, rows)), ["parcel.py"])
    assert usage.actions == ["tool"]
    assert usage.events[-1].ms == 41 and usage.events[-1].ok
    assert usage.writing == 10 and observed([], [usage]) == 300
    assert "private" not in repr(usage)
    rows[-3]["item"]["result"]["structured_content"]["ok"] = False
    assert not native.telemetry("\n".join(map(json.dumps, rows)), []).events[-1].ok


@pytest.mark.parametrize(
    "case", ["foreign", "unpaired", "only_discovery", "foreign_start", "wrong_server", "bad_id"]
)
def test_dispatch_fails_closed_without_losing_usage(case):
    rows = dispatch_stream("local_shell" if case == "foreign" else "exec")
    if case == "unpaired":
        rows.pop(-2)
    if case == "only_discovery":
        rows.pop(-3)
    if case == "foreign_start":
        rows.insert(1, {"type": "item.started", "item": {"type": "command_execution"}})
    if case == "wrong_server":
        rows[-3]["item"]["server"] = "other"
    if case == "bad_id":
        rows[-2]["item"]["id"] = "unknown"
    with pytest.raises(native.RejectedActivity) as error:
        native.telemetry("\n".join(map(json.dumps, rows)), [])
    assert error.value.usage.actions is None
    assert observed([], [error.value.usage]) == 300


def test_noninteractive_turn_with_input_request_is_rejected(tmp_path, monkeypatch):
    rows = dispatch_stream()
    rows.insert(
        -1,
        {
            "type": "item.completed",
            "item": {"type": "tool_call", "id": "ask", "tool": "request_user_input_async"},
        },
    )
    monkeypatch.setattr(native.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(native, "execute", lambda *_: (0, ""))
    adapter = native.Native(
        Config(version=1, provider="fixture", guidance="b" * 40, image=IMAGE), []
    )
    monkeypatch.setattr(
        adapter, "invoke", lambda *_: native.telemetry("\n".join(map(json.dumps, rows)), [])
    )
    reply = adapter.run(REQUEST, tmp_path, 30)
    assert reply.failure == "policy" and reply.edits is None
    assert observed([], [reply.usage]) == 300


def test_signed_backorder_task_states_direction(repo):
    tasks = [json.loads(p.read_text()) for p in (repo / ".model-lens/tasks").glob("*.jsonl")]
    prompt = next(t["description"] for t in tasks if t["id"] == "test")
    assert "Negative adjustments are outbound backorders" in prompt
    assert "as returns" not in (repo / "AGENTS.md").read_text()


def test_old_invalid_report_verifies_without_ranking_new_runs(tmp_path):
    from modellens.agent import save
    from modellens.agent.report import render
    from modellens.bundle import seal

    e = benchmark_demo()
    e.attempts[0] = e.attempts[0].model_copy(
        update={"status": "provider", "checks": [], "changes": {}, "diff": ""}
    )
    folder = tmp_path / "old"
    d = save(e, folder)
    assert d.verdict == "Invalid" and comparison(e, d) == {}
    old = render(e, d, legacy_invalid=True)
    assert "Comparison blocked" not in old and "Comparison blocked" in render(e, d)
    (folder / "report.html").write_bytes(old.encode())
    (folder / "SHA256SUMS").unlink()
    seal(folder)
    assert verify(folder)[0] == e
    (folder / "report.html").write_bytes((old + "extra").encode())
    (folder / "SHA256SUMS").unlink()
    seal(folder)
    with pytest.raises(ValueError, match="report differs"):
        verify(folder)
