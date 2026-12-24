"""Create a disposable Parcel Desk history. No provider calls or grader execution."""

import argparse
import json
import subprocess
from pathlib import Path

from modellens.agent import import_git
from modellens.agent.demo import GUIDE
from modellens.agent.repository import initialise

HARNESS = """import unittest
from parcel import adjust


class Target(unittest.TestCase):
    def test_adjustment(self):
        self.assertEqual(adjust(-3), EXPECTED, 'signed adjustment')


class Existing(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(adjust(2), 2)
"""


def create(root: Path, image: str | None = None, native: bool = False) -> Path:
    root.mkdir(mode=0o700, parents=True)

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "core.autocrlf=false",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "user.name=Parcel",
                "-c",
                "user.email=parcel@example.invalid",
                *args,
            ],
            cwd=root,
            text=True,
        ).strip()

    git("init", "-q")
    # The general replay guide describes returns. This history instead uses
    # signed stock movements, where outbound backorders have negative units.
    guide = GUIDE.replace("negative values as returns", "negative values carefully")
    (root / "AGENTS.md").write_bytes((guide if native else GUIDE).encode())
    (root / "answer.txt").write_bytes(b"never projected\n")
    if native:
        (root / "test_visible.py").write_bytes(
            b"import unittest\nfrom parcel import adjust\nclass Visible(unittest.TestCase):\n    def test_direction(self):\n        self.assertLess(adjust(-1), 0)\n"
        )
        git("add", "test_visible.py")
    for phase, description, base, fixed, expected in [
        ("tune", "Keep the sign of inventory adjustments.", "abs(units)", "units", "-3"),
        (
            "test",
            "Negative adjustments are outbound backorders. Double their quantity, "
            "preserve the sign and leave other adjustments unchanged."
            if native
            else "Charge double for outbound backorders.",
            "abs(units) * 2 if units < 0 else units",
            "units * 2 if units < 0 else units",
            "-6",
        ),
    ]:

        def source(value):
            return f"def adjust(units):\n    return {value}\n"

        (root / "parcel.py").write_bytes(source(base).encode())
        git("add", "AGENTS.md", "parcel.py", "answer.txt")
        git("commit", "-qm", "Start " + phase)
        (root / "parcel.py").write_bytes(source(fixed).encode())
        (root / "test_review.py").write_bytes(HARNESS.replace("EXPECTED", expected).encode())
        git("add", "parcel.py", "test_review.py")
        git("commit", "-qm", "Private answer " + phase)
        control = root / ".model-lens"
        if phase == "tune":
            initialise(root, control)
        [task_id] = import_git(root, git("rev-parse", "HEAD"), control / "tasks")
        path = control / "tasks" / (task_id + ".jsonl")
        task = json.loads(path.read_text(encoding="utf-8"))
        task.update(
            id=phase,
            split=phase,
            family="stock" if phase == "tune" else "charges",
            description=description,
            reviewed=True,
        )
        if native:
            task["files"].append("test_visible.py")
        task["target"]["failure"] = "signed adjustment"
        path.write_text(json.dumps(task) + "\n", encoding="utf-8")
    config = control / "experiment.toml"
    config.write_text(
        f'''version = 1
provider = "fixture"
guidance = "{git("rev-parse", "HEAD")}"
objective = "cost_usd"
{f'image = "{image}"' if image else ""}
[limits]
min_cases = 1
min_pass_rate = 1.0
max_regressions = 0
[[profiles]]
name = "concise"
path = "AGENTS.md"
lines = [3]
''',
        encoding="utf-8",
    )
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--image")
    parser.add_argument("--native", action="store_true", help="Include a visible development test")
    args = parser.parse_args()
    print(create(args.root, args.image, args.native))
