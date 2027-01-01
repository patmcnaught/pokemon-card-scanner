import math
import numpy as np


def _params(angle_deg, center, tx, ty):
    try:
        cx, cy = (float(v) for v in center)
        vals = [float(angle_deg), cx, cy, float(tx), float(ty)]
    except (TypeError, ValueError) as e:
        raise ValueError(f"invalid transform parameters: {e}") from None
    if not all(math.isfinite(v) for v in vals):
        raise ValueError("transform parameters must be finite")
    return vals


def _points(points) -> np.ndarray:
    try:
        p = np.array(points, dtype=np.float64)
    except (TypeError, ValueError) as e:
        raise ValueError(f"points must be numeric (N, 2): {e}") from None
    if p.size == 0:
        return np.zeros((0, 2))
    if p.ndim != 2 or p.shape[1] != 2:
        raise ValueError(f"points must have shape (N, 2), got {p.shape}")
    if not np.isfinite(p).all():
        raise ValueError("points must be finite")
    return p


def affine_matrix(angle_deg: float, center=(0.0, 0.0), tx: float = 0.0, ty: float = 0.0) -> np.ndarray:
    a, cx, cy, tx, ty = _params(angle_deg, center, tx, ty)
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return np.array([[c, -s, cx - c * cx + s * cy + tx],
                     [s, c, cy - s * cx - c * cy + ty]])


def transform_points(points, angle_deg: float, center=(0.0, 0.0), tx: float = 0.0, ty: float = 0.0) -> np.ndarray:
    m = affine_matrix(angle_deg, center, tx, ty)
    p = _points(points)
    return p @ m[:, :2].T + m[:, 2]


def inverse_transform_points(points, angle_deg: float, center=(0.0, 0.0), tx: float = 0.0,
                             ty: float = 0.0) -> np.ndarray:
    m = affine_matrix(angle_deg, center, tx, ty)
    p = _points(points)
    return (p - m[:, 2]) @ m[:, :2]          # rotation inverse is its transpose
