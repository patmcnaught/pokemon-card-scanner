"""
Shared outer card geometry from an original 600 DPI scan (extracted from centering-v2 in
milestone 12, CARDEDGE_DESIGN.md section 6). Used by centering-v2 and by CardEdge strip
extraction; CardCondition will use it later.

Method (unchanged from centering-v2; centering.py's docstring has the full account):
  1. The condition view (card_visual.customer_crop), or the whole scan when that detector rejects
     a dark card and the silhouette has background on every side.
  2. A silhouette whose background threshold adapts to the scanner background's own noise,
     sampled every ~0.5 mm along the middle of each edge, robust line fits, the rotation as the
     median edge angle.
  3. The view rotated so the edges are axis aligned; the edges sampled again with sub-pixel
     refinement on the colour difference from the background, robust line fits.
  4. Sanity checks: size within 2.5 mm of 63 x 88 mm, silhouette fill, edge straightness.

card_geometry() returns every intermediate centering-v2 needs (so its results stay bit-identical)
plus the rotation matrix between the view and the rotated view, for callers that map the fitted
lines back into the original scan (CardEdge extracts its strips from the original pixels, with
one interpolation only).
"""

from __future__ import annotations

import math
from typing import Optional

import cv2
import numpy as np

SPAN = (0.14, 0.86)           # part of each edge sampled (corners and their rounding excluded)
CARD_MM = (63.0, 88.0)
BG_MIN_THR = 12.0             # silhouette threshold floor over the scanner background
MIN_EDGE_CONTRAST = 15.0      # card level above the background needed to place the outer edge on a line
MAX_ANGLE_DEG = 5.0
MAX_SIZE_DEV_MM = 2.5
MIN_FILL = 0.97
MAX_EDGE_NOISE_MM = 0.25
SIDES = ("left", "right", "top", "bottom")


def robust_line(t: np.ndarray, pos: np.ndarray) -> Optional[tuple[float, float, float]]:
    """(slope, intercept, robust sigma) of pos over t, after rejecting outliers."""
    if len(t) < 8:
        return None
    keep = np.ones(len(t), bool)
    for _ in range(3):
        a, b = np.polyfit(t[keep], pos[keep], 1)
        res = pos - (a * t + b)
        s = 1.4826 * np.median(np.abs(res[keep] - np.median(res[keep]))) + 1e-6
        new = np.abs(res) <= max(3 * s, 1.5)
        if new.sum() < 0.6 * len(t) or (new == keep).all():
            keep = new if new.sum() >= 0.6 * len(t) else keep
            break
        keep = new
    a, b = np.polyfit(t[keep], pos[keep], 1)
    return float(a), float(b), float(1.4826 * np.median(np.abs(pos[keep] - (a * t[keep] + b))))


def silhouette(view: np.ndarray) -> np.ndarray:
    """Card silhouette for the outer edge. Like condition._card_mask, but the background
    threshold adapts to the scanner background's own noise: the fi-7160 background is clipped
    to pure black, and a fixed threshold of 40 cut into dark blue backs (46 to 57 against the
    background, lower where the scanner exposed them darker) and dark full-art borders, which
    made their outline ragged or lost half the card."""
    from app.services.card_visual import _ring
    ring = _ring(view).astype(np.int32)
    bg = np.median(ring, axis=0)
    rd = np.abs(ring - bg).max(axis=1)
    thr = float(min(40.0, max(BG_MIN_THR, np.percentile(rd, 99.5) + 6)))
    d = np.abs(view.astype(np.int32) - bg.astype(np.int32)).max(axis=2)
    bglike = (d <= thr).astype(np.uint8)
    n, lab = cv2.connectedComponents(bglike, connectivity=4)
    border_labels = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    background = np.isin(lab, list(border_labels)) & (bglike == 1)
    m = (~background).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    out = np.zeros_like(m)
    if cs:
        cv2.drawContours(out, [max(cs, key=cv2.contourArea)], -1, 1, -1)
    return out


def bg_dist(view: np.ndarray) -> np.ndarray:
    from app.services.card_visual import _ring
    bg = np.median(_ring(view), axis=0).astype(np.float32)
    return np.abs(view.astype(np.float32) - bg).max(axis=2)


def refine(prof: np.ndarray, i0: float, ppm: float) -> float:
    """Sub-pixel outer edge on one line: where the difference from the background first
    reaches half the card's own level just inside the edge (unbiased for dark and bright
    borders alike; the silhouette's threshold crossing is biased inward on dark borders).
    NaN when the card side is too close to the background to tell."""
    if np.isnan(i0):
        return np.nan
    i0 = int(i0)
    a, b = int(0.3 * ppm), int(0.8 * ppm)
    lo, hi = max(0, i0 - int(0.4 * ppm)), min(len(prof), i0 + b)
    if i0 + b > len(prof) or hi - lo < 4:
        return np.nan
    level = float(np.median(prof[i0 + a:i0 + b]))
    base = float(np.median(prof[max(0, lo - 4):lo + 1]))
    if level - base < MIN_EDGE_CONTRAST:
        return np.nan
    half = base + 0.5 * (level - base)
    seg = prof[lo:hi]
    idx = np.where(seg >= half)[0]
    if not idx.size or idx[0] == 0:
        return np.nan
    j = int(idx[0])
    y0, y1 = float(seg[j - 1]), float(seg[j])
    return lo + j - 1 + (half - y0) / max(1e-6, y1 - y0) + 0.5


