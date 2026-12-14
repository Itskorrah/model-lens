import pytest
from pydantic import ValidationError

from modellens import (
    Case,
    Check,
    Classification,
    Limits,
    Prediction,
    Suite,
    System,
    analyze,
    evaluate,
)


def test_confusion_unknowns_and_positive_groups():
    suite = Suite(
        name="Classification",
        baseline="a",
        classification=Classification(labels=[False, True], positive=True, path="/x"),
        checks=[Check(kind="exact", path="/x")],
        limits=Limits(min_macro_f1=0.8),
    )
    cases = [
        Case(id=f"id{i}", input=i, expected=i % 2 == 0, groups={"mode": "one" if i < 4 else "two"})
        for i in range(6)
    ]
    values = [True, True, 1, False, False, None]

    def f(r):
        if r.input == 5:
            raise TimeoutError
        return Prediction(output={"x": values[r.input]})

    run = evaluate(suite, cases, [System("a", f, "v1")])
    a = analyze(run).assessments["a"]
    c = a.classification
    assert c.counts == [[1, 1, 1], [1, 1, 1]]
    assert c.unknown == 2 and c.accuracy == 1 / 3 and c.macro_f1 == 0.4
    assert c.groups[0].recall == 0.5 and c.groups[0].false_positive_rate == 0.5
    assert c.classes[1].precision == 0.5 and c.classes[1].recall == 1 / 3
    assert not a.accepted
    assert a.gates[-1].name == "macro_f1" and not a.gates[-1].passed


def test_gate_blocks_incomplete_class_coverage():
    suite = Suite(
        name="labels",
        baseline="a",
        classification=Classification(labels=["a", "b"]),
        limits=Limits(min_macro_f1=0.5),
    )
    system = System("a", lambda _: Prediction(output="a"), "v")
    run = evaluate(suite, [Case(id="x", input=0, expected="a")], [system])
    a = analyze(run).assessments["a"]
    assert a.classification.macro_f1 is None and not a.accepted
    with pytest.raises(ValueError, match="outside"):
        evaluate(suite, [Case(id="x", input=0, expected=None)], [system])


@pytest.mark.parametrize("labels", [[True, 1], ["a", "a"], [1, "1"]])
def test_mixed_or_duplicate_labels_are_invalid(labels):
    with pytest.raises(ValidationError):
        Classification(labels=labels)
