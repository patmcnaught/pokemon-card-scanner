"""
Centering measurement from the original 600 DPI scans: outer card edge and inner printed
border on each side, with an uncertainty, or an abstention. Never a grade.

Method (one side of one card):
  1. The condition view (an axis-aligned crop of the original pixels, card plus real scanner
     background; card_visual.customer_crop). No valid DPI or no visible background: abstain.
  2. Outer edge: the card silhouette (condition._card_mask) is sampled every ~0.5 mm along
     the middle of each edge (corners excluded), a line is fitted to each edge with outlier
     rejection, and the card's rotation is the mean edge angle. The view is rotated by that
     angle (bilinear) so every edge is axis aligned, then the edges are fitted again.
  3. Inner border: each edge is cut into STRIPS strips. In each strip the colour profile
     from the outer edge inward is averaged across the strip (this suppresses textured and
     glitter borders) and the first strong colour step between MIN_BORDER_MM and
     MAX_BORDER_MM is taken, refined to sub-pixel. The border width of the edge is the median
     of the strips that agree (within 3 robust sigma), and needs at least MIN_AGREE of them.
  4. Uncertainty: the spread of the agreeing strips (standard error) plus half a pixel for
     each of the two edges, propagated to the ratio and reported at about 95% (2 sigma).
  5. Abstentions (each with its reason): outline not reliable (dark border on the black
     background), too few strips agree (text, art or texture crossing the border), the
     strips spread more than MAX_SPREAD_MM (no single printed edge), border wider or narrower
     than a printed border, opposite borders of different colour (the two edges found
     different features), or a ratio uncertainty above MAX_UNCERTAINTY_PTS.

Layouts: "standard" pairs left with right and top with bottom. "ereader" pairs left with
bottom and top with right (Pokemon e-Reader cards print their frame offset towards one
corner around the dot code strip; this follows the common convention for measuring them).
The automatic measurement abstains on e-Reader cards only when the strips disagree, as on
any other card; a person can always measure with the guides (manual_measurement).
"""

from __future__ import annotations

import math
from typing import Optional

import cv2
import numpy as np

VERSION = "centering-v1"
STRIPS = 16
MIN_AGREE = 8                 # strips that must agree for an edge to count as measured
SPAN = (0.14, 0.86)           # part of each edge sampled (corners and their rounding excluded)
MIN_BORDER_MM, MAX_BORDER_MM = 0.6, 7.0
SKIP_MM = 0.30                # first part inside the outer edge (rounded rim, edge whitening)
STEP_MM = 0.20                # half width of the step detector
MIN_STEP = 14.0               # weakest colour step accepted as a printed edge in one strip (CIELAB units)
STRONG_STEP = 20.0            # steps at least this strong are never attributed to border texture
NOISE_FACTOR = 4.0            # a step on the median profile must exceed this many times its noise
MEDIAN_MIN_STEP = 10.0        # the same on the median profile of all strips (much less noise)
LINE_MM = 0.30                # a mark thinner than this that returns to the border colour is a rule line
CONSENSUS_MM = 0.5            # each strip looks for the edge within this of the shared edge
RETURN_MM = 1.5              # a thicker mark returning within this is text or a symbol inside the border
MAX_SPREAD_MM = 0.18          # robust spread of agreeing strips above this: no single edge
MAX_STEP_RATIO = 2.5          # opposite edges of one axis must have similar contrast
MAX_COLOR_MISMATCH = 22.0     # CIELAB distance between opposite border colours
MAX_UNCERTAINTY_PTS = 4.0     # ratio uncertainty (95%) above this: abstain on that axis
CARD_MM = (63.0, 88.0)
SIDES = ("left", "right", "top", "bottom")
PAIRS = {"standard": (("left", "right"), ("top", "bottom")),
         "ereader": (("left", "bottom"), ("top", "right"))}


def _abstain(why: str, **extra) -> dict:
    return {"version": VERSION, "status": "abstained", "why": why, **extra}


def _robust_line(t: np.ndarray, pos: np.ndarray) -> Optional[tuple[float, float, float]]:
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


def _edge_samples(mask: np.ndarray, ppm: float) -> dict:
    """Outer edge position (pixels) sampled along the middle of each edge of the silhouette."""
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
    out["left"] = (rows, first(m[rows, :]))
    out["right"] = (rows, mask.shape[1] - first(m[rows, ::-1]))
    out["top"] = (cols, first(m[:, cols].T))
    out["bottom"] = (cols, mask.shape[0] - first(m[::-1, cols].T))
    return out


