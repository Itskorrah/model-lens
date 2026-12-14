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
