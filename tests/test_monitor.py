from collections import Counter

import pytest

from modellens import Case, Prediction, Suite, System, evaluate, monitor
from modellens.monitor import shift


def window(values, revision="1", repeats=1):
    cases = [
        Case(id=f"id{i}", input=v, expected=True, features={"region": v})
        for i, v in enumerate(values)
    ]
    return evaluate(
        Suite(name="window", baseline="current", repeats=repeats),
        cases,
        [System("current", lambda r: Prediction(output=r.input == "a"), revision)],
    )


def test_fixed_reference_shift_and_thresholds():
    a = window("aaab")
    b = window("aabb")
    c = window("abbb", "2")
    h = monitor([a, b, c], "current", max_drop=0.25, max_shift=0.25)
    assert not h.windows[1].alerts
    assert h.windows[2].pass_delta == -0.5
    assert len(h.windows[2].alerts) == 2
    assert h.windows[2].shifts[0].distance == 0.5
    assert "revisions changed" in h.warnings[-1]
    assert shift("new", Counter({"a": 1}), Counter({None: 2})).distance == 1
    with pytest.raises(ValueError, match="missing"):
        monitor([a, b], "other")
    with pytest.raises(ValueError, match="reference"):
        monitor([a], "current")
    with pytest.raises(ValueError, match="repeat"):
        monitor([a, window("aabb", repeats=2)], "current")
