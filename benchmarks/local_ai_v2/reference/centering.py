import math
from numbers import Real


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, Real):
        raise TypeError(f"expected a real number, got {type(v).__name__}")
    v = float(v)
    if not math.isfinite(v) or v < 0:
        raise ValueError(f"border must be finite and >= 0, got {v}")
    return v


def _pair(a, b) -> tuple[float, float]:
    a, b = _num(a), _num(b)
    if a + b == 0:
        raise ValueError("both borders on an axis are 0")
    p = 100.0 * a / (a + b)
    return p, 100.0 - p


def centering_percentages(left: float, right: float, top: float, bottom: float) -> dict:
    lr, tb = _pair(left, right), _pair(top, bottom)
    return {"left_right": lr, "top_bottom": tb, "worst_pct": max(*lr, *tb)}


def format_ratio(a_pct: float, b_pct: float) -> str:
    for v in (a_pct, b_pct):
        if isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v) or not 0 <= v <= 100:
            raise ValueError(f"percentage must be finite and in 0..100, got {v!r}")
    x = math.floor(max(a_pct, b_pct) + 0.5)
    return f"{x}/{100 - x}"
