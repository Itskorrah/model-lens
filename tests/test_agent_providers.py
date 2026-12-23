"""Real subprocess invocation of credential-free protocol stand-ins."""

import sys

import pytest

from modellens.agent import Request, replay
from modellens.agent.process import environment, execute
from modellens.agent.runners import CLAUDE, CODEX, KEYS, Provider, events

STANDIN = r"""
import os, sys, json, time
provider,mode=sys.argv[1:3]
args=sys.argv[3:]
assert "UNRELATED_SECRET" not in os.environ
if "--version" in args:
    print("cli 9.8.7")
    exit()
if "--help" in args:
    print("incompatible" if mode=="old" else "FLAGS --model --effort")
    exit()
assert os.environ["CODEX_API_KEY" if provider=="codex" else "ANTHROPIC_API_KEY"]=="fake-key"
assert not os.path.exists("parcel.py")
assert "--effort" in args and "low" in args and "model-id" in args
payload=sys.stdin.read()
assert 'answer.txt' not in payload and 'parcel.py' in payload
if mode=="timeout":
    time.sleep(10)
if mode=="failure":
    exit(3)
if mode=="malformed":
    print("bad")
    exit()
msg=json.dumps({"edits":{"parcel.py":"return units"}}) if mode!="invalid" else "free text"
usage={"input_tokens":40,"output_tokens":6,"cached_input_tokens":12,"reasoning_output_tokens":3} if mode!="missing" else None
if provider=="codex":
    assert "read-only" in args and "shell_tool" in args and "--ignore-user-config" in args
    print(json.dumps({"type":"thread.started","thread_id":"fake"}))
    print(json.dumps({"type":"turn.started"}))
    print(json.dumps({"type":"item.completed","item":{"type":"reasoning","text":"private"}}))
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":msg}}))
    print(json.dumps({"type":"turn.completed","usage":usage}))
else:
    assert "--bare" in args and "" in args and "--strict-mcp-config" in args
    print(json.dumps({"type":"result","subtype":"success","is_error":False,"usage":usage,"result":msg,"total_cost_usd":0.004,"modelUsage":{"model-id":{}}}))
"""


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_provider_subprocess(provider, tmp_path, monkeypatch):
    v = replay().design.variants
    req = Request(
        "Fix it",
        ["parcel.py"],
        {"parcel.py": "broken"},
        {"AGENTS.md": "Keep short"},
        "model-id",
        "low",
    )
    key = KEYS[provider]
    monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValueError, match=key):
        Provider(provider, v)
    monkeypatch.setenv(key, "fake-key")
    monkeypatch.setenv("UNRELATED_SECRET", "no")
    script = tmp_path / "fake.py"
    script.write_text(
        STANDIN.replace("FLAGS", " ".join(CODEX if provider == "codex" else CLAUDE)),
        encoding="utf-8",
    )

    def start(mode):
        return Provider(provider, v, prefix=[sys.executable, str(script), provider, mode])

    with pytest.raises(ValueError, match="unsupported"):
        start("old")
    runner = start("good")
    assert runner.version.endswith("9.8.7")
    reply = runner.run(req, tmp_path, 5)
    assert reply.edits == {"parcel.py": "return units"} and reply.usage.input == 40
    assert "private" not in repr(reply)
    if provider == "codex":
        assert reply.usage.reasoning == 3 and reply.usage.cached == 12
    else:
        assert reply.usage.estimate == 0.004 and reply.usage.usd is None
    assert start("missing").run(req, tmp_path, 5).usage.input is None
    for mode, want in (
        ("invalid", "invalid_patch"),
        ("failure", "provider"),
        ("malformed", "provider"),
        ("timeout", "timeout"),
    ):
        assert start(mode).run(req, tmp_path, 1).failure == want


def test_reject_incomplete_or_tool_enabled_results(tmp_path):
    for output in (
        "",
        '{"type":"turn.completed"}',
        '{"type":"turn.failed"}',
        '{"type":"error"}\n{"type":"turn.completed"}',
        '{"type":"item.completed","item":{"type":"command_execution"}}\n{"type":"turn.completed"}',
    ):
        with pytest.raises(ValueError):
            events("codex", output)
    with pytest.raises(ValueError):
        events("claude", '{"type":"result","subtype":"error"}')
    with pytest.raises(ValueError, match="unbounded"):
        execute([sys.executable, "-c", "print('a'*1100000)"], tmp_path, environment(tmp_path), 4)
