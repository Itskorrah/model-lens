import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from pydantic import ValidationError

from modellens.adapters import ChatConfig, ReplayConfig, chat, load_experiment, replay
from modellens.engine import PredictionError, evaluate
from modellens.models import Case, Request


@pytest.fixture()
def endpoint():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), data))
            content = data["messages"][-1]["content"]
            status = int(content) if content.isnumeric() else 200
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/should-not-follow")
            self.end_headers()
            if content == "broken":
                self.wfile.write(b"bad data")
            elif content == "huge":
                self.wfile.write(b"_" * 4200000)
            else:
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [{"message": {"content": content}}],
                            "usage": {"prompt_tokens": 120, "completion_tokens": 20},
                        }
                    ).encode()
                )

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1/chat/completions", requests
        finally:
            server.shutdown()
            thread.join()


def make_chat(url, **kwargs):
    return ChatConfig(name="local", revision="q1", endpoint=url, model="testing", **kwargs)


def test_chat_protocol_and_cost(endpoint):
    url, requests = endpoint
    cfg = make_chat(
        url,
        system_prompt="choose",
        prompt="Data: {{input}}",
        max_tokens=80,
        seed=123,
        input_per_million_usd=1.0,
        output_per_million_usd=3.0,
    )
    model = chat(cfg, api_key="test-only")
    p = model.predict(Request(id="x", input={"z": "✓", "c": 1}, features={"ignored": "X"}))
    assert p.cost_usd == pytest.approx(0.00018)
    assert p.tokens == 140
    assert p.output == 'Data: {"c":1,"z":"✓"}'
    assert requests == [
        (
            "/v1/chat/completions",
            "Bearer test-only",
            {
                "model": "testing",
                "max_tokens": 80,
                "temperature": 0.0,
                "seed": 123,
                "messages": [
                    {"role": "system", "content": "choose"},
                    {"role": "user", "content": p.output},
                ],
            },
        )
    ]
    assert "test-only" not in repr(model.info())
    json_model = chat(make_chat(url, response="json"))
    result = json_model.predict(Request(id="x", input={"foo": True}))
    assert result.output == {"foo": True} and result.cost_usd is None


def test_http_failure_is_bounded(endpoint):
    url, requests = endpoint
    model = chat(make_chat(url, response="json"))
    for value, error in [
        ("429", "HTTP_429"),
        ("302", "HTTP_302"),
        ("broken", "invalid_provider_response"),
        ("not-json", "invalid_output_json"),
        ("huge", "response_too_large"),
    ]:
        with pytest.raises(PredictionError, match=error):
            model.predict(Request(id="x", input=value))
    assert len(requests) == 5


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/p",
        "file:///a",
        "https://u:p@foo/x",
        "https://example.org/p?token=x",
        "http://localhost:0/a",
        "https://example.org/\npath",
    ],
)
def test_reject_unsafe_urls(url):
    with pytest.raises(ValidationError):
        make_chat(url)


def test_replay_joins_without_row_order(tmp_path):
    cases = [Case(id="x", input="a", expected="b")]
    spec = ReplayConfig(name="old", revision="1", kind="replay", file="replay.jsonl")
    path = tmp_path / spec.file
    data = '{"id":"x","attempt":2,"error":"timeout"}\n{"id":"x","output":"b"}'
    path.write_text(data)
    recorded = replay(spec, path, cases, 2)
    assert recorded.predict(Request(id="x", input="a")).output == "b"
    with pytest.raises(PredictionError, match="timeout"):
        recorded.predict(Request(id="x", input="a", attempt=2))
    with pytest.raises(ValueError, match="extra"):
        replay(spec, path, cases, 1)
    with pytest.raises(ValueError, match="missing"):
        replay(spec, path, cases, 3)
    path.write_text(data + '\n{"id":"x","output":0}')
    with pytest.raises(ValueError, match="duplicate"):
        replay(spec, path, cases, 2)


def test_approvals_before_code_and_network(tmp_path, endpoint):
    url, requests = endpoint
    path = tmp_path / "suite.toml"
    path.write_text(f'''cases="cases.jsonl"
[suite]
name="Integration"
baseline="py"
[[systems]]
name="py"
kind="python"
file="sample.py"
revision="2"
[[systems]]
name="local"
kind="chat"
model="test"
endpoint="{url}"
revision="1"
''')
    (tmp_path / "cases.jsonl").write_text('{"id":"x","input":"ok","expected":"ok"}\n')
    sentinel = tmp_path / "loaded"
    (tmp_path / "sample.py").write_text(f"""from pathlib import Path
from modellens.models import Prediction
Path({str(sentinel)!r}).touch()
def predict(r): return Prediction(output=r.input)
""")
    assert not load_experiment(path, check_only=True).systems
    with pytest.raises(ValueError, match="allow-chat"):
        load_experiment(path, allow_code=True)
    with pytest.raises(ValueError, match="allow-code"):
        load_experiment(path, allow_chat=[url])
    assert not sentinel.exists() and not requests
    prepared = load_experiment(path, allow_code=True, allow_chat=[url])
    assert sentinel.exists() and not requests
    run = evaluate(prepared.suite, prepared.cases, prepared.systems)
    assert len(requests) == 1 and all(v[0].passed for v in run.trials.values())