def _fit_edges(mask: np.ndarray, ppm: float) -> Optional[dict]:
    fits = {}
    for side, (t, pos) in _edge_samples(mask, ppm).items():
        ok = ~np.isnan(pos)
        f = _robust_line(t[ok].astype(float), pos[ok])
        if f is None:
            return None
        fits[side] = f
    return fits


def _lab(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32) * np.array([100 / 255, 1, 1], np.float32)


def _strip_profiles(lab: np.ndarray, side: str, outer: dict, ppm: float) -> list[tuple[float, np.ndarray]]:
    """[(strip centre along the edge as a fraction, colour profile from the outer edge inward)]."""
    depth = int(round(MAX_BORDER_MM * ppm + 3 * STEP_MM * ppm))
    L, R, T, B = (int(round(outer[s])) for s in SIDES)
    out = []
    if side in ("left", "right"):
        a0, a1 = T + SPAN[0] * (B - T), T + SPAN[1] * (B - T)
    else:
        a0, a1 = L + SPAN[0] * (R - L), L + SPAN[1] * (R - L)
    edges = np.linspace(a0, a1, STRIPS + 1)
    for i in range(STRIPS):
        s0, s1 = int(edges[i]), int(edges[i + 1])
        if side == "left":
            reg = lab[s0:s1, L:L + depth]
            prof = reg.mean(axis=0)
        elif side == "right":
            reg = lab[s0:s1, max(0, R - depth):R][:, ::-1]
            prof = reg.mean(axis=0)
        elif side == "top":
            reg = lab[T:T + depth, s0:s1]
            prof = reg.mean(axis=1)
        else:
            reg = lab[max(0, B - depth):B, s0:s1][::-1]
            prof = reg.mean(axis=1)
        frac = ((s0 + s1) / 2 - (T if side in ("left", "right") else L)) / max(1, ((B - T) if side in ("left", "right") else (R - L)))
        out.append((float(frac), prof))
    return out


def _first_step(prof: np.ndarray, ppm: float, min_step: float = MIN_STEP,
                floor: Optional[np.ndarray] = None) -> Optional[tuple[float, float, np.ndarray, int]]:
    """(position in pixels from the outer edge, step strength, border colour, marks skipped
    before it) of the first strong colour step inside the search range, or None."""
    k = max(2, int(round(STEP_MM * ppm)))
    lo, hi = int(round(max(MIN_BORDER_MM, SKIP_MM + 2 * STEP_MM) * ppm)), int(round(MAX_BORDER_MM * ppm))
    if len(prof) < hi + k + 1:
        return None
    c = np.cumsum(np.vstack([np.zeros((1, prof.shape[1]), np.float32), prof]), axis=0)
    idx = np.arange(lo, hi)
    before = (c[idx] - c[idx - k]) / k
    after = (c[idx + k] - c[idx]) / k
    d = np.linalg.norm(after - before, axis=1)
    if d.max() < min_step:
        return None
    s0 = int(round(SKIP_MM * ppm))
    cand = np.where((d >= min_step) & (d >= np.roll(d, 1)) & (d >= np.roll(d, -1)))[0]
    line_px, ret_px = LINE_MM * ppm, RETURN_MM * ppm
    j = None
    skip_to = -1
    skipped = 0
    for c in cand:
        c = int(c)
        if c <= skip_to:
            continue
        p = lo + c
        if floor is not None and d[c] < STRONG_STEP and d[c] < floor[p]:
            continue            # a weak step that the texture of the border could produce
        border = np.median(prof[s0:max(s0 + 1, p - k)], axis=0)
        # a mark inside the border (text such as the copyright line, a symbol) returns to the
        # border colour a little further in; a thin printed rule line also returns, but within
        # LINE_MM, and it is the border's inner edge (silver-bordered cards)
        ahead = prof[p + k:min(len(prof), p + int(ret_px))]
        back = np.where(np.linalg.norm(ahead - border, axis=1) < max(10.0, 0.5 * float(d[c])))[0]
        if back.size and (back[0] + k) > line_px:
            skip_to = c + int(back[0]) + 2 * k
            skipped += 1
            continue
        j = c
        break
    if j is None:
        return (None, 0.0, None, skipped) if skipped else None
    off = 0.0
    if 0 < j < len(d) - 1:
        y0_, y1_, y2_ = d[j - 1], d[j], d[j + 1]
        den = y0_ - 2 * y1_ + y2_
        off = float(0.5 * (y0_ - y2_) / den) if abs(den) > 1e-6 else 0.0
        off = max(-0.5, min(0.5, off))
    border = np.median(prof[s0:max(s0 + 1, lo + j - k)], axis=0)
    return lo + j + off, float(d[j]), border, skipped


