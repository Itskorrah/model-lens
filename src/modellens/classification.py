"""Optional attempt-level confusion and one-vs-rest diagnostics."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import TYPE_CHECKING

from .checks import _pointer
from .models import Classification, Label, Record

if TYPE_CHECKING:
    from .analysis import Outcome


class ClassMetrics(Record):
    label: Label
    support: int
    predicted: int
    precision: float | None
    recall: float | None
    f1: float | None


class GroupRate(Record):
    field: str
    value: str | None
    attempts: int
    positives: int
    selection_rate: float
    recall: float | None
    false_positive_rate: float | None
    unknown: int


class Confusion(Record):
    labels: list[Label]
    counts: list[list[int]]
    classes: list[ClassMetrics]
    accuracy: float
    macro_f1: float | None
    unknown: int
    positive: Label | None
    groups: list[GroupRate]


def _rate(n: int, d: int) -> float | None:
    return n / d if d else None


def classify(config: Classification, rows: Sequence[Outcome]) -> Confusion:
    k = len(config.labels)
    # The final column preserves execution errors, invalid labels and missing paths.
    counts = [[0] * (k + 1) for _ in range(k)]
    positive = config.index(config.positive)
    group_fields = sorted({key for row in rows for key in row.case.groups})
    groups: dict[tuple[str, str | None], list[tuple[int, int]]] = defaultdict(list)
    for row in rows:
        gold = config.index(row.case.expected)
        if gold is None:
            raise ValueError("invalid expected class")
        for trial in row.trials:
            label = None
            if trial.prediction is not None:
                label = config.index(_pointer(trial.prediction.output, config.path))
            prediction = k if label is None else label
            counts[gold][prediction] += 1
            if positive is not None:
                for key in group_fields:
                    groups[key, row.case.groups.get(key)].append((gold, prediction))
    classes = []
    for index, name in enumerate(config.labels):
        hits = counts[index][index]
        actual = sum(counts[index])
        guessed = sum(row[index] for row in counts)
        classes.append(
            ClassMetrics(
                label=name,
                support=actual,
                predicted=guessed,
                precision=_rate(hits, guessed),
                recall=_rate(hits, actual),
                f1=_rate(2 * hits, actual + guessed),
            )
        )
    rates = []
    for (field, value), pairs in groups.items():
        n = len(pairs)
        positives = sum(a == positive for a, _ in pairs)
        picked = sum(b == positive for _, b in pairs)
        hits = sum(a == b == positive for a, b in pairs)
        rates.append(
            GroupRate(
                field=field,
                value=value,
                attempts=n,
                positives=positives,
                selection_rate=picked / n,
                recall=_rate(hits, positives),
                false_positive_rate=_rate(picked - hits, n - positives),
                unknown=sum(b == k for _, b in pairs),
            )
        )
    complete = all(c.support > 0 for c in classes)
    return Confusion(
        labels=config.labels,
        counts=counts,
        classes=classes,
        accuracy=sum(counts[i][i] for i in range(k)) / sum(c.support for c in classes),
        macro_f1=sum(c.f1 or 0.0 for c in classes) / k if complete else None,
        unknown=sum(row[-1] for row in counts),
        positive=config.positive,
        groups=sorted(rates, key=lambda x: (x.field, x.value is None, x.value or "")),
    )
