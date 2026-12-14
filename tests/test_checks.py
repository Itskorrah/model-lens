import pytest
from pydantic import ValidationError

from modellens.checks import evaluate_check
from modellens.models import Case, Check, Citation, Document, Prediction, Step


def score(check, value=None, **kwargs):
    c = Case(id="a", input="x", expected="ok", sources=["one", "two"])
    return evaluate_check(check, c, Prediction(output=value, **kwargs), {})


def test_output_checks_strict_paths():
    obj = {"a/b": [{"~value": "ok"}]}
    assert score(Check(kind="exact", path="/a~1b/0/~0value"), obj).passed
    assert not score(Check(kind="absent", path="/missing", value="abc"), obj).passed
    assert not score(Check(kind="absent", value="abc"), None).passed
    assert not score(Check(kind="one_of", value=[1, 2]), True).passed
    assert not score(Check(kind="exact", value={"a": [True]}), {"a": [1]}).passed
    assert score(Check(kind="contains", value="Grün"), "GRÜN").passed
    assert score(Check(kind="absent", value="abc"), "ok").passed
    schema = Check(kind="schema", value={"type": "object", "required": ["a/b"]})
    assert score(schema, obj).passed
    assert not score(schema, {}).passed


def test_grounding_distinguishes_source_and_quote():
    docs = [Document(id="other", text="x"), Document(id="one", text="the source text")]
    hit = Check(kind="retrieval", k=2, min_recall=0.5)
    result = score(hit, retrieved=docs)
    assert result.passed and result.metrics == {
        "recall_at_2": 0.5,
        "precision_at_2": 0.5,
        "rr_at_2": 0.5,
    }
    assert not score(hit).passed
    quotes = [Citation(source="one", quote="source text")]
    cite = Check(kind="citations")
    assert score(cite, retrieved=docs, citations=quotes).passed
    for bad in [
        Citation(source="one", quote="fake"),
        Citation(source="other", quote="x"),
        Citation(source="one", quote=" "),
    ]:
        assert not score(cite, retrieved=docs, citations=[*quotes, bad]).passed
    assert not score(cite, retrieved=docs, citations=[]).passed
    with pytest.raises(ValidationError):
        Prediction(output="x", retrieved=docs * 2)


def test_attempted_actions_and_recovery():
    steps = [
        Step(name="lookup", status="error"),
        Step(name="save", status="denied"),
        Step(name="lookup", kind="retry"),
        Step(name="finish"),
    ]
    result = score(
        Check(kind="tools_allowed", value=["lookup", "finish"], critical=True), steps=steps
    )
    assert result.critical and not result.passed
    assert not score(Check(kind="tools_required", value=["save"]), steps=steps).passed
    assert score(Check(kind="sequence", value=["lookup", "finish"]), steps=steps).passed
    assert not score(Check(kind="sequence", value=["finish", "lookup"]), steps=steps).passed
    assert not score(Check(kind="max_steps", value=3), steps=steps).passed
    assert not score(Check(kind="tools_allowed", value=[])).passed
    assert score(Check(kind="tools_allowed", value=[]), steps=[]).passed
    assert not score(Check(kind="review", value=False)).passed


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("schema", {"properties": {"key": {"$ref": "https://invalid.example"}}}),
        ("schema", {"type": "not-a-type"}),
        ("tools_required", []),
        ("contains", ""),
        ("max_steps", True),
        ("review", "yes"),
        ("one_of", []),
        ("retrieval", ["x"]),
    ],
)
def test_invalid_checks(kind, value):
    with pytest.raises(ValidationError):
        Check(kind=kind, value=value)
