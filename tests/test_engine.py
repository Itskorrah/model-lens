import pytest
from pydantic import ValidationError

from modellens.engine import System, compare, evaluate, validate_run
from modellens.models import Case, Check, Prediction, Request, Suite
from modellens.serde import canonical, parse_json


def echo(r: Request) -> Prediction:
    return Prediction(output=r.input)


def make_run(**kw):
    return evaluate(
        Suite(name="demo", baseline="a", **kw),
        [Case(id="a", input="a", expected="a"), Case(id="b", input="b", expected="b")],
        [System("a", echo, "1")],
    )


def test_isolated_requests_and_counterbalanced_repeats():
    order = []

    def actor(name):
        def process(r):
            assert set(r.model_dump()) == {"id", "input", "features", "attempt"}
            assert r.input == {"x": "y"}
            r.input["x"] = "mutated"
            r.features["new"] = "mutated"
            order.append(name)
            return Prediction(output=True)

        return System(name, process, "rev")

    cases = [Case(id="z", input={"x": "y"}, expected=True)]
    run = evaluate(Suite(name="demo", baseline="A", repeats=2), cases, [actor("A"), actor("B")])
    assert order == ["A", "B", "B", "A"]
    assert cases[0].input == {"x": "y"} and not cases[0].features
    assert all(t.timing == "wall" and t.passed for trials in run.trials.values() for t in trials)


def test_errors_private_and_paired():
    def broken(_):
        raise RuntimeError("very-private-secret")

    run = evaluate(
        Suite(name="demo", baseline="a", repeats=2),
        [Case(id="x", input=1, expected=1)],
        [System("a", echo, "1", origin="replay"), System("b", broken, "1")],
        jobs=2,
    )
    assert "very-private-secret" not in canonical(run)
    assert run.trials["a"][0].timing == "unknown"
    assert all(not t.passed and t.error == "RuntimeError" for t in run.trials["b"])
    run.trials["b"].pop()
    with pytest.raises(ValueError, match="missing"):
        validate_run(run)


@pytest.mark.parametrize(
    ("cases", "message"),
    [
        ([], "test case"),
        ([Case(id="bad", input="hi")], "expected"),
        ([Case(id="b", input=1, expected=2), Case(id="b", input=3, expected=2)], "unique"),
        (
            [Case(id="a", input=1, expected=2), Case(id="b", input=1, expected=2, split="tune")],
            "cross",
        ),
    ],
)
def test_preflight_before_execution(cases, message):
    with pytest.raises(ValueError, match=message):
        evaluate(
            Suite(name="x", baseline="a"), cases, [System("a", lambda _: pytest.fail(), "rev")]
        )


def test_compare_checks_contract_and_ignores_order():
    a, b = make_run(), make_run()
    b.cases.reverse()
    compared = compare(a, b, "a")
    assert len(compared.parent_ids) == 2
    assert set(compared.trials) == {"before", "after"}
    with pytest.raises(ValueError, match="monitor"):
        compare(a, make_run(repeats=2), "a")
    with pytest.raises(ValueError, match="unknown"):
        compare(a, b, "not-found")


def test_scorer_errors_are_not_system_errors():
    suite = Suite(name="custom", baseline="a", checks=[Check(kind="custom", value="test")])
    args = (suite, [Case(id="a", input="x")], [System("a", echo, "v1")])
    with pytest.raises(ValueError, match="register"):
        evaluate(*args)
    with pytest.raises(ValueError, match="evaluator failed"):
        evaluate(*args, scorers={"test": lambda c, p: 1})
    assert evaluate(*args, scorers={"test": lambda c, p: c.input == p.output}).trials["a"][0].passed


@pytest.mark.parametrize("invalid", ['{"a":1,"a":2}', "NaN", "1e999", "[Infinity]", r'"\udc00"'])
def test_json_boundary(invalid):
    with pytest.raises(ValueError):
        parse_json(invalid)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"cost_usd": float("inf")},
        {"latency_ms": -1},
        {"input_tokens": True},
        {"output_tokens": "3"},
        {"typo": 1},
    ],
)
def test_prediction_rejects_invalid_usage(kwargs):
    with pytest.raises(ValidationError):
        Prediction(output=None, **kwargs)
