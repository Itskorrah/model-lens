import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from modellens.stats import mcnemar, paired_interval, wilson


def test_known_values():
    assert wilson(5, 10) == pytest.approx((0.236593090512564, 0.763406909487436))
    assert paired_interval(0, 0, 12) == pytest.approx(
        (0.0125 ** (1 / 12) - 1, 1 - 0.0125 ** (1 / 12))
    )
    assert mcnemar(5, 1) == pytest.approx(14 / 64)
    assert mcnemar(0, 0) == 1
    assert mcnemar(10, 0) == pytest.approx(2 / 1024)
    assert mcnemar(4000, 3998) == pytest.approx(1 - math.comb(7998, 3999) / 2**7998)


@given(st.integers(0, 250), st.integers(0, 250), st.integers(1, 100))
def test_pair_symmetry_and_coverage_of_point(w, losses, t):
    n = w + losses + t
    lo, hi = paired_interval(w, losses, n)
    assert -1 <= lo <= (w - losses) / n <= hi <= 1
    assert paired_interval(losses, w, n) == pytest.approx((-hi, -lo))
    assert 0 <= mcnemar(w, losses) == mcnemar(losses, w) <= 1


@pytest.mark.ml
def test_paired_methods_against_scipy():
    import random

    stats = pytest.importorskip("scipy.stats")
    randomizer = random.Random(731)
    for n in [1, 2, 10, 80, 500, 5000, 100000]:
        for _ in range(12):
            wins = randomizer.randint(0, n)
            losses = randomizer.randint(0, n - wins)

            def bounds(k, size=n):
                lower = stats.beta.ppf(0.0125, k, size - k + 1) if k else 0
                upper = stats.beta.ppf(0.9875, k + 1, size - k) if k < size else 1
                return lower, upper

            a, b = bounds(wins)
            c, d = bounds(losses)
            p = stats.binomtest(wins, wins + losses).pvalue if wins + losses else 1.0
            assert paired_interval(wins, losses, n) == pytest.approx((a - d, b - c), abs=1e-9)
            assert mcnemar(wins, losses) == pytest.approx(p, abs=1e-9)