def _near_step(prof: np.ndarray, ppm: float, p0: float, border: np.ndarray) -> Optional[tuple[float, float, np.ndarray]]:
    """The strongest step within CONSENSUS_MM of p0 (the edge found on the median profile)."""
    k = max(2, int(round(STEP_MM * ppm)))
    w = int(round(CONSENSUS_MM * ppm))
    lo, hi = max(k, int(p0) - w), min(len(prof) - k - 1, int(p0) + w)
    if hi - lo < 3:
        return None
    c = np.cumsum(np.vstack([np.zeros((1, prof.shape[1]), np.float32), prof]), axis=0)
    idx = np.arange(lo, hi)
    d = np.linalg.norm((c[idx + k] - c[idx]) / k - (c[idx] - c[idx - k]) / k, axis=1)
    j = int(np.argmax(d))
    if d[j] < 0.5 * MIN_STEP or j in (0, len(d) - 1):
        return None
    den = d[j - 1] - 2 * d[j] + d[j + 1]
    off = max(-0.5, min(0.5, float(0.5 * (d[j - 1] - d[j + 1]) / den))) if abs(den) > 1e-6 else 0.0
    return lo + j + off, float(d[j]), border, 0


def _edge_width(profiles, ppm: float) -> dict:
    """Border width of one edge: the edge is first found on the median profile of all strips
    (the shared printed edge), then refined in each strip near that depth; a strip with no
    step there does not count."""
    found = []
    stack = np.stack([p for _, p in profiles])
    med_prof = np.median(stack, axis=0)
    # noise of the median profile at each depth: on a textured (glitter) border the strips
    # differ a lot, and the median of 16 of them can still show a step that is only noise
    # differences between strips after removing a straight-line trend along the edge: uneven
    # lighting changes smoothly along an edge and is not texture
    n = len(profiles)
    X = np.stack([np.ones(n), np.linspace(-1, 1, n)], axis=1)
    flat = stack.reshape(n, -1)
    beta, *_ = np.linalg.lstsq(X, flat, rcond=None)
    resid = (flat - X @ beta).reshape(stack.shape)
    spread = 1.4826 * np.median(np.linalg.norm(resid, axis=2), axis=0)
    noise = NOISE_FACTOR * 1.25 * spread / math.sqrt(len(profiles)) * math.sqrt(2)
    # judged on the border side of each candidate (the artwork behind a real edge varies a lot
    # between strips, which says nothing about the border)
    k = max(2, int(round(STEP_MM * ppm)))
    floor = np.array([float(noise[max(0, i - 2 * k):max(1, i - k + 1)].max()) for i in range(len(noise))])
    med = _first_step(med_prof, ppm, MEDIAN_MIN_STEP, floor)
    plain = _first_step(med_prof, ppm, MEDIAN_MIN_STEP)      # text detection ignores the noise floor
    if (med is not None and med[3]) or (plain is not None and plain[3]):
        # text or a symbol inside the border (the copyright line in the bottom border of most
        # modern fronts): whichever step follows it cannot be trusted as the border edge
        return {"measured": False, "why": "text or a symbol lies inside the border before its edge: "
                                          "place the guides by hand", "strips": len(profiles), "agree": 0,
                "text_in_border": True}
    if med is not None and plain is not None and abs(med[0] - plain[0]) > CONSENSUS_MM * ppm:
        # a weaker step comes first, and it is within what the border texture could produce:
        # either could be the printed edge
        return {"measured": False, "why": f"two candidate edges ({plain[0] / ppm:.2f} and {med[0] / ppm:.2f} mm in) "
                                          "on a textured border: place the guides by hand",
                "strips": len(profiles), "agree": 0}
    for frac, prof in profiles:
        r = _near_step(prof, ppm, med[0], med[2]) if med is not None else _first_step(prof, ppm)
        if r is not None and r[0] is not None:
            found.append((frac, *r[:3]))
    n = len(profiles)
    if len(found) < MIN_AGREE:
        return {"measured": False, "why": f"printed border edge found in {len(found)} of {n} strips",
                "strips": n, "agree": len(found)}
    w = np.array([f[1] for f in found])
    med = float(np.median(w))
    sig = 1.4826 * float(np.median(np.abs(w - med)))
    agree = np.abs(w - med) <= max(3 * sig, 0.06 * ppm)
    if agree.sum() < MIN_AGREE:
        return {"measured": False, "why": f"only {int(agree.sum())} of {n} strips agree on the border edge",
                "strips": n, "agree": int(agree.sum())}
    wa = w[agree]
    spread = 1.4826 * float(np.median(np.abs(wa - np.median(wa))))
    width = float(np.median(wa))
    se = max(spread / math.sqrt(len(wa)), 0.25)
    sigma = math.sqrt(se ** 2 + 0.5 ** 2 + 0.5 ** 2)          # strips, plus half a pixel per edge
    border = np.median(np.array([f[3] for f, a in zip(found, agree) if a]), axis=0)
    strength = float(np.median([f[2] for f, a in zip(found, agree) if a]))
    fr = np.array([f[0] for f in found])[agree]
    tilt = float(np.polyfit(fr, wa, 1)[0]) / ppm if len(wa) >= 3 else 0.0   # mm over the sampled span
    res = {"measured": True, "width_px": round(width, 2), "width_mm": round(width / ppm, 3),
           "sigma_mm": round(sigma / ppm, 4), "spread_mm": round(spread / ppm, 3), "strips": n,
           "agree": int(agree.sum()), "step": round(strength, 1), "tilt_mm": round(tilt, 3),
           "border_lab": [round(float(v), 1) for v in border]}
    if spread / ppm > MAX_SPREAD_MM:
        res.update(measured=False, why=f"border edge varies by {spread / ppm:.2f} mm along the edge "
                                       "(text, art or texture crosses it)")
    elif not (MIN_BORDER_MM <= width / ppm <= MAX_BORDER_MM):
        res.update(measured=False, why=f"border width {width / ppm:.2f} mm is outside a printed border")
    return res


