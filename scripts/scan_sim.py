"""
Simulated flatbed/ADF scan of a card image, for benchmarks (not a substitute
for real fi-7160 scans).

Transformations (seeded, reproducible): resolution change, scanner background
(light or dark bed), perspective skew, rotation, uneven lighting, brightness
and colour shift, blur, sensor noise and dust specks, partial border clipping,
JPEG compression.
"""

from __future__ import annotations

import cv2
import numpy as np


def load_card(path) -> np.ndarray:
    """Load and trim to the card (removes white padding / transparent corners)."""
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"unreadable {path}")
    if img.ndim == 3 and img.shape[2] == 4:          # PNG with transparent corners
        alpha = img[..., 3:4].astype(np.float32) / 255
        img = (img[..., :3].astype(np.float32) * alpha + 240 * (1 - alpha)).astype(np.uint8)
    elif img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ys, xs = np.where(g < 236)
    if len(xs) > 100:
        img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return img


def simulate(card: np.ndarray, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    # resolution: card height 640..1050 px (about 185..300 DPI for an 88 mm card)
    h0 = int(rng.uniform(640, 1050))
    card = cv2.resize(card, (int(card.shape[1] * h0 / card.shape[0]), h0), interpolation=cv2.INTER_AREA)
    h, w = card.shape[:2]
    bg = float(rng.choice([rng.uniform(225, 248), rng.uniform(15, 40)]))
    pad_y, pad_x = int(h * 0.12), int(w * 0.14)
    canvas = np.full((h + 2 * pad_y, w + 2 * pad_x, 3), bg, np.float32)
    canvas[pad_y:pad_y + h, pad_x:pad_x + w] = card
    # perspective skew + rotation
    j = lambda: rng.uniform(-0.012, 0.012) * w
    src = np.float32([[pad_x, pad_y], [pad_x + w, pad_y], [pad_x + w, pad_y + h], [pad_x, pad_y + h]])
    dst = src + np.float32([[j(), j()] for _ in range(4)])
    M = cv2.getPerspectiveTransform(src, dst)
    canvas = cv2.warpPerspective(canvas, M, (canvas.shape[1], canvas.shape[0]), borderValue=(bg, bg, bg))
    R = cv2.getRotationMatrix2D((canvas.shape[1] / 2, canvas.shape[0] / 2), float(rng.uniform(-3, 3)), 1.0)
    canvas = cv2.warpAffine(canvas, R, (canvas.shape[1], canvas.shape[0]), borderValue=(bg, bg, bg))
    # uneven lighting, brightness, colour shift
    H, W = canvas.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    ang = rng.uniform(0, 2 * np.pi)
    grad = 1 + rng.uniform(0.0, 0.12) * ((np.cos(ang) * xx / W + np.sin(ang) * yy / H) - 0.5)
    canvas = canvas * grad[..., None] * rng.uniform(0.9, 1.08) * rng.uniform(0.94, 1.06, 3)
    # blur, noise, dust
    canvas = cv2.GaussianBlur(canvas, (0, 0), float(rng.uniform(0.4, 1.2)))
    canvas += rng.normal(0, rng.uniform(1.5, 4), canvas.shape)
    for _ in range(int(rng.integers(0, 12))):
        c = (int(rng.integers(0, W)), int(rng.integers(0, H)))
        cv2.circle(canvas, c, int(rng.integers(1, 3)), float(rng.choice([20, 235])) * np.ones(3), -1)
    # partial border clipping on one side (scan area cutting the card edge)
    if rng.random() < 0.3:
        side, frac = int(rng.integers(0, 4)), rng.uniform(0.08, 0.135)
        if side == 0:
            canvas = canvas[int(H * frac):]
        elif side == 1:
            canvas = canvas[:H - int(H * frac)]
        elif side == 2:
            canvas = canvas[:, int(W * frac):]
        else:
            canvas = canvas[:, :W - int(W * frac)]
    out = np.clip(canvas, 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(70, 92))])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)
