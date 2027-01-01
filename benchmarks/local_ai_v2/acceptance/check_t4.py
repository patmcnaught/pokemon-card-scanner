import numpy as np
import pytest
from conftest import load

m = load("synthetic_border")


def test_basic_layout():
    img = m.synthetic_card(10, 8, 2)
    assert img.shape == (8, 10) and img.dtype == np.uint8
    assert (img[:2] == 255).all() and (img[6:] == 255).all()
    assert (img[:, :2] == 255).all() and (img[:, 8:] == 255).all()
    assert (img[2:6, 2:8] == 64).all()


def test_offsets_roundtrip():
    img = m.synthetic_card(20, 30, 5, dx=2, dy=-1)
    assert img.shape == (30, 20)
    assert (img[4:24, 7:17] == 64).all() and (img == 64).sum() == 20 * 10
    assert tuple(m.measure_borders(img)) == (7, 3, 4, 6)


@pytest.mark.parametrize("w,h,b,dx,dy", [(100, 140, 10, 3, -4), (64, 48, 7, -6, 6), (3, 3, 1, 0, 0)])
def test_roundtrip_many(w, h, b, dx, dy):
    img = m.synthetic_card(w, h, b, dx, dy, border_value=10, inner_value=200)
    assert tuple(m.measure_borders(img, border_value=10)) == (b + dx, b - dx, b + dy, b - dy)


@pytest.mark.parametrize("args", [(10, 10, 2, 2, 0), (6, 6, 3, 0, 0), (0, 10, 1, 0, 0), (10, 10, 0, 0, 0),
                                  (10, 10, 2, 0, -2)])
def test_value_errors(args):
    with pytest.raises(ValueError):
        m.synthetic_card(*args)


@pytest.mark.parametrize("kw", [dict(border_value=256), dict(inner_value=-1), dict(border_value=64)])
def test_bad_values(kw):
    with pytest.raises(ValueError):
        m.synthetic_card(10, 10, 2, **kw)


@pytest.mark.parametrize("args", [(10.0, 10, 2), (10, 10, True), ("10", 10, 2)])
def test_type_errors(args):
    with pytest.raises(TypeError):
        m.synthetic_card(*args)


def test_measure_invalid():
    with pytest.raises(ValueError):
        m.measure_borders(np.zeros((4, 4, 3), np.uint8))
    with pytest.raises(ValueError):
        m.measure_borders(np.full((5, 5), 255, np.uint8))