def ratio(a: float, b: float, sa: float, sb: float) -> dict:
    """Centering of two opposite borders a, b (any unit) with standard deviations sa, sb."""
    tot = a + b
    pa = 100 * a / tot
    sp = 100 * math.sqrt((b * sa) ** 2 + (a * sb) ** 2) / tot ** 2
    worst = max(pa, 100 - pa)
    return {"ratio": f"{round(pa)}/{100 - round(pa)}", "first_pct": round(pa, 2), "worst_pct": round(worst, 2),
            "uncertainty_pts": round(2 * sp, 2)}


def axes(widths: dict, layout: str = "standard", max_unc: float = MAX_UNCERTAINTY_PTS) -> dict:
    """Ratios for the layout's two pairs. widths: side -> {measured, width_mm, sigma_mm, ...}."""
    out = {}
    for a, b in PAIRS.get(layout, PAIRS["standard"]):
        key = f"{a}_{b}"
        wa, wb = widths.get(a) or {}, widths.get(b) or {}
        if not (wa.get("measured") and wb.get("measured")):
            miss = [s for s, w in ((a, wa), (b, wb)) if not w.get("measured")]
            out[key] = {"status": "abstained", "why": "; ".join(f"{s}: {(widths.get(s) or {}).get('why', 'not measured')}" for s in miss)}
            continue
        ca, cb = wa.get("border_lab"), wb.get("border_lab")
        if ca and cb and float(np.linalg.norm(np.array(ca) - np.array(cb))) > MAX_COLOR_MISMATCH:
            out[key] = {"status": "abstained", "why": f"{a} and {b} borders differ in colour: the two edges are "
                                                      "probably different printed features"}
            continue
        sa_, sb_ = wa.get("step"), wb.get("step")
        if sa_ and sb_ and max(sa_, sb_) > MAX_STEP_RATIO * min(sa_, sb_):
            out[key] = {"status": "abstained", "why": f"the {a} and {b} edges differ in contrast ({sa_:.0f} vs {sb_:.0f}): "
                                                      "one of them is probably not the printed border edge"}
            continue
        r = ratio(wa["width_mm"], wb["width_mm"], wa["sigma_mm"], wb["sigma_mm"])
        if r["uncertainty_pts"] > max_unc:
            out[key] = {"status": "abstained", "why": f"uncertainty ±{r['uncertainty_pts']:.1f} points is too large", **r}
            continue
        out[key] = {"status": "measured", **r}
    return out


