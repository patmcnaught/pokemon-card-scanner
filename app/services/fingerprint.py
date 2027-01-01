"""Physical-card fingerprint from the card back's fine surface detail (milestone 11).

Every Pokémon card back carries the same printed design, so two backs can always be aligned.
After alignment (SIFT homography, then a phase-correlation shift per tile to absorb paper warp)
the high-pass detail of two scans of the same physical card agrees closely, while two different
cards (including two copies of one product) agree much less: halftone registration, paper
texture, specks and wear differ from sheet to sheet.

Measured on the 22 real cards scanned twice on 2026-12-29 (batches 141349 and 165012, 600 DPI):
same card 0.621 to 0.795 (median 0.765), different cards at most 0.547 over all 462 cross pairs;
every card's own rescan scored best among the 22 backs (smallest margin 0.177). Fronts were also
tried and do not separate copies of one product (three Mega Gardevoir ex copies 0.695 to 0.741
vs same card from 0.704), so only backs are used.

The score is evidence for the reconciliation, never a decision on its own: identity (product,
set and number or artwork) is always required, and a person decides whatever stays ambiguous."""

from __future__ import annotations

import threading
from collections import OrderedDict
from pathlib import Path
from typing import Optional

import numpy as np

VERSION = "fingerprint-v2"
SIZE = 2000            # card height in pixels for the comparison (about 290 DPI)
TILES = (4, 6)         # tiles across and down
INSET = 0.08           # border share left out (cut edges, rounded corners)
SIGMA = 1.0            # high-pass: image minus a Gaussian blur of this sigma
MIN_INLIERS = 40       # alignment needs this many SIFT inliers
SURF_MATCH = 0.60      # this or more: the same physical back
SURF_DIFF = 0.45       # this or less: a different physical card
# Blur and noise raise every pair's score a little (the shared back design shows through), so a
# match must also stand out from the same scan compared with other cards' backs (a cohort):
# augmented real rescans kept a margin of 0.152 or more, different cards at most 0.136.
SURF_COHORT_MARGIN = 0.14
COHORT_SIZE = 5
_lock = threading.Lock()


class _LRU:
    def __init__(self, n: int):
        self.n, self.d = n, OrderedDict()

    def get(self, k, make):
        with _lock:
            if k in self.d:
                self.d.move_to_end(k)
                return self.d[k]
        v = make()
        with _lock:
            self.d[k] = v
            while len(self.d) > self.n:
                self.d.popitem(last=False)
        return v


_prep = _LRU(160)


def _prepare(path: str, dpi=None):
    """Grey card crop at SIZE pixels tall plus its SIFT features (cached per file)."""
    import cv2
    from app.services.card_visual import crop_card

    def make():
        img = cv2.imread(str(path))
        if img is None:
            return None
        g = cv2.cvtColor(crop_card(img, dpi), cv2.COLOR_BGR2GRAY)
        s = SIZE / g.shape[0]
        g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        k, d = cv2.SIFT_create(3000).detectAndCompute(g, None)
        return g, k, d
    return _prep.get((str(path), dpi), make)


def _hp(x, s=SIGMA):
    import cv2
    x = x.astype(np.float32)
    return x - cv2.GaussianBlur(x, (0, 0), s)


