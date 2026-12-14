"""Opt-in action timing. A trace belongs to a single request."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import Lock
from time import perf_counter_ns
from typing import Literal, TypeVar

from .models import Step

_T = TypeVar("_T")
Kind = Literal["tool", "model", "delegate", "retry"]


class Trace:
    """Record start order, duration and outcome, without arguments, results or exception bodies."""

    def __init__(self, *, agent: str | None = None) -> None:
        self._agent = agent
        self._lock = Lock()
        self._steps: list[Step | None] = []

    @property
    def steps(self) -> list[Step]:
        with self._lock:
            if None in self._steps:
                raise RuntimeError("wait for in-flight actions before reading a trace")
            return [s for s in self._steps if s is not None]

    @contextmanager
    def span(
        self, name: str, *, kind: Kind = "tool", agent: str | None = None, detail: str | None = None
    ) -> Iterator[None]:
        """Wrap a sync or awaited call. Failures are recorded and then re-raised."""
        metadata = Step(name=name, kind=kind, agent=agent or self._agent, detail=detail)
        with self._lock:
            index = len(self._steps)
            self._steps.append(None)
        start = perf_counter_ns()
        ok = False
        try:
            yield
            ok = True
        finally:
            elapsed = (perf_counter_ns() - start) / 1_000_000
            with self._lock:
                self._steps[index] = metadata.model_copy(
                    update={"latency_ms": elapsed, "status": "ok" if ok else "error"}
                )

    def call(
        self,
        name: str,
        action: Callable[[], _T],
        *,
        kind: Kind = "tool",
        agent: str | None = None,
        detail: str | None = None,
    ) -> _T:
        with self.span(name, kind=kind, agent=agent, detail=detail):
            return action()

    def denied(
        self, name: str, *, kind: Kind = "tool", agent: str | None = None, detail: str | None = None
    ) -> None:
        """Log a rejection already made by the caller. This never executes or blocks a tool."""
        with self._lock:
            self._steps.append(
                Step(
                    name=name, kind=kind, agent=agent or self._agent, status="denied", detail=detail
                )
            )
