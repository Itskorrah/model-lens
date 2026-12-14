import pytest

from modellens import Request, bind
from modellens.analysis import matrix
from modellens.engine import System, evaluate
from modellens.models import Case, Check, Limits, Prediction, Step, Suite
from modellens.optimize import Policy, analyze, search, target_name


def fixture(*, reverse_test=False, test_only_one=False, threshold=1, missing=False):
    cases = []
    for split in ("tune", "test"):
        for i in range(10):
            size = "small" if i < 5 or (split == "test" and test_only_one) else "large"
            expected = "ok"
            cases.append(
                Case(
                    id=f"{split}-{i}",
                    input=f"request {split} {i}",
                    expected=expected,
                    split=split,
                    features={"size": size},
                    groups={"topic": "a" if i < 3 else "b"},
                )
            )

    def full(r):
        return Prediction(output="ok", steps=[Step(name="scan")] * 4)

    def lean(r):
        applicable = r.features["size"] == "small"
        if reverse_test and r.id.startswith("test"):
            applicable = not applicable
        return Prediction(
            output="ok" if applicable else "bad", steps=None if missing else [Step(name="read")]
        )

    suite = Suite(
        name="Debug",
        baseline="full",
        objective="steps",
        route_features=["size"],
        limits=Limits(min_pass_rate=threshold),
    )
    return evaluate(suite, cases, [System("full", full, "v1"), System("lean", lean, "v2")])


def test_search_and_dispatch():
    run = fixture()
    report = analyze(run)
    chosen = report.assessments["selected"]
    assert report.search.considered == 4
    assert report.search.eligible == 2
    assert report.policy.status == "eligible"
    assert chosen.metrics.resources["steps"] == 2.5
    assert chosen.metrics.rate == 1
    assert chosen.accepted
    assert target_name(run, report) == "selected"
    policy = Policy.model_validate_json(report.policy.model_dump_json())
    assert policy.route({"size": "small"}) == "lean"
    assert policy.route({"size": "large"}) == "full"
    with pytest.raises(ValueError, match="missing"):
        policy.route({})
    with pytest.raises(ValueError, match="revisions"):
        policy.route({"size": "large"}, revisions={"full": "v2"})
    with pytest.raises(ValueError, match="tuning"):
        search(run.suite, matrix(run, "test"))


def test_holdout_does_not_influence_choice_or_retry():
    success, fail = analyze(fixture()), analyze(fixture(reverse_test=True))
    assert success.search == fail.search
    assert fail.policy.status == "blocked"
    assert fail.assessments["selected"].paired.regressions == 5
    assert fail.assessments["full"].accepted
    with pytest.raises(ValueError, match="held-out"):
        fail.policy.route({"size": "large"})
    assert fail.warnings


def test_untested_branch_is_blocked():
    report = analyze(fixture(test_only_one=True))
    assert report.policy.status == "blocked"
    assert not report.assessments["selected"].gates[-1].passed


def test_missing_cost_is_not_free():
    report = analyze(fixture(missing=True))
    assert report.policy.status == "keep"
    assert report.assessments["lean"].metrics.resources["steps"] is None
    assert report.search.eligible == 1


def test_repeats_resource_coverage_critical_and_group_gates():
    cases = [
        Case(
            id=f"c{i}",
            input=i,
            expected=True,
            groups={"style": "terse" if i == 0 else "full"},
            checks=[Check(kind="review", value=False, critical=True)],
        )
        for i in range(4)
    ]

    def simple(r):
        return Prediction(output=r.input != 2, review=False)

    def candidate(r):
        return Prediction(
            output=r.input != 0 or r.attempt == 1,
            review=r.input == 0 and r.attempt == 2,
            cost_usd=0.01,
            input_tokens=None if r.input == 0 else 0,
            output_tokens=1,
            latency_ms=10 * r.attempt,
            steps=[],
        )

    limits = Limits(
        min_pass_rate=0.75,
        max_cost_usd=0.01,
        max_p95_ms=20,
        max_regressions=0,
        max_slice_drop=0.1,
        min_slice_size=1,
        max_steps=0,
        max_tokens=2,
        max_review_rate=0.5,
        max_operating_usd=0.5,
    )
    suite = Suite(name="a", baseline="base", limits=limits, repeats=2, review_usd=2)
    run = evaluate(suite, cases, [System("base", simple, "v1"), System("v2", candidate, "v2")])
    report = analyze(run)
    assert target_name(run, report) == "v2"
    result = report.assessments["v2"]
    m = result.metrics
    assert (
        m.cases == 4 and m.attempts == 8 and m.unstable == 1 and m.varied == 1 and m.critical == 1
    )
    assert m.resources["operating_usd"] == pytest.approx(0.26)
    assert m.resources["tokens"] is None and m.observed["tokens"] == 6
    assert m.resources["p95_ms"] == 20
    assert result.paired.delta == 0 and result.paired.wins == result.paired.regressions == 1
    assert result.slices[0].delta == -1
    assert not result.accepted
    assert {c.name for c in result.gates if not c.passed} == {
        "critical",
        "tokens",
        "regressions",
        "worst_slice_delta",
    }


def test_objective_must_be_measured_on_test():
    def local(r):
        return Prediction(output=1, cost_usd=1 if r.id == "a" else None)

    suite = Suite(name="one", baseline="only", objective="cost_usd")
    run = evaluate(
        suite,
        [Case(id="a", input=1, expected=1, split="tune"), Case(id="b", input=2, expected=1)],
        [System("only", local, "rev")],
    )
    result = analyze(run)
    assert result.policy.status == "blocked"


def test_bound_policy_calls_only_one_component():
    policy = analyze(fixture()).policy
    log = []

    def actor(name):
        def predict(_):
            log.append(name)
            return Prediction(output=name, latency_ms=900)

        return predict

    components = [System("lean", actor("lean"), "v2"), System("full", actor("full"), "v1")]
    bound = bind(policy, components)
    p = bound.predict(Request(id="new", input="unused", features={"size": "small"}))
    assert log == ["lean"] and p.output == "lean" and p.latency_ms is None
    with pytest.raises(ValueError, match="missing component"):
        bind(policy, components[:1])
    with pytest.raises(ValueError, match="blocked"):
        bind(analyze(fixture(reverse_test=True)).policy, components)
    with pytest.raises(ValueError, match="executable"):
        bind(policy, [components[0], System("full", actor("full"), "v1", "replay")])