def _confidence(ax: dict, widths: dict) -> str:
    meas = [v for v in ax.values() if v.get("status") == "measured"]
    if not meas:
        return "none"
    worst_unc = max(v["uncertainty_pts"] for v in meas)
    if len(meas) == 2 and worst_unc <= 1.5 and all((w.get("agree") or 0) >= 0.8 * STRIPS for w in widths.values() if w.get("measured")):
        return "high"
    return "medium" if worst_unc <= 3.0 else "low"


def measure(img: np.ndarray, dpi, side: str = "front", layout: str = "standard") -> dict:
    """Centering of one side from an original scan. Returns status "measured" (with per-axis
    status, as one axis can abstain while the other is measured) or "abstained" with why."""
    from app.services.card_visual import customer_crop, valid_dpi
    from app.services.condition import _card_mask
    d, why = valid_dpi(dpi, img.shape)
    if not d:
        return _abstain(f"no usable scan DPI ({why})")
    ppm = d / 25.4
    view, info = customer_crop(img, d)
    if info.get("cropped"):
        crop = _view_box(img, view, info)
    else:
        # the shared card detector rejects some dark backs on the black background; the whole
        # scan is used instead when the silhouette has background on every side (the size, fill
        # and straightness checks below still apply)
        full = _card_mask(img)
        ys, xs = np.where(full > 0)
        if len(xs) < 1000 or min(xs.min(), ys.min(), img.shape[1] - xs.max(), img.shape[0] - ys.max()) < ppm:
            return _abstain(f"card edge not visible with background around it ({info.get('how')})")
        view, crop = img, [0, 0, img.shape[1], img.shape[0]]
    mask = _card_mask(view)
    if mask.sum() < 1000:
        return _abstain("card outline not found")
    fits = _fit_edges(mask, ppm)
    if fits is None:
        return _abstain("card edges could not be sampled")
    angles = [math.degrees(math.atan(fits["left"][0])), math.degrees(math.atan(fits["right"][0])),
              -math.degrees(math.atan(fits["top"][0])), -math.degrees(math.atan(fits["bottom"][0]))]
    angle = float(np.median(angles))
    if abs(angle) > 5:
        return _abstain(f"card rotated {angle:.1f} degrees (more than 5)")
    Hv, Wv = view.shape[:2]
    # rotate so the card edges are axis aligned (positive angle: card turned clockwise in the image)
    M = cv2.getRotationMatrix2D((Wv / 2, Hv / 2), -angle, 1.0)
    bg = tuple(int(v) for v in np.median(np.concatenate([view[:4].reshape(-1, 3), view[-4:].reshape(-1, 3)]), axis=0))
    rot = cv2.warpAffine(view, M, (Wv, Hv), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=bg)
    rmask = _card_mask(rot)
    fits2 = _fit_edges(rmask, ppm)
    if fits2 is None:
        return _abstain("card edges could not be sampled after rotation")
    # edge positions at the middle of each edge
    ys, xs = np.where(rmask > 0)
    cy, cx = (ys.min() + ys.max()) / 2, (xs.min() + xs.max()) / 2
    outer = {"left": fits2["left"][0] * cy + fits2["left"][1], "right": fits2["right"][0] * cy + fits2["right"][1],
             "top": fits2["top"][0] * cx + fits2["top"][1], "bottom": fits2["bottom"][0] * cx + fits2["bottom"][1]}
    wmm, hmm = (outer["right"] - outer["left"]) / ppm, (outer["bottom"] - outer["top"]) / ppm
    fill = float(rmask[int(outer["top"]):int(outer["bottom"]), int(outer["left"]):int(outer["right"])].mean())
    edge_noise = max(f[2] for f in fits2.values()) / ppm
    base = {"version": VERSION, "side": side, "layout": layout, "dpi": d, "angle_deg": round(angle, 3),
            "crop": crop, "view_px": [Wv, Hv], "card_mm": [round(wmm, 2), round(hmm, 2)]}
    if abs(wmm - CARD_MM[0]) > 2.5 or abs(hmm - CARD_MM[1]) > 2.5 or fill < 0.97:
        return {**base, **_abstain(f"card outline unreliable ({wmm:.1f} x {hmm:.1f} mm, {fill:.1%} filled): "
                                   "border colour too close to the scanner background")}
    if edge_noise > 0.25:
        return {**base, **_abstain(f"card edge is not straight (deviation {edge_noise:.2f} mm): cut, damage or background")}
    lab = _lab(cv2.GaussianBlur(rot, (3, 3), 0))
    widths, inner = {}, {}
    for s in SIDES:
        widths[s] = _edge_width(_strip_profiles(lab, s, outer, ppm), ppm)
        if widths[s].get("width_px") is not None:
            sign = 1 if s in ("left", "top") else -1
            inner[s] = outer[s] + sign * widths[s]["width_px"]
    ax = axes(widths, layout)
    res = {**base, "status": "measured" if any(v["status"] == "measured" for v in ax.values()) else "abstained",
           "outer": {s: round(outer[s] / (Wv if s in ("left", "right") else Hv), 5) for s in SIDES},
           "inner": {s: round(inner[s] / (Wv if s in ("left", "right") else Hv), 5) for s in inner},
           "borders": widths, "axes": ax, "confidence": _confidence(ax, widths),
           "edge_noise_mm": round(edge_noise, 3)}
    if res["status"] == "abstained":
        res["why"] = "; ".join(f"{k}: {v['why']}" for k, v in ax.items())
    return res