def edge_samples(mask: np.ndarray, ppm: float, dist: Optional[np.ndarray] = None) -> dict:
    """Outer edge position (pixels, from the image's left or top edge, pixel edges at integer
    positions) sampled every ~0.5 mm along the middle of each edge of the silhouette, refined
    to sub-pixel on the colour difference from the background when dist is given."""
    ys, xs = np.where(mask > 0)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    step = max(1, int(round(0.5 * ppm)))
    out = {}
    rows = np.arange(int(y0 + SPAN[0] * (y1 - y0)), int(y0 + SPAN[1] * (y1 - y0)), step)
    cols = np.arange(int(x0 + SPAN[0] * (x1 - x0)), int(x0 + SPAN[1] * (x1 - x0)), step)
    m = mask > 0
    def first(a):           # index of the first card pixel along each line, NaN if none
        has = a.any(axis=1)
        idx = np.argmax(a, axis=1).astype(float)
        idx[~has] = np.nan
        return idx
    W, H = mask.shape[1], mask.shape[0]
    fl, fr = first(m[rows, :]), first(m[rows, ::-1])
    ft, fb = first(m[:, cols].T), first(m[::-1, cols].T)
    if dist is None:
        out["left"], out["right"] = (rows, fl), (rows, W - fr)
        out["top"], out["bottom"] = (cols, ft), (cols, H - fb)
        return out
    def ref(lines, firsts):
        return np.array([refine(l, f, ppm) for l, f in zip(lines, firsts)])
    out["left"] = (rows, ref(dist[rows, :], fl))
    out["right"] = (rows, W - ref(dist[rows, ::-1], fr))
    out["top"] = (cols, ref(dist[:, cols].T, ft))
    out["bottom"] = (cols, H - ref(dist[::-1, cols].T, fb))
    return out


def fit_edges(mask: np.ndarray, ppm: float, dist: Optional[np.ndarray] = None) -> Optional[dict]:
    fits = {}
    for side, (t, pos) in edge_samples(mask, ppm, dist).items():
        ok = ~np.isnan(pos)
        if ok.sum() < 0.5 * len(pos):
            return None
        f = robust_line(t[ok].astype(float), pos[ok])
        if f is None:
            return None
        fits[side] = f
    return fits


def view_box(img, view, info) -> list[int]:
    """[x0, y0, x1, y1] of the view inside the original image (customer_crop is a plain crop)."""
    H, W = img.shape[:2]
    bx = info["card_box_in_original"]          # card box in original (fractions)
    cb = info["card_box"]                      # card box in view (fractions)
    vh, vw = view.shape[:2]
    x0 = int(round(bx[0] * W - cb[0] * vw))
    y0 = int(round(bx[1] * H - cb[1] * vh))
    x0, y0 = max(0, min(W - vw, x0)), max(0, min(H - vh, y0))
    return [x0, y0, x0 + vw, y0 + vh]


