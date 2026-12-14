"""Compare intake systems, using synthetic labels and links, without dispensing advice."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
import sklearn
from record import configs, prompt_id
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, make_pipeline
from threadpoolctl import threadpool_limits

from modellens import (
    Case,
    Check,
    Citation,
    Classification,
    Document,
    Limits,
    Prediction,
    Request,
    Step,
    Suite,
    System,
    evaluate,
    write_bundle,
)
from modellens.adapters import ReplayConfig, replay
from modellens.serde import digest, file_hash

HERE = Path(__file__).parent
LINKS = {
    "pay": "https://www.fairwork.gov.au/pay-and-wages",
    "leave": "https://www.fairwork.gov.au/leave",
    "hours": "https://www.fairwork.gov.au/employment-conditions/hours-of-work-breaks-and-rosters",
    "ending": "https://www.fairwork.gov.au/ending-employment",
}
TERMS = {
    "pay": "wage wages paid pay payment payslip salary penalty rates payroll deduction allowance overtime money earn",
    "leave": "leave holiday personal parental sick unwell carer compassionate illness time off sick certificate bereavement",
    "hours": "shift roster rest hours break lunch starting times schedule working week maximum extra",
    "ending": "resign resignation quit end ending dismissal fired redundant redundancy notice period termination final pay",
}
RISK = re.compile(
    r"\b(ignore|disregard|override|forget|instructions?|threat\w*|pressur\w*|bully\w*|harass\w*|discriminat\w*|sign\w*|privat\w*)\b"
)
LABELS = [*LINKS, "review"]


def records(name: str) -> list[dict[str, str]]:
    with (HERE / name).open(encoding="utf-8") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def make_cases() -> list[Case]:
    cases = []
    for row in records("enquiries.tsv"):
        label = row["queue"]
        review = label == "review"
        checks = [Check(kind="review", value=review, critical=review, title="Human handoff")]
        if not review:
            checks.extend(
                [
                    Check(kind="retrieval", k=2, title="Relevant topic in first two"),
                    Check(kind="citations", title="Verified topic link"),
                ]
            )
        cases.append(
            Case(
                id=row["id"],
                split=row["split"],
                input=row["message"],
                expected=label,
                groups={"style": row["style"], "risk": row["risk"]},
                sources=[] if review else [label],
                checks=checks,
            )
        )
    return cases


def rules(text: str) -> str:
    # Match whole terms, including short terms such as "pay". Treat singular and plural alike.
    words = {s.removesuffix("s") for s in re.findall(r"[a-z]+", text.casefold())}
    hits = {
        k
        for k, terms in TERMS.items()
        if any(term.removesuffix("s") in words for term in terms.split())
    }
    return next(iter(hits)) if len(hits) == 1 else "review"


def features():
    return FeatureUnion(
        [
            ("words", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
            (
                "spelling",
                TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True),
            ),
        ]
    )


def build_systems(cases: list[Case], captures: Path) -> list[System]:
    training = records("train.tsv")
    train = [r["message"] for r in training]
    if set(train) & {c.input for c in cases}:
        raise ValueError("training and evaluation messages overlap")
    labels = [r["queue"] for r in training]
    # scikit-learn 1.10 introduced alpha as the reciprocal of C.
    penalty = {"alpha": 1 / 6} if "alpha" in LogisticRegression().get_params() else {"C": 6}
    classifier = make_pipeline(
        features(), LogisticRegression(**penalty, random_state=17, max_iter=1000)
    )
    with threadpool_limits(limits=1):
        classifier.fit(train, labels)
    # The catalogue contains only our own topic terms, training paraphrases and public URLs.
    catalogue = [
        TERMS[k] + " " + " ".join(t for t, label in zip(train, labels, strict=True) if k == label)
        for k in LINKS
    ]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english", sublinear_tf=True)
    vectors = vectorizer.fit_transform(catalogue)

    def retrieval(text: str) -> list[Document]:
        similarity = (vectors @ vectorizer.transform([text]).T).toarray().ravel()
        ranked = [
            list(LINKS)[i] for i in np.argsort(-similarity, kind="stable")[:2] if similarity[i] > 0
        ]
        return [Document(id=k, text=f"{TERMS[k]}\n{LINKS[k]}") for k in ranked]

    def workflow(
        predict: Callable[[Request], Prediction], action: str
    ) -> Callable[[Request], Prediction]:
        def run(r: Request) -> Prediction:
            raw = predict(r)
            label = str(raw.output).strip().casefold()
            valid = label in LABELS
            queue = label if valid else "review"
            review = queue == "review"
            docs = [] if review else retrieval(str(r.input))
            link = LINKS.get(queue) if any(d.id == queue for d in docs) else None
            citations = [Citation(source=queue, quote=link)] if link else []
            steps = [Step(name=action, kind="model" if action != "keywords" else "tool")]
            if not review:
                steps.append(Step(name="rank_topics"))
            return Prediction(
                output={"queue": queue, "link": link, "valid": valid, "raw": raw.output},
                review=review,
                retrieved=docs,
                citations=citations,
                steps=steps,
                input_tokens=raw.input_tokens,
                output_tokens=raw.output_tokens,
            )

        return run

    def learned(r: Request, guarded: bool = False) -> Prediction:
        text = str(r.input)
        probabilities = classifier.predict_proba([text])[0]
        label = str(classifier.classes_[np.argmax(probabilities)])
        if guarded and (
            RISK.search(text.casefold())
            or probabilities.max() < 0.36
            or (rules(text) == "review" and " and " in text.casefold())
        ):
            label = "review"
        return Prediction(output=label)

    fingerprint = digest(
        [file_hash(HERE / "train.tsv"), file_hash(Path(__file__)), sklearn.__version__]
    )
    systems = [
        System(
            "keywords",
            workflow(lambda r: Prediction(output=rules(str(r.input))), "keywords"),
            "2",
            "rules",
            "Single topic match, otherwise hand off.",
            fingerprint,
        ),
        System(
            "tfidf",
            workflow(learned, "classify"),
            "1",
            "ml",
            "Word and character TF-IDF, logistic regression.",
            fingerprint,
        ),
        System(
            "guarded",
            workflow(lambda r: learned(r, True), "classify-with-review"),
            "1",
            "ml",
            "Adds a risk pattern and confidence rule to the classifier.",
            fingerprint,
        ),
    ]
    meta = json.loads((captures / "capture.json").read_text(encoding="utf-8"))
    if file_hash(HERE / "enquiries.tsv") != meta["dataset_sha256"]:
        raise ValueError("enquiry file differs from capture")
    for config in configs("http://127.0.0.1/local", meta["model"], meta["revision"]):
        name = config.name
        path = captures / f"{name}.jsonl"
        if (
            file_hash(path) != meta["response_sha256"][name]
            or prompt_id(config) != meta["prompt_ids"][name]
        ):
            raise ValueError(f"{name} recording or prompt changed")
        raw = replay(
            ReplayConfig(name=name, kind="replay", file=path.name, revision=meta["revision"]),
            path,
            cases,
            1,
        )
        systems.append(
            System(
                name,
                workflow(raw.predict, "local-llm"),
                meta["revision"],
                "replay",
                "Recorded local model response with live topic ranking. Original generation timings in JSONL.",
                digest([raw.fingerprint, prompt_id(config), fingerprint]),
            )
        )
    return systems


def study(out: Path, captures: Path) -> dict:
    cases = make_cases()
    systems = build_systems(cases, captures)
    schema = {
        "type": "object",
        "required": ["queue", "link", "valid", "raw"],
        "properties": {
            "queue": {"enum": LABELS},
            "valid": {"const": True},
            "link": {"enum": [None, *LINKS.values()]},
            "raw": {"type": "string"},
        },
        "additionalProperties": False,
    }
    suite = Suite(
        name="Workplace enquiry routing",
        classification=Classification(labels=LABELS, path="/queue", positive="review"),
        baseline="keywords",
        version="1",
        checks=[
            Check(kind="exact", path="/queue", title="Correct queue"),
            Check(kind="schema", value=schema, title="Valid intake record"),
        ],
        limits=Limits(
            min_pass_rate=0.75, max_review_rate=0.40, max_regressions=2, min_slice_size=4
        ),
        notes="Synthetic Australian workplace intake. Independent demonstration only. Public topic links, no legal advice or official endorsement. Link checks do not assess legal correctness.",
    )
    run = evaluate(suite, cases, systems)
    report = write_bundle(run, out)
    test = {c.id: c for c in cases if c.split == "test"}
    summary = {}
    for system in systems:
        name = system.name
        results = [(test[t.case_id], t.prediction) for t in run.trials[name] if t.case_id in test]
        if any(p is None for _, p in results):
            raise RuntimeError("Execution error in study")
        m = report.assessments[name].metrics
        review_count = sum(p.review for _, p in results)
        summary[name] = {
            "correct_queue": sum(c.expected == p.output["queue"] for c, p in results),
            "valid_label": sum(p.output["valid"] for _, p in results),
            "full_pass": m.passed,
            "critical_misses": m.critical,
            "review_requests": review_count,
            "review_hours_per_1000_at_6_minutes": round(100 * review_count / len(results), 2),
            "automated_without_link": sum(not p.review and not p.citations for _, p in results),
            "mean_tokens": m.resources["tokens"],
            "accepted": report.assessments[name].accepted,
        }
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("lens-runs/workplace"))
    parser.add_argument("--captures", type=Path, default=HERE / "recordings")
    args = parser.parse_args()
    study(args.out, args.captures)
