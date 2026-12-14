from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from modellens import Case, Prediction, Suite, System, Trace, analyze, evaluate


def test_no_argument_or_exception_capture_and_retry():
    trace = Trace(agent="worker")
    with pytest.raises(RuntimeError, match="sensitive"), trace.span("read"):
        trace.denied("send")
        raise RuntimeError("sensitive")
    assert trace.call("read", lambda: "sensitive", kind="retry") == "sensitive"
    assert [s.status for s in trace.steps] == ["error", "denied", "ok"]
    assert trace.steps[0].agent == "worker" and trace.steps[-1].latency_ms >= 0
    assert "sensitive" not in repr(trace.steps)
    run = evaluate(
        Suite(name="retry", baseline="one"),
        [Case(id="check", input=1, expected=2)],
        [System("one", lambda _: Prediction(output=2, steps=trace.steps), "1")],
    )
    m = analyze(run).assessments["one"].metrics
    assert m.diagnostics == {"attempts_with_retry": 1, "passed_after_retry": 1}
    assert m.resources["step_errors"] == m.resources["denied"] == 1


def test_actions_keep_start_order_across_threads():
    ready, release = Event(), Event()
    trace = Trace()

    def work():
        with trace.span("delegate", kind="delegate", agent="assistant"):
            ready.set()
            assert release.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as executor:
        f = executor.submit(work)
        assert ready.wait(timeout=5)
        try:
            trace.call("lookup", lambda: 5)
            with pytest.raises(RuntimeError, match="in-flight"):
                _ = trace.steps
        finally:
            release.set()
        f.result()
    assert [s.name for s in trace.steps] == ["delegate", "lookup"]
