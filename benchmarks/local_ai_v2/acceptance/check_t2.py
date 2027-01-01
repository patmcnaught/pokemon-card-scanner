import math
import pytest
from conftest import load

m = load("uncertainty")
A = pytest.approx


@pytest.mark.parametrize("args,exp", [((2, 2, 0.1, 0.1), (50.0, 1.767767)), ((3, 1, 0.1, 0.1), (75.0, 1.976424)),
                                      ((3, 1, 0.2, 0.0), (75.0, 1.25)), ((2, 2, 0, 0), (50.0, 0.0)),
                                      ((1, 3, 0.0, 0.2), (25.0, 1.25))])
def test_uncertainty(args, exp):
    assert tuple(m.ratio_uncertainty(*args)) == A(exp, abs=1e-6)


def test_matches_finite_difference():
    a, b, sa, sb = 2.3, 1.7, 0.04, 0.07
    h = 1e-6
    f = lambda x, y: 100 * x / (x + y)
    da = (f(a + h, b) - f(a - h, b)) / (2 * h)
    db = (f(a, b + h) - f(a, b - h)) / (2 * h)
    assert m.ratio_uncertainty(a, b, sa, sb)[1] == A(math.hypot(da * sa, db * sb), abs=1e-6)


def test_interval():
    assert tuple(m.ratio_interval(3, 1, 0.1, 0.1)) == A((71.047152, 78.952848), abs=1e-6)
    assert tuple(m.ratio_interval(0.1, 10, 1.0, 0.0)) == A((0.0, 20.596020), abs=1e-6)
    assert tuple(m.ratio_interval(3, 1, 0.1, 0.1, k=0)) == A((75.0, 75.0), abs=1e-9)
    assert tuple(m.ratio_interval(10, 0.1, 0.0, 1.0)) == A((100 - 20.596020, 100.0), abs=1e-6)


@pytest.mark.parametrize("args", [(-1, 2, 0.1, 0.1), (0, 0, 0.1, 0.1), (2, 2, -0.1, 0.1), (2, 2, 0.1, math.nan),
                                  (math.inf, 2, 0.1, 0.1)])
def test_invalid(args):
    with pytest.raises(ValueError):
        m.ratio_uncertainty(*args)


@pytest.mark.parametrize("k", [-1.0, math.nan, math.inf])
def test_invalid_k(k):
    with pytest.raises(ValueError):
        m.ratio_interval(3, 1, 0.1, 0.1, k=k)
