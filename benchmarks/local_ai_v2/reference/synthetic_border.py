import numpy as np


def _int(name, v) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, np.integer)):
        raise TypeError(f"{name} must be an int, got {type(v).__name__}")
    return int(v)


def synthetic_card(width_px: int, height_px: int, border_px: int, dx: int = 0, dy: int = 0,
                   border_value: int = 255, inner_value: int = 64) -> np.ndarray:
    w, h, b = _int("width_px", width_px), _int("height_px", height_px), _int("border_px", border_px)
    dx, dy = _int("dx", dx), _int("dy", dy)
    bv, iv = _int("border_value", border_value), _int("inner_value", inner_value)
    if w < 1 or h < 1:
        raise ValueError("image size must be >= 1")
    if not (0 <= bv <= 255 and 0 <= iv <= 255) or bv == iv:
        raise ValueError("values must be in 0..255 and differ")
    left, right, top, bottom = b + dx, b - dx, b + dy, b - dy
    if min(left, right, top, bottom) < 1:
        raise ValueError("every border must be >= 1 px")
    if left + right >= w or top + bottom >= h:
        raise ValueError("inner rectangle would be empty")
    img = np.full((h, w), bv, dtype=np.uint8)
    img[top:h - bottom, left:w - right] = iv
    return img


def _run(line: np.ndarray, v: int) -> int:
    off = np.flatnonzero(line != v)
    if off.size == 0:
        raise ValueError("line is entirely border")
    return int(off[0])


def measure_borders(img: np.ndarray, border_value: int = 255) -> tuple[int, int, int, int]:
    if not isinstance(img, np.ndarray) or img.ndim != 2:
        raise ValueError("img must be a 2-D numpy array")
    h, w = img.shape
    row, col = img[h // 2, :], img[:, w // 2]
    return (_run(row, border_value), _run(row[::-1], border_value),
            _run(col, border_value), _run(col[::-1], border_value))
