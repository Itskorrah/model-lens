"""Chronological demand classification, model comparison and shadow monitoring."""

from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from modellens import (
    Case,
    Check,
    Classification,
    Limits,
    Prediction,
    Request,
    Suite,
    System,
    evaluate,
    monitor,
    write_bundle,
    write_history,
)
from modellens.serde import digest, file_hash

HERE = Path(__file__).parent
SOURCE = HERE / "daily.csv"
DATA_ID = "602928f1cc03c307f2dc7fed57aacb71b995c026c74e0d2baf3d7344fda4f4fa"
TUNE = date(2012, 4, 1)
TEST = date(2012, 7, 1)
THRESHOLD = 5000
SEED = 731
WINDOWS = {"jul-aug": (7, 8), "sep-oct": (9, 10), "nov-dec": (11, 12)}


@dataclass(frozen=True)
class Day:
    day: date
    features: dict[str, float]
    high: bool


def load_data() -> list[dict]:
    if file_hash(SOURCE) != DATA_ID:
        raise ValueError("Unexpected source digest. Check the pinned UCI extract.")
    with SOURCE.open(encoding="utf-8") as f:
        raw = list(csv.DictReader(f))
    dates = [date.fromisoformat(row["dteday"]) for row in raw]
    if dates != [date(2011, 1, 1) + timedelta(days=i) for i in range(731)]:
        raise ValueError("Expected 731 consecutive dates")
    return raw


def prepare(raw: list[dict]) -> list[Day]:
    """The target day's realised counts and weather are forbidden as features."""
    days = []
    for i in range(7, len(raw)):
        row = raw[i]
        stamp = date.fromisoformat(row["dteday"])
        angle = 2 * math.pi * (stamp.timetuple().tm_yday - 1) / 365.25
        lag = raw[i - 1]
        counts = [int(v["cnt"]) for v in raw[i - 7 : i]]
        x = {
            "calendar_days": float((stamp - date(2011, 1, 1)).days),
            # Stabilise the fixture against last-bit differences across platform math libraries.
            "annual_sin": round(math.sin(angle), 10),
            "annual_cos": round(math.cos(angle), 10),
            "workday": float(row["workingday"]),
            "holiday": float(row["holiday"]),
            "prior_day_count": float(counts[-1]),
            "prior_week_count": float(counts[0]),
            "past_7_mean": sum(counts) / 7,
            "prior_temperature": float(lag["temp"]),
            "prior_humidity": float(lag["hum"]),
            "prior_wind": float(lag["windspeed"]),
            "prior_adverse_weather": float(int(lag["weathersit"]) >= 3),
        }
        if not all(math.isfinite(v) for v in x.values()):
            raise ValueError("Nonfinite inputs")
        days.append(Day(stamp, x, int(row["cnt"]) >= THRESHOLD))
    return days


def array(days: list[Day]) -> np.ndarray:
    return np.asarray([list(day.features.values()) for day in days])


def truth(days: list[Day]) -> np.ndarray:
    return np.asarray([day.high for day in days], dtype=int)


def as_case(day: Day) -> Case:
    return Case(
        id="d" + day.day.isoformat(),
        input=day.features,
        expected=day.high,
        split="tune" if day.day < TEST else "test",
        groups={"calendar": "workday" if day.features["workday"] else "non-workday"},
        features={
            "prior_level": "busy" if day.features["prior_day_count"] >= THRESHOLD else "normal"
        },
    )


def fit(train: list[Day]) -> dict:
    models = {
        "logistic": make_pipeline(
            StandardScaler(), LogisticRegression(max_iter=1500, random_state=SEED)
        ),
        "forest": RandomForestClassifier(
            n_estimators=100, max_depth=7, min_samples_leaf=4, random_state=SEED, n_jobs=1
        ),
    }
    for model in models.values():
        model.fit(array(train), truth(train))
    return models


def build_systems(train: list[Day], models: dict) -> list[System]:
    order = list(train[0].features)
    signature = digest(
        {
            "data": DATA_ID,
            "code": file_hash(Path(__file__)),
            "sklearn": sklearn.__version__,
            "seed": SEED,
            "train_end": str(train[-1].day),
        }
    )

    def learned(name, model):
        def predict(request: Request) -> Prediction:
            row = [request.input[key] for key in order]
            p = float(model.predict_proba([row])[0, 1])
            return Prediction(output={"high": p >= 0.5, "probability": p})

        return System(
            name,
            predict,
            "trained-2012-03-31",
            "ml",
            "Training only through March 2012.",
            digest([signature, name]),
        )

    def rule(name, field):
        return System(
            name,
            lambda r: Prediction(output={"high": r.input[field] >= THRESHOLD}),
            "1",
            "rules",
            f"Compare {field} to {THRESHOLD}.",
            digest([signature, name]),
        )

    return [
        rule("last-week", "prior_week_count"),
        rule("moving-mean", "past_7_mean"),
        *[learned(k, v) for k, v in models.items()],
    ]


