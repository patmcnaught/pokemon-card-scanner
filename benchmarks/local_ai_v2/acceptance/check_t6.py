import math
import numpy as np
import pytest
from conftest import load

m = load("accuracy_report")
A = lambda v: pytest.approx(v, rel=1e-6, abs=1e-6)
KEYS = {"n", "mae", "rmse", "median", "p95", "max", "bias"}


def test_examples():
    r = m.accuracy_report([1, 2, 3], [1, 1, 1])
    assert set(r) == KEYS and r["n"] == 3 and isinstance(r["n"], int)
    assert (r["mae"], r["rmse"], r["median"], r["p95"], r["max"], r["bias"]) == \
        (A(1.0), A(1.290994), A(1.0), A(1.9), A(2.0), A(1.0))
    r = m.accuracy_report([0.5], [1.0])
    assert (r["mae"], r["rmse"], r["median"], r["p95"], r["max"], r["bias"]) == \
        (A(0.5), A(0.5), A(0.5), A(0.5), A(0.5), A(-0.5))
    r = m.accuracy_report([1, 2, 3, 4], [2, 2, 2, 2])
    assert (r["mae"], r["rmse"], r["median"], r["p95"], r["max"], r["bias"]) == \
        (A(1.0), A(1.224745), A(1.0), A(1.85), A(2.0), A(0.5))


def test_against_numpy_and_types():
    rng = np.random.default_rng(1)
    p, t = rng.normal(0, 2, 501), rng.normal(0, 2, 501)
    e = p - t
    r = m.accuracy_report(list(p), tuple(t))
    assert r["p95"] == A(np.percentile(np.abs(e), 95)) and r["median"] == A(np.median(np.abs(e)))
    assert r["rmse"] == A(math.sqrt(np.mean(e**2))) and r["bias"] == A(e.mean())
    assert all(type(r[k]) is float for k in KEYS - {"n"})


def test_within_tolerance():
    assert m.within_tolerance([1, 2, 3], [1, 1, 1], 1.0) == A(2 / 3)
    assert m.within_tolerance([1, 2, 3], [1, 1, 1], 0.0) == A(1 / 3)


@pytest.mark.parametrize("p,t", [([], []), ([1, 2], [1]), ([1, np.nan], [1, 1]), ([1, np.inf], [1, 1]),
                                 (["a"], [1])])
def test_invalid(p, t):
    with pytest.raises(ValueError):
        m.accuracy_report(p, t)


@pytest.mark.parametrize("tol", [-0.1, np.nan, np.inf])
def test_bad_tol(tol):
    with pytest.raises(ValueError):
        m.within_tolerance([1], [1], tol)
