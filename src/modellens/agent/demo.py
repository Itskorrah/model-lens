"""Parcel Desk. Offline replay of scripted edits and check observations."""

from __future__ import annotations

from ..models import Limits
from ..serde import digest
from .contract import Attempt, Check, Config, Design, Evidence, Profile, Result, Task, Usage
from .decision import schedule, select
from .guidance import difference, inventory, variants

GUIDE = """# Parcel Desk
Prefer short explanations for small changes.
Prefer short explanations for small changes.
Optional: Consider negative values as returns.
Describe the change in plain English.
"""

# Family, request, before, captured edit, expected check observation for a missing hint.
EXAMPLES = [
    ("trim", "Trim padding in address labels.", "return label", "return label.strip()"),
    (
        "tax",
        "Extract the fixed rate into a named constant.",
        "return net * 0.1",
        "rate = 0.1\n    return net * rate",
    ),
    ("postcode", "Add a test for zero padded postcodes.", "pass", "assert postcode(8) == '0008'"),
    ("empty", "Support empty manifests.", "return rows[0]", "return rows[0] if rows else None"),
    (
        "returns",
        "Keep returned units in the stock adjustment.",
        "return abs(units)",
        "return units",
    ),
    ("rounding", "Round parcel fees to cents.", "return fee", "return round(fee, 2)"),
    (
        "address",
        "Preserve address order when deduplicating.",
        "return set(lines)",
        "return list(dict.fromkeys(lines))",
    ),
    (
        "weights",
        "Extract a conversion factor for kilograms.",
        "return grams / 1000",
        "scale = 1000\n    return grams / scale",
    ),
    ("tracking", "Cover a missing tracking number.", "pass", "assert tracking(None) == ''"),
    ("capacity", "Allow a parcel at the weight limit.", "return kg < limit", "return kg <= limit"),
    ("zone", "Case fold delivery zones.", "return zone", "return zone.casefold()"),
    ("weekend", "Exclude Sundays from dispatch.", "return True", "return day != 6"),
]


def replay(positive: bool = False, only: tuple[str, str] | None = None) -> Evidence:
    base = {"AGENTS.md": GUIDE}
    profiles = [
        Profile(name="concise", path="AGENTS.md", lines=[3 if positive else 4]),
        Profile(
            name="verbose",
            path="AGENTS.md",
            lines=[4],
            replace="Consider negative values as returns in each detailed explanation.",
        ),
    ]
    cfg = Config(
        version=1,
        guidance=digest(base),
        profiles=profiles,
        provider="replay",
        objective="cost_usd",
        limits=Limits(min_cases=4, max_regressions=0, min_pass_rate=0.75),
        min_gain=0.001,
    )
    vs, material = variants(cfg, base)
    tasks = []
    for i, (family, request, before, _) in enumerate(EXAMPLES):
        tasks.append(
            Task(
                version=1,
                id=family,
                base=digest([family, before]),
                description=request,
                family=family,
                group=["repair", "refactor", "test", "edge"][i % 4],
                split="tune" if i < 4 else "test",
                files=["parcel.py"],
                edit=["parcel.py"],
                protected=["checks.py"],
                target=Check(
                    argv=["python", "checks.py", family],
                    success="OK",
                    failure="AssertionError",
                    count=1,
                ),
                regression=Check(
                    argv=["python", "checks.py", "suite"],
                    success="OK",
                    failure="AssertionError",
                    count=8,
                ),
                critical=family == "returns",
                manual="Scripted fixture",
                reviewed=True,
            )
        )
    d = Design(
        config=cfg,
        tasks=tasks,
        variants=vs,
        backend="replay",
        runtime="Parcel Desk v1",
        adapter="Simulated editor v1",
        calibration=digest(EXAMPLES),
        private=True,
        diagnostic=only is not None,
    )
    rows: list[Attempt] = []

    def capture(task: Task, name: str, r: int) -> None:
        family, _, before, expected = EXAMPLES[tasks.index(task)]
        text = material[name]["AGENTS.md"]
        edited = (
            "return max(0, units)"
            if family == "returns" and "negative values" not in text
            else expected
        )
        header = "def adjust(units):\n    " if family == "returns" else ""
        patch = difference(
            {"parcel.py": header + before + "\n"}, {"parcel.py": header + edited + "\n"}
        )
        work = len(text) + len(task.description)
        rows.append(
            Attempt(
                task=family,
                profile=name,
                repeat=r,
                variant=d.variant(name).identity,
                status="graded",
                checks=[
                    Result(status="passed" if edited == expected else "assertion", count=1, ms=11),
                    Result(status="passed", count=8, ms=19),
                ],
                calls=[
                    Usage(
                        input=work, output=25, usd=round(work / 10000, 5), actions=["read", "edit"]
                    )
                ],
                ms=work * 4,
                lines=2 + edited.count("\n"),
                diff=patch,
                changes=inventory(
                    {"parcel.py": header + before + "\n"}, {"parcel.py": header + edited + "\n"}
                ),
                request=digest([task.description, text, before]),
            )
        )

    lock = None
    if only:
        for task in tasks:
            if task.id == only[0]:
                capture(task, only[1], 1)
        if not rows:
            raise ValueError("unknown task")
    else:
        for row in schedule(d, "tune", [v.name for v in vs]):
            capture(*row)
        lock, _ = select(d, rows)
        if lock.name:
            for row in schedule(d, "test", ["current", lock.name]):
                capture(*row)
    return Evidence(design=d, attempts=rows, lock=lock, cap=28, created="Parcel Desk replay v1")


def benchmark_demo(only: tuple[str, str] | None = None) -> Evidence:
    """Counterfactual scripted editor. No claims about real model effort."""
    from .contract import Event

    baseline = replay()
    cfg = Config(
        version=1,
        provider="replay",
        guidance=baseline.design.config.guidance,
        experiment="explore",
        effort="high",
        model="parcel-simulation",
        objective="tokens",
        profiles=[Profile(name="xhigh", effort="xhigh"), Profile(name="max", effort="max")],
    )
    vs, _ = variants(cfg, {"AGENTS.md": GUIDE})
    design = baseline.design.model_copy(
        update={"config": cfg, "variants": vs, "diagnostic": bool(only)}
    )
    rows = []
    for t, name, _r in schedule(design, "all", [v.name for v in vs]):
        if only and (t.id, name) != only:
            continue
        depth = ["current", "xhigh", "max"].index(name)
        source = "concise" if depth == 0 and t.critical else "current"
        row = next(a for a in baseline.attempts if a.task == t.id and a.profile == source)
        steps = [
            Event(kind="explore", program="ls", ok=True, ms=40),
            Event(kind="read", program="cat", paths=["parcel.py"], ok=True, ms=70),
            Event(kind="write", program="sed", paths=["parcel.py"], ok=True, ms=105),
        ]
        steps.extend(
            Event(kind="test", program="python", ok=True, ms=400) for _ in range(depth + 1)
        )
        units = 1000 + len(t.description) * 5
        call = Usage(
            input=units + depth * 300,
            cached=250,
            output=200 + depth * 150,
            reasoning=65 + depth * 80,
            events=steps,
            actions=["tool"] * len(steps),
        )
        rows.append(
            row.model_copy(
                update={
                    "profile": name,
                    "variant": design.variant(name).identity,
                    "calls": [call],
                    "ms": float(units * 5 + depth * 3200),
                    "request": digest([t.id, depth]),
                }
            )
        )
    return Evidence(
        design=design, attempts=rows, lock=None, cap=36, created="Parcel Desk effort simulation v1"
    )