def confusion(y: np.ndarray, pred: np.ndarray) -> dict:
    tp = int(np.sum((y == 1) & (pred == 1)))
    tn = int(np.sum((y == 0) & (pred == 0)))
    fp = int(np.sum((y == 0) & (pred == 1)))
    fn = int(np.sum((y == 1) & (pred == 0)))

    def ratio(n, d):
        return n / d if d else None

    return {
        "n": len(y),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "accuracy": (tp + tn) / len(y),
        "recall": ratio(tp, tp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
        "precision": ratio(tp, tp + fp),
    }


def importance(model, tune: list[Day]) -> dict:
    """Reliance diagnostic using circular shifts on tuning dates, preserving within-column order."""
    x, y = array(tune), truth(tune)

    def brier(data):
        return float(np.mean(np.square(model.predict_proba(data)[:, 1] - y)))

    original = brier(x)
    shifts = np.random.default_rng(SEED).choice(np.arange(7, len(y) - 6), size=12, replace=False)
    scores = {}
    for index, key in enumerate(tune[0].features):
        changed = x.copy()
        values = []
        for offset in shifts:
            changed[:, index] = np.roll(x[:, index], offset)
            values.append(brier(changed) - original)
        scores[key] = round(float(np.mean(values)), 8)
    return dict(sorted(scores.items(), key=lambda kv: -kv[1]))


def study(out: Path) -> dict:
    days = prepare(load_data())
    train = [d for d in days if d.day < TUNE]
    tune = [d for d in days if TUNE <= d.day < TEST]
    test = [d for d in days if d.day >= TEST]
    if out.exists():
        raise FileExistsError("Choose a fresh output folder")
    models = fit(train)
    systems = build_systems(train, models)
    suite = Suite(
        name="Bikeshare demand",
        classification=Classification(labels=[False, True], path="/high", positive=True),
        version="2012-H2",
        baseline="last-week",
        limits=Limits(min_pass_rate=0.70, max_group_gap=0.25, min_slice_size=15),
        checks=[Check(kind="exact", path="/high", title="At least 5,000 rentals")],
        notes="UCI Bike Sharing, H. Fanaee-T (2013), CC BY 4.0, doi:10.24432/C5W894. "
        "Chronological daily forecasts use calendar information and completed days only. "
        "Dates are dependent. Treat nominal intervals as descriptive.",
    )
    run = evaluate(suite, [as_case(d) for d in [*tune, *test]], systems)
    report = write_bundle(run, out / "comparison")
    metrics = {}
    y = truth(test)
    workday = np.asarray([bool(d.features["workday"]) for d in test])
    for name, trials in run.trials.items():
        observations = [t.prediction.output for t in trials[len(tune) :]]
        predicted = np.asarray([o["high"] for o in observations])
        metrics[name] = {
            "overall": confusion(y, predicted),
            "workday": confusion(y[workday], predicted[workday]),
            "non_workday": confusion(y[~workday], predicted[~workday]),
            "gate": report.assessments[name].accepted,
        }
        if name in models:
            p = np.asarray([o["probability"] for o in observations])
            metrics[name]["brier"] = round(float(np.mean((p - y) ** 2)), 8)
            metrics[name]["tuning_shift_importance"] = importance(models[name], tune)
    # Monitor the pre-selected system in shadow, even if verification blocks promotion.
    tracked = report.policy.rule.primary if report.policy else suite.baseline
    system = next(s for s in systems if s.name == tracked)
    windows = []
    for label, months in WINDOWS.items():
        part = [as_case(d) for d in test if d.day.month in months]
        sub = suite.model_copy(update={"version": label, "baseline": tracked})
        window = evaluate(sub, part, [system])
        write_bundle(window, out / label)
        windows.append(window)
    history = monitor(windows, tracked, max_drop=0.08, max_shift=0.2)
    write_history(history, out / "trend")
    summary = {
        "data_sha256": DATA_ID,
        "train": len(train),
        "tune": len(tune),
        "test": len(test),
        "test_positive": int(np.sum(y)),
        "metrics": metrics,
        "tracked": tracked,
        "policy_status": report.policy.status if report.policy else "none",
        "windows": [
            {
                "period": w.version,
                "passed": w.metrics.passed,
                "cases": w.metrics.cases,
                "largest_shift": w.shifts[0].model_dump(),
                "alerts": w.alerts,
            }
            for w in history.windows
        ],
    }
    (out / "study.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"{len(train)} train / {len(tune)} tune / {len(test)} test. Tracking {tracked} in shadow."
    )
    print(out / "study.json")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("lens-runs/bikeshare"))
    with threadpool_limits(limits=1):
        study(parser.parse_args().out)