def _tile_score(a, w) -> Optional[float]:
    import cv2
    h, W = a.shape
    y0, x0 = int(h * INSET), int(W * INSET)
    nx, ny = TILES
    th, tw = (h - 2 * y0) // ny, (W - 2 * x0) // nx
    vals = []
    for i in range(ny):
        for j in range(nx):
            ta = a[y0 + i * th:y0 + (i + 1) * th, x0 + j * tw:x0 + (j + 1) * tw].astype(np.float32)
            tb = w[y0 + i * th:y0 + (i + 1) * th, x0 + j * tw:x0 + (j + 1) * tw].astype(np.float32)
            if ta.std() < 3 or tb.std() < 3:
                continue
            win = cv2.createHanningWindow(ta.shape[::-1], cv2.CV_32F)
            (dx, dy), _ = cv2.phaseCorrelate(ta, tb, win)
            tb = cv2.warpAffine(tb, np.float32([[1, 0, -dx], [0, 1, -dy]]), ta.shape[::-1],
                                flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            ha, hb = _hp(ta)[4:-4, 4:-4], _hp(tb)[4:-4, 4:-4]
            ha = (ha - ha.mean()) / (ha.std() + 1e-6)
            hb = (hb - hb.mean()) / (hb.std() + 1e-6)
            vals.append(float((ha * hb).mean()))
    return float(np.median(vals)) if len(vals) >= 6 else None


def _align(pa, pb):
    import cv2
    ga, ka, da = pa
    gb, kb, db = pb
    if da is None or db is None or len(ka) < MIN_INLIERS or len(kb) < MIN_INLIERS:
        return None, 0
    m = cv2.BFMatcher().knnMatch(db, da, k=2)
    good = [x[0] for x in m if len(x) == 2 and x[0].distance < 0.75 * x[1].distance]
    if len(good) < MIN_INLIERS:
        return None, 0
    src = np.float32([kb[x.queryIdx].pt for x in good])
    dst = np.float32([ka[x.trainIdx].pt for x in good])
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    if H is None or int(inl.sum()) < MIN_INLIERS:
        return None, 0
    return cv2.warpPerspective(gb, H, (ga.shape[1], ga.shape[0])), int(inl.sum())


def _rot180(p):
    import cv2
    g, _, _ = p
    r = cv2.rotate(g, cv2.ROTATE_180)
    k, d = cv2.SIFT_create(3000).detectAndCompute(r, None)
    return r, k, d


_rot = _LRU(160)


def compare_backs(path_a, path_b, dpi_a=None, dpi_b=None) -> dict:
    """Surface agreement of two back scans: {"score", "inliers", "flipped", "verdict"}.
    verdict: match | different | uncertain | unavailable."""
    if not path_a or not path_b:
        return {"score": None, "inliers": 0, "flipped": False, "verdict": "unavailable"}
    pa, pb = _prepare(path_a, dpi_a), _prepare(path_b, dpi_b)
    if pa is None or pb is None:
        return {"score": None, "inliers": 0, "flipped": False, "verdict": "unavailable"}
    best = None
    for flip in (False, True):
        q = _rot.get((str(path_b), dpi_b), lambda: _rot180(pb)) if flip else pb
        w, n = _align(pa, q)
        if w is None:
            continue
        s = _tile_score(pa[0], w)
        if s is not None and (best is None or n > best["inliers"]):
            best = {"score": round(s, 4), "inliers": n, "flipped": flip}
    if best is None:
        return {"score": None, "inliers": 0, "flipped": False, "verdict": "unavailable"}
    best["verdict"] = verdict(best["score"])
    return best


_cohort = _LRU(400)


def compare_with_cohort(path_a, path_b, cohort_paths, dpi_a=None, dpi_b=None, dpi_cohort=None) -> dict:
    """compare_backs, and when it says "match", the same back against up to COHORT_SIZE backs of
    other cards: the match stands only with a margin of SURF_COHORT_MARGIN over the best of them."""
    r = compare_backs(path_a, path_b, dpi_a, dpi_b)
    if r["verdict"] != "match":
        return r
    others = [x for x in cohort_paths if x and x not in (path_a, path_b)][:COHORT_SIZE]
    if len(others) < 2:
        r["cohort"] = None
        return r

    def best():
        vals = [compare_backs(path_a, o, dpi_a, dpi_cohort)["score"] for o in others]
        vals = [v for v in vals if v is not None]
        return max(vals) if vals else None
    mx = _cohort.get((str(path_a), tuple(others)), best)
    r["cohort_max"] = mx
    if mx is not None:
        r["cohort_margin"] = round(r["score"] - mx, 4)
        if r["cohort_margin"] < SURF_COHORT_MARGIN:
            r["verdict"] = "uncertain"
    return r


def verdict(score: Optional[float]) -> str:
    if score is None:
        return "unavailable"
    if score >= SURF_MATCH:
        return "match"
    if score <= SURF_DIFF:
        return "different"
    return "uncertain"


def clear_cache() -> None:
    with _lock:
        _prep.d.clear()
        _rot.d.clear()
        _cohort.d.clear()
