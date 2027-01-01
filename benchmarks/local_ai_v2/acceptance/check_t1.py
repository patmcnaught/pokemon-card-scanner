import math
import pytest
from conftest import load

m = load("centering")
A = pytest.approx


def test_examples():
    r = m.centering_percentages(2.0, 2.0, 3.0, 1.0)
    assert tuple(r["left_right"]) == A((50.0, 50.0), abs=1e-9)
    assert tuple(r["top_bottom"]) == A((75.0, 25.0), abs=1e-9)
    assert r["worst_pct"] == A(75.0, abs=1e-9)
    r = m.centering_percentages(1.5, 2.5, 2.0, 2.0)
    assert tuple(r["left_right"]) == A((37.5, 62.5), abs=1e-9) and r["worst_pct"] == A(62.5, abs=1e-9)


def test_zero_border_allowed():
    assert tuple(m.centering_percentages(0.0, 2.0, 1.0, 1.0)["left_right"]) == A((0.0, 100.0), abs=1e-9)


def test_no_rounding_and_ints():
    r = m.centering_percentages(1, 2, 1, 1)
    assert r["left_right"][0] == A(100 / 3, abs=1e-9) and r["left_right"][1] == A(200 / 3, abs=1e-9)


def test_format_ratio():
    assert m.format_ratio(37.5, 62.5) == "63/37"
    assert m.format_ratio(50.0, 50.0) == "50/50"
    assert m.format_ratio(54.5, 45.5) == "55/45"
    assert m.format_ratio(62.5, 37.5) == "63/37"
    assert m.format_ratio(100.0, 0.0) == "100/0"


@pytest.mark.parametrize("args", [(-1, 2, 2, 2), (0, 0, 2, 2), (2, 2, 0, 0), (math.nan, 2, 2, 2), (2, math.inf, 2, 2)])
def test_value_errors(args):
    with pytest.raises(ValueError):
        m.centering_percentages(*args)


@pytest.mark.parametrize("args", [(True, 2, 2, 2), ("2", 2, 2, 2), (None, 2, 2, 2)])
def test_type_errors(args):
    with pytest.raises(TypeError):
        m.centering_percentages(*args)


@pytest.mark.parametrize("args", [(101, -1), (math.nan, 50), (-0.5, 100.5)])
def test_format_ratio_invalid(args):
    with pytest.raises(ValueError):
        m.format_ratio(*args)
