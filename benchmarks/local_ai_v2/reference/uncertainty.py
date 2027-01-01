import math


def _check(name: str, v: float) -> float:
    v = float(v)
    if not math.isfinite(v) or v < 0:
        raise ValueError(f"{name} must be finite and >= 0, got {v}")
    return v


def ratio_uncertainty(a: float, b: float, sigma_a: float, sigma_b: float) -> tuple[float, float]:
    a, b = _check("a", a), _check("b", b)
    sa, sb = _check("sigma_a", sigma_a), _check("sigma_b", sigma_b)
    s = a + b
    if s == 0:
        raise ValueError("a + b must be > 0")
    p = 100.0 * a / s
    da, db = 100.0 * b / s**2, -100.0 * a / s**2
    return p, math.hypot(da * sa, db * sb)


def ratio_interval(a: float, b: float, sigma_a: float, sigma_b: float, k: float = 2.0) -> tuple[float, float]:
    k = _check("k", k)
    p, sp = ratio_uncertainty(a, b, sigma_a, sigma_b)
    return max(0.0, p - k * sp), min(100.0, p + k * sp)
