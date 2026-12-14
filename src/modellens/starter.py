"""A tiny, editable replay experiment for the init command."""

from pathlib import Path

from .bundle import fresh_directory
from .serde import canonical

_CONFIG = """cases = "cases.jsonl"

[suite]
name = "Issue routing"
baseline = "current"
version = "1"

[suite.limits]
min_pass_rate = 0.75
max_regressions = 0

[[systems]]
name = "current"
kind = "replay"
revision = "1"
file = "current.jsonl"
notes = "Illustrative hand-written responses."

[[systems]]
name = "candidate"
kind = "replay"
revision = "2"
file = "candidate.jsonl"
notes = "Illustrative hand-written responses."
"""


def init(destination: Path) -> None:
    rows = [
        ("When is the next release?", "planning", "planning", "planning"),
        ("The installer crashes on startup.", "bug", "support", "bug"),
        ("How can I rotate the log?", "support", "support", "support"),
        ("The settings screen is blank.", "bug", "bug", "bug"),
    ]
    with fresh_directory(destination) as folder:
        (folder / "suite.toml").write_text(_CONFIG, encoding="utf-8", newline="\n")
        for column, name in enumerate(("cases", "current", "candidate"), 1):
            lines = []
            for i, row in enumerate(rows, 1):
                values = (
                    {"input": row[0], "expected": row[1]}
                    if column == 1
                    else {"output": row[column]}
                )
                lines.append(canonical({"id": f"issue-{i}", **values}))
            (folder / (name + ".jsonl")).write_text(
                "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
            )