def card_geometry(img: np.ndarray, dpi) -> dict:
    """Outer card geometry of one scan side. Always returns a dict with "status" ("ok" or
    "abstained") and, when abstained, "why" and "stage". When the card was located, it also has
    dpi, ppm, crop ([x0, y0, x1, y1] of the view in the original), angle_deg, view_px, and
    after the rotation: rot (rotated view, BGR), rmask, fits ({side: (slope, intercept, robust
    sigma)} in the rotated view, left/right as x over y, top/bottom as y over x), outer ({side:
    edge position at the middle of the card, rotated-view pixels}), card_mm, fill, edge_noise_mm,
    and M (2x3 affine from view pixels to rotated-view pixels)."""
    from app.services.card_visual import customer_crop, valid_dpi
    d, why = valid_dpi(dpi, img.shape)
    if not d:
        return {"status": "abstained", "stage": "dpi", "why": f"no usable scan DPI ({why})"}
    ppm = d / 25.4
    view, info = customer_crop(img, d)
    if info.get("cropped"):
        crop = view_box(img, view, info)
    else:
        # the shared card detector rejects some dark backs on the black background; the whole
        # scan is used instead when the silhouette has background on every side (the size, fill
        # and straightness checks below still apply)
        full = silhouette(img)
        ys, xs = np.where(full > 0)
        if len(xs) < 1000 or min(xs.min(), ys.min(), img.shape[1] - xs.max(), img.shape[0] - ys.max()) < ppm:
            return {"status": "abstained", "stage": "locate",
                    "why": f"card edge not visible with background around it ({info.get('how')})"}
        view, crop = img, [0, 0, img.shape[1], img.shape[0]]
    mask = silhouette(view)
    if mask.sum() < 1000:
        return {"status": "abstained", "stage": "outline", "why": "card outline not found"}
    fits = fit_edges(mask, ppm)
    if fits is None:
        return {"status": "abstained", "stage": "sample", "why": "card edges could not be sampled"}
    angles = [math.degrees(math.atan(fits["left"][0])), math.degrees(math.atan(fits["right"][0])),
              -math.degrees(math.atan(fits["top"][0])), -math.degrees(math.atan(fits["bottom"][0]))]
    angle = float(np.median(angles))
    if abs(angle) > MAX_ANGLE_DEG:
        return {"status": "abstained", "stage": "rotation", "why": f"card rotated {angle:.1f} degrees (more than 5)"}
    Hv, Wv = view.shape[:2]
    # rotate so the card edges are axis aligned (positive angle: card turned clockwise in the image)
    M = cv2.getRotationMatrix2D((Wv / 2, Hv / 2), -angle, 1.0)
    bg = tuple(int(v) for v in np.median(np.concatenate([view[:4].reshape(-1, 3), view[-4:].reshape(-1, 3)]), axis=0))
    rot = cv2.warpAffine(view, M, (Wv, Hv), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=bg)
    rmask = silhouette(rot)
    fits2 = fit_edges(rmask, ppm, bg_dist(rot))
    if fits2 is None:
        return {"status": "abstained", "stage": "sample_rotated", "why": "card edges could not be sampled after rotation"}
    # edge positions at the middle of each edge
    ys, xs = np.where(rmask > 0)
    cy, cx = (ys.min() + ys.max()) / 2, (xs.min() + xs.max()) / 2
    outer = {"left": fits2["left"][0] * cy + fits2["left"][1], "right": fits2["right"][0] * cy + fits2["right"][1],
             "top": fits2["top"][0] * cx + fits2["top"][1], "bottom": fits2["bottom"][0] * cx + fits2["bottom"][1]}
    wmm, hmm = (outer["right"] - outer["left"]) / ppm, (outer["bottom"] - outer["top"]) / ppm
    fill = float(rmask[int(outer["top"]):int(outer["bottom"]), int(outer["left"]):int(outer["right"])].mean())
    edge_noise = max(f[2] for f in fits2.values()) / ppm
    g = {"status": "ok", "dpi": d, "ppm": ppm, "crop": crop, "angle_deg": angle, "view_px": [Wv, Hv],
         "card_mm": [wmm, hmm], "fill": fill, "edge_noise_mm": edge_noise, "rot": rot, "rmask": rmask,
         "fits": fits2, "outer": outer, "M": M}
    if abs(wmm - CARD_MM[0]) > MAX_SIZE_DEV_MM or abs(hmm - CARD_MM[1]) > MAX_SIZE_DEV_MM or fill < MIN_FILL:
        g.update(status="abstained", stage="size",
                 why=f"card outline unreliable ({wmm:.1f} x {hmm:.1f} mm, {fill:.1%} filled): "
                     "border colour too close to the scanner background")
    elif edge_noise > MAX_EDGE_NOISE_MM:
        g.update(status="abstained", stage="straightness",
                 why=f"card edge is not straight (deviation {edge_noise:.2f} mm): cut, damage or background")
    return g


def lines_in_original(g: dict) -> dict:
    """The four fitted outer lines in the original scan's pixel coordinates (pixel edges at
    integer positions, the convention of edge_samples), each as (point, unit direction) with the
    direction pointing down (left/right edges) or right (top/bottom edges). The rotated view
    came from the crop by the affine M; its inverse maps back exactly (no resampling)."""
    Mi = cv2.invertAffineTransform(g["M"])
    x0, y0 = g["crop"][0], g["crop"][1]
    out = {}
    for s, (a, b, _) in g["fits"].items():
        # two points on the fitted line in rotated-view pixel-edge coordinates
        if s in ("left", "right"):
            p = [(a * y + b, y) for y in (0.0, 1000.0)]
        else:
            p = [(x, a * x + b) for x in (0.0, 1000.0)]
        # pixel-edge coordinates -> pixel-centre coordinates (cv2's affine acts on pixel centres
        # at integer positions), through the inverse rotation, and back
        q = [Mi @ np.array([px - 0.5, py - 0.5, 1.0]) + 0.5 for px, py in p]
        q = [np.array([u[0] + x0, u[1] + y0]) for u in q]
        d = q[1] - q[0]
        d = d / np.linalg.norm(d)
        out[s] = (q[0], d)
    return out
