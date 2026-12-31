"""
Printed layout of a card from its catalog reference image (local cache only, never downloaded
here): does the design print a border around the card, or does the artwork run to the edge
(full art)? The automatic centering measurement uses this only to decide whether a printed
border exists to look for. The catalog image never supplies a border width or a ratio: catalog
renders are not exact (their border sums differ from the physical card by up to 0.3 mm) and
need not be centred.

Method: the reference image is scaled to the card's 63 x 88 mm (10 px/mm) and smoothed, and the
band 0.6 to 1.4 mm inside the left, right and top edges (inside any printed border; the bottom
is left out because of the copyright line) is followed along the middle 80% of each edge. Its
colour is smoothed along the edge over about 4 mm (textured borders such as glitter or cracked
ice vary over 1 to 2 mm; artwork over 5 to 20 mm) and, after removing a straight-line trend
(lighting, a foil gradient), varies little on a printed border and a lot on artwork. The middle of the three edges' 90th percentile variation
decides: above FULL_ART_MIN, full art; below BORDERED_MAX, bordered; between, unknown. On a
sample of 2,196 cached catalog images, 7% are above 20 and 7% between 15 and 20 (unknown, no
change to the measurement); printed borders on the development cards measure 0.3 to 11.3 and
the full-art Mewtwo ex 24.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

VERSION = "layout-v1"
FULL_ART_MIN = 20.0
BORDERED_MAX = 15.0
SMOOTH_PX = 40.0             # along-edge smoothing (4 mm): averages out glitter and cracked-ice textures
_cache: dict = {}
_lock = threading.Lock()


def _ref_dir() -> Path:
    from app.services.visual_match import REF_DIR
    return Path(os.getenv("CATALOG_IMAGES_DIR", str(REF_DIR)))


def band_variation(img: np.ndarray) -> dict:
    im = cv2.resize(img, (630, 880), interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(cv2.GaussianBlur(im, (0, 0), 3), cv2.COLOR_BGR2LAB).astype(np.float32) * np.array([100 / 255, 1, 1], np.float32)
    out = {}
    for e in ("left", "right", "top"):
        if e == "left":
            b = lab[88:792, 6:14].mean(axis=1)
        elif e == "right":
            b = lab[88:792, -14:-6].mean(axis=1)
        else:
            b = lab[6:14, 63:567].mean(axis=0)
        b = cv2.GaussianBlur(b.reshape(-1, 1, 3), (1, 0), sigmaX=0.01, sigmaY=SMOOTH_PX).reshape(-1, 3)
        n = len(b)
        X = np.stack([np.ones(n), np.linspace(-1, 1, n)], 1)
        beta, *_ = np.linalg.lstsq(X, b, rcond=None)
        out[e] = round(float(np.percentile(np.linalg.norm(b - X @ beta, axis=1), 90)), 2)
    return out


def classify_image(path) -> dict:
    img = cv2.imread(str(path)) if path else None
    if img is None:
        return {"version": VERSION, "layout": "unknown", "why": "no catalog reference image"}
    h, w = img.shape[:2]
    if not 0.66 <= w / h <= 0.78:
        return {"version": VERSION, "layout": "unknown", "why": f"catalog image is not card shaped ({w}x{h})"}
    v = band_variation(img)
    mid = sorted(v.values())[1]
    lay = "full_art" if mid >= FULL_ART_MIN else "bordered" if mid <= BORDERED_MAX else "unknown"
    return {"version": VERSION, "layout": lay, "band_variation": v, "source": Path(path).name}


def for_product(product_id) -> dict:
    """Layout for a catalog product, from the cached reference image (no download)."""
    if not product_id:
        return {"version": VERSION, "layout": "unknown", "why": "card not identified"}
    p = _ref_dir() / f"{product_id}_400w.jpg"
    key = (str(p), p.stat().st_mtime if p.exists() else None)
    with _lock:
        if key in _cache:
            return _cache[key]
    res = classify_image(p if p.exists() else None)
    with _lock:
        if len(_cache) > 4096:
            _cache.clear()
        _cache[key] = res
    return res


def for_card(card) -> Optional[dict]:
    pid = getattr(getattr(card, "catalog_entry", None), "product_id", None)
    return for_product(pid)
