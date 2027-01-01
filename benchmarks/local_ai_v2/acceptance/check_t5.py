import math
import numpy as np
import pytest
from conftest import load

m = load("transform")


def close(a, b, tol=1e-9):
    return np.allclose(np.asarray(a, float), np.asarray(b, float), atol=tol, rtol=0)


def test_examples():
    assert close(m.transform_points([[10, 0]], 90), [[0, 10]])
    assert close(m.transform_points([[2, 1]], 180, center=(1, 1)), [[0, 1]])
    assert close(m.transform_points([[0, 0], [1, 0]], 0, tx=5, ty=-2), [[5, -2], [6, -2]])
    assert close(m.affine_matrix(90), [[0, -1, 0], [1, 0, 0]], 1e-12)


def test_general_formula_and_matrix_agree():
    rng = np.random.default_rng(3)
    P = rng.uniform(-50, 50, (100, 2))
    a, (cx, cy), tx, ty = 33.0, (4.0, 7.0), 2.0, 3.0
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    exp = np.column_stack([cx + (P[:, 0] - cx) * c - (P[:, 1] - cy) * s + tx,
                           cy + (P[:, 0] - cx) * s + (P[:, 1] - cy) * c + ty])
    out = m.transform_points(P, a, (cx, cy), tx, ty)
    assert out.dtype == np.float64 and out.shape == (100, 2) and close(out, exp)
    M = np.asarray(m.affine_matrix(a, (cx, cy), tx, ty))
    assert M.shape == (2, 3) and close(np.column_stack([P, np.ones(100)]) @ M.T, exp)


def test_inverse_roundtrip():
    P = np.array([[1.5, -2.0], [300.0, 400.0], [0.0, 0.0]])
    Q = m.transform_points(P, -71.5, (120, 80), -4, 9)
    assert close(m.inverse_transform_points(Q, -71.5, (120, 80), -4, 9), P)


def test_empty_and_no_mutation():
    assert m.transform_points(np.zeros((0, 2)), 10).shape == (0, 2)
    assert m.inverse_transform_points([], 10).shape == (0, 2)
    P = np.array([[1.0, 2.0]])
    m.transform_points(P, 45, (3, 3), 1, 1)
    assert (P == [[1.0, 2.0]]).all()


@pytest.mark.parametrize("pts", [[[1, 2, 3]], [1, 2], [["a", "b"]], [[1, np.nan]]])
def test_bad_points(pts):
    with pytest.raises(ValueError):
        m.transform_points(pts, 10)


@pytest.mark.parametrize("kw", [dict(angle_deg=np.inf), dict(angle_deg=10, center=(np.nan, 0)),
                                dict(angle_deg=10, tx=np.inf)])
def test_bad_params(kw):
    with pytest.raises(ValueError):
        m.transform_points([[1, 2]], **kw)
