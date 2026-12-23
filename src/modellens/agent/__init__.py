"""Local coding-agent experiments."""

from .benchmark import history, prepare
from .capabilities import doctor
from .comparison import comparison
from .contract import Attempt, Check, Config, Design, Evidence, Profile, Task, Usage, Variant
from .decision import Decision, analyse
from .demo import benchmark_demo, replay
from .execute import plan, run
from .grading import calibrate, runtime
from .repository import import_git, inspect, load, suggestions
from .runners import Reply, Request, Runner
from .storage import compare, export, save, verify

__all__ = [
    "Attempt",
    "Check",
    "Config",
    "Decision",
    "Design",
    "Evidence",
    "Profile",
    "Reply",
    "Request",
    "Runner",
    "Task",
    "Usage",
    "Variant",
    "analyse",
    "benchmark_demo",
    "calibrate",
    "compare",
    "comparison",
    "doctor",
    "export",
    "history",
    "import_git",
    "inspect",
    "load",
    "plan",
    "prepare",
    "replay",
    "run",
    "runtime",
    "save",
    "suggestions",
    "verify",
]