def _view_box(img, view, info) -> list[int]:
    """[x0, y0, x1, y1] of the view inside the original image (customer_crop is a plain crop)."""
    H, W = img.shape[:2]
    bx = info["card_box_in_original"]          # card box in original (fractions)
    cb = info["card_box"]                      # card box in view (fractions)
    vh, vw = view.shape[:2]
    x0 = int(round(bx[0] * W - cb[0] * vw))
    y0 = int(round(bx[1] * H - cb[1] * vh))
    x0, y0 = max(0, min(W - vw, x0)), max(0, min(H - vh, y0))
    return [x0, y0, x0 + vw, y0 + vh]


def deskewed_view(img: np.ndarray, m: dict) -> np.ndarray:
    """The exact image a measurement's guide coordinates refer to (crop, then rotation)."""
    x0, y0, x1, y1 = m["crop"]
    view = img[y0:y1, x0:x1]
    Hv, Wv = view.shape[:2]
    M = cv2.getRotationMatrix2D((Wv / 2, Hv / 2), -float(m.get("angle_deg") or 0), 1.0)
    bg = tuple(int(v) for v in np.median(np.concatenate([view[:4].reshape(-1, 3), view[-4:].reshape(-1, 3)]), axis=0))
    return cv2.warpAffine(view, M, (Wv, Hv), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=bg)


def manual_measurement(auto: dict, guides: dict, layout: str = "standard") -> dict:
    """Centering from guides a person placed. guides: {"outer": {side: frac}, "inner": {side:
    frac}} in the deskewed view's coordinates (fractions of its width or height). The
    uncertainty is one source pixel per guide (a person can place a guide to about a pixel at
    the inspector's zoom)."""
    Wv, Hv = auto["view_px"]
    ppm = float(auto["dpi"]) / 25.4
    widths = {}
    for s in SIDES:
        o, i = (guides.get("outer") or {}).get(s), (guides.get("inner") or {}).get(s)
        if o is None or i is None:
            widths[s] = {"measured": False, "why": "guide not placed"}
            continue
        size = Wv if s in ("left", "right") else Hv
        w = (i - o) * size if s in ("left", "top") else (o - i) * size
        if w <= 0:
            widths[s] = {"measured": False, "why": "inner guide is outside the outer guide"}
            continue
        widths[s] = {"measured": True, "width_px": round(w, 2), "width_mm": round(w / ppm, 3),
                     "sigma_mm": round(math.sqrt(2) / ppm, 4), "manual": True}
    ax = axes(widths, layout, max_unc=100.0)
    return {**{k: auto[k] for k in ("version", "side", "dpi", "angle_deg", "crop", "view_px") if k in auto},
            "layout": layout, "status": "measured" if any(v["status"] == "measured" for v in ax.values()) else "abstained",
            "source": "manual", "outer": guides.get("outer") or {}, "inner": guides.get("inner") or {},
            "borders": widths, "axes": ax, "confidence": "manual"}


def measure_card(front_path: Optional[str], back_path: Optional[str], dpi, layout: str = "standard") -> dict:
    out = {"version": VERSION}
    for side, p in (("front", front_path), ("back", back_path)):
        if not p:
            out[side] = _abstain("no image")
            continue
        img = cv2.imread(str(p))
        out[side] = _abstain("image could not be read") if img is None else measure(img, dpi, side, layout)
    return out
