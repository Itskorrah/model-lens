"""Small-sample inference for paired binary outcomes. Cases are the sampling unit."""

from __future__ import annotations

import math
from functools import lru_cache


def wilson(successes: int, n: int) -> tuple[float, float]:
    """Two-sided 95% Wilson score interval for a single pass proportion."""
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError("expected 0 <= successes <= n, with n positive")
    z = 1.959963984540054
    den = n + z * z
    mid = (successes + z * z / 2) / den
    width = z * math.sqrt(successes * (n - successes) / n + z * z / 4) / den
    return (0.0 if not successes else mid - width, 1.0 if successes == n else mid + width)


def _upper_tail(k: int, n: int, p: float) -> float:
    """P(Binomial(n,p) >= k) on the decreasing side of the PMF, k >= np."""
    if p == 0:
        return 0.0
    log_mass = (
        math.lgamma(n + 1)
        - math.lgamma(k + 1)
        - math.lgamma(n - k + 1)
        + k * math.log(p)
        + (n - k) * math.log1p(-p)
    )
    term = total = math.exp(log_mass)
    odds = p / (1 - p)
    for i in range(k, n):
        term *= (n - i) / (i + 1) * odds
        total += term
        if term <= total * 1e-16:
            break
    return min(total, 1.0)


@lru_cache(maxsize=4096)
def _lower(k: int, n: int) -> float:
    """One-sided Clopper-Pearson bound with 1.25% tail probability."""
    if not k:
        return 0.0
    lo, hi = 0.0, k / n
    for _ in range(56):
        mid = (lo + hi) / 2
        if mid in (lo, hi):
            break
        if _upper_tail(k, n, mid) > 0.0125:
            hi = mid
        else:
            lo = mid
    return lo


def paired_interval(wins: int, losses: int, n: int) -> tuple[float, float]:
    """Simultaneous bounds on P(win) and P(loss), differenced for a conservative 95% CI."""
    if n < 1 or min(wins, losses) < 0 or wins + losses > n:
        raise ValueError("invalid paired counts")
    return _lower(wins, n) + _lower(n - losses, n) - 1, 1 - _lower(losses, n) - _lower(n - wins, n)


def mcnemar(wins: int, losses: int) -> float:
    """Exact two-sided conditional test. No discordant pairs gives no evidence of change."""
    if min(wins, losses) < 0:
        raise ValueError("negative counts")
    if abs(wins - losses) < 2:
        return 1.0
    return min(1.0, 2 * _upper_tail(max(wins, losses), wins + losses, 0.5))
