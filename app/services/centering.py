"""
Centering measurement from the original 600 DPI scans: outer card edge and inner printed
border on each side, with an uncertainty, or an abstention. Never a grade.

Method, centering-v2 (one side of one card; CENTERING_CALIBRATION.md has the full account):
  1. The condition view (an axis-aligned crop of the original pixels, card plus real scanner
     background; card_visual.customer_crop), or the whole scan when that detector rejects a dark
     card. No valid DPI or no visible background: abstain.
  2. Outer edge: a silhouette whose background threshold adapts to the scanner background's own
     noise (the fi-7160 background is clipped to black, and a fixed threshold cut into dark blue
     backs and dark full-art frames), sampled every ~0.5 mm along the middle of each edge and
     refined to sub-pixel on each line (where the difference from the background reaches half
     the card's level just inside), then robust line fits. The rotation is the median edge
     angle; the view is rotated so the edges are axis aligned and the edges are fitted again.
  3. Inner border, per edge, in STRIPS strips over SPAN_INNER of the edge: each strip's colour
     profile (averaged across the strip) is screened for text first. A mark that returns to the
     border colour and stays there is text or a symbol; that strip is set aside (the copyright
     line in the middle of modern bottom borders leaves the strips at both ends usable). The
     edge is found on the median profile of the clean strips (texture noise floor from a running
     median of neighbouring strips, so smooth foil sheen does not count as texture; two-candidate
     check), refined in each clean strip at the half-departure from the border colour (the step
     centre, or the outer side of a thin rule line), and accepted when enough strips agree,
     most clean strips agree and both halves of the edge contribute. The width is a trimmed
     mean of the agreeing strips.
  4. Second method: the pixel colour gradient of the used strips projected along the edge (a
     Hough search for lines parallel to the deskewed edge). The two methods must agree within
     METHOD_AGREE_MM or 2.5 sigma, else the edge abstains with both values reported.
  5. Uncertainty (about 95%, 2 sigma on the ratio): standard error of the strips, half a pixel
     per edge, and how well the edge is defined (range of the middle 60% of strips, which does
     not shrink with more strips: the blue back's swirl outline makes its inner edge ambiguous
     by about 0.13 mm).
  6. Abstentions (each with its reason): outline not reliable, too few clean or agreeing strips,
     strips spread more than MAX_SPREAD_MM, a border width outside a printed border, opposite
     borders of different colour or contrast, the methods disagreeing, a full-art front (from the
     catalog layout, print_layout.py, which never supplies a width), or a ratio uncertainty above
     MAX_UNCERTAINTY_PTS. Missing borders are never filled in from symmetry.

Layouts: "standard" pairs left with right and top with bottom. "ereader" pairs left with
bottom and top with right (Pokemon e-Reader cards print their frame offset towards one
corner around the dot code strip; this follows the common convention for measuring them).
A person can always measure with the guides (manual_measurement); saved guides follow a
re-measurement into its new image geometry (carry_manual).
"""

from __future__ import annotations

import math
from typing import Optional

import cv2
import numpy as np

VERSION = "centering-v2"
STRIPS = 24
MIN_AGREE = 8                 # strips that must agree for an edge to count as measured
MIN_AGREE_FRACTION = 0.6      # ... and at least this share of the strips without text
MIN_PER_HALF = 3              # ... with at least this many in each half of the edge
SPAN_INNER = (0.10, 0.90)     # part of each edge sampled for the printed border
SPAN = (0.14, 0.86)           # part of each edge sampled (corners and their rounding excluded)
MIN_BORDER_MM, MAX_BORDER_MM = 0.6, 7.0
SKIP_MM = 0.30                # first part inside the outer edge (rounded rim, edge whitening)
STEP_MM = 0.20                # half width of the step detector
MIN_STEP = 14.0               # weakest colour step accepted as a printed edge in one strip (CIELAB units)
STRONG_STEP = 20.0            # steps at least this strong are never attributed to border texture
NOISE_FACTOR = 4.0            # a step on the median profile must exceed this many times its noise
MEDIAN_MIN_STEP = 10.0        # the same on the median profile of all strips (much less noise)
LINE_MM = 0.30                # a mark thinner than this that returns to the border colour is a rule line
LINE_PEAK_FACTOR = 2.0        # line support: the edge's line must be this many times the median gradient of the searched band
LINE_PEAK_SHARE = 0.30        # ... or at least this share of the strongest line in the whole band
METHOD_AGREE_MM = 0.10        # the two detection methods must agree within this (or 2.5 sigma)
AGREE_MM = 0.25              # strips within this of the median edge agree (or 3 robust sigma)
CONSENSUS_MM = 0.5            # each strip looks for the edge within this of the shared edge
RETURN_RUN_MM = 0.25          # ... and stays at the border colour for at least this
RETURN_MM = 1.5              # a thicker mark returning within this is text or a symbol inside the border
MAX_SPREAD_MM = 0.18          # robust spread of agreeing strips above this: no single edge
MAX_STEP_RATIO = 2.5          # opposite edges of one axis must have similar contrast
MAX_COLOR_MISMATCH = 22.0     # CIELAB distance between opposite border colours
MAX_UNCERTAINTY_PTS = 4.0     # ratio uncertainty (95%) above this: abstain on that axis
CARD_MM = (63.0, 88.0)
BG_MIN_THR = 12.0             # silhouette threshold floor over the scanner background
MIN_EDGE_CONTRAST = 15.0      # card level above the background needed to place the outer edge on a line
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


def _silhouette(view: np.ndarray) -> np.ndarray:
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


def _bg_dist(view: np.ndarray) -> np.ndarray:
    from app.services.card_visual import _ring
    bg = np.median(_ring(view), axis=0).astype(np.float32)
    return np.abs(view.astype(np.float32) - bg).max(axis=2)


def _refine(prof: np.ndarray, i0: float, ppm: float) -> float:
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


def _edge_samples(mask: np.ndarray, ppm: float, dist: Optional[np.ndarray] = None) -> dict:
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
        return np.array([_refine(l, f, ppm) for l, f in zip(lines, firsts)])
    out["left"] = (rows, ref(dist[rows, :], fl))
    out["right"] = (rows, W - ref(dist[rows, ::-1], fr))
    out["top"] = (cols, ref(dist[:, cols].T, ft))
    out["bottom"] = (cols, H - ref(dist[::-1, cols].T, fb))
    return out


def _fit_edges(mask: np.ndarray, ppm: float, dist: Optional[np.ndarray] = None) -> Optional[dict]:
    fits = {}
    for side, (t, pos) in _edge_samples(mask, ppm, dist).items():
        ok = ~np.isnan(pos)
        if ok.sum() < 0.5 * len(pos):
            return None
        f = _robust_line(t[ok].astype(float), pos[ok])
        if f is None:
            return None
        fits[side] = f
    return fits


def _lab(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32) * np.array([100 / 255, 1, 1], np.float32)


def _strip_profiles(lab: np.ndarray, side: str, outer: dict, ppm: float) -> tuple[list[tuple[float, np.ndarray]], float]:
    """([(strip centre along the edge as a fraction, colour profile from the outer edge
    inward)], offset): a step found at index p of a profile lies p + offset pixels inside the
    exact (sub-pixel) outer edge."""
    depth = int(round(MAX_BORDER_MM * ppm + 3 * STEP_MM * ppm))
    L, R, T, B = (int(round(outer[s])) for s in SIDES)
    off = {"left": L - outer["left"], "top": T - outer["top"],
           "right": outer["right"] - R, "bottom": outer["bottom"] - B}[side]
    out = []
    if side in ("left", "right"):
        a0, a1 = T + SPAN_INNER[0] * (B - T), T + SPAN_INNER[1] * (B - T)
    else:
        a0, a1 = L + SPAN_INNER[0] * (R - L), L + SPAN_INNER[1] * (R - L)
    edges = np.linspace(a0, a1, STRIPS + 1)
    for i in range(STRIPS):
        s0, s1 = int(edges[i]), int(edges[i + 1])
        if side == "left":
            prof = lab[s0:s1, L:L + depth].mean(axis=0)
        elif side == "right":
            prof = lab[s0:s1, max(0, R - depth):R][:, ::-1].mean(axis=0)
        elif side == "top":
            prof = lab[T:T + depth, s0:s1].mean(axis=1)
        else:
            prof = lab[max(0, B - depth):B, s0:s1][::-1].mean(axis=1)
        frac = ((s0 + s1) / 2 - (T if side in ("left", "right") else L)) / max(1, ((B - T) if side in ("left", "right") else (R - L)))
        out.append((float(frac), prof))
    return out, float(off)


def _runs(flags: np.ndarray, n: int) -> np.ndarray:
    """Start indexes of runs of at least n consecutive True values."""
    if len(flags) < n:
        return np.array([], int)
    c = np.convolve(flags.astype(int), np.ones(n, int), mode="valid")
    return np.where(c == n)[0]


def _half_cross(prof: np.ndarray, p: float, k: int, border: np.ndarray) -> float:
    """Sub-pixel edge near p: where the colour first gets half way from the border colour to
    the largest departure within one step width (pixel edges at integer positions). For a
    blurred step this is the step's centre; for a thin printed rule line it is the line's
    outer side, where the border ends (a step detector has a plateau across a line)."""
    i0, i1 = max(1, int(p) - k), min(len(prof) - 1, int(p) + k + 1)
    dist = np.linalg.norm(prof[i0 - 1:i1] - border, axis=1)
    peak = float(dist[1:].max())
    if peak <= 0:
        return float(p)
    idx = np.where(dist[1:] >= 0.5 * peak)[0]
    j = int(idx[0]) + 1                      # index into dist; dist[j - 1] below half
    a, b = float(dist[j - 1]), float(dist[j])
    frac = (0.5 * peak - a) / max(1e-6, b - a) if b > a else 0.0
    return i0 - 1 + j - 0.5 + min(1.0, max(0.0, frac))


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
    run = max(2, int(round(RETURN_RUN_MM * ppm)))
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
        # "returns" means the border colour comes back and stays for RETURN_RUN_MM: an inner
        # region that only passes near the border colour on its way (a grey shade in the art
        # behind a silver border) is not a return
        seg = prof[s0:max(s0 + 2, p - k)]
        bn = float(np.median(np.linalg.norm(seg - border, axis=1))) * 1.4826
        tol = min(max(8.0, 3.0 * bn), max(10.0, 0.5 * float(d[c])))
        ahead = prof[p + k:min(len(prof), p + int(ret_px) + run)]
        near = np.linalg.norm(ahead - border, axis=1) < tol
        back = _runs(near, run)
        if back.size and back[0] + k <= ret_px and (back[0] + k) > line_px:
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
    return _half_cross(prof, lo + j + off, k, border), float(d[j]), border, skipped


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
    s0 = int(round(SKIP_MM * ppm))
    own = np.median(prof[s0:max(s0 + 2, lo + j - k)], axis=0)     # this strip's own border colour
    return _half_cross(prof, lo + j + off, k, own), float(d[j]), border, 0


def _noise_floor(stack: np.ndarray, ppm: float) -> np.ndarray:
    """Noise of the median profile of these strips at each depth, judged on the border side
    of each depth. On a textured (glitter) border the strips differ a lot, and the median can
    still show a step that is only noise. The spread is taken after removing a straight-line
    trend along the edge (uneven lighting changes smoothly along an edge and is not texture),
    and on the border side of each candidate (the artwork behind a real edge varies a lot
    between strips, which says nothing about the border)."""
    n = len(stack)
    if n >= 7:
        # running median of neighbouring strips: removes smooth changes along the edge
        # (lighting, the sheen of silver foil, which is not a straight line) and keeps the
        # strip-to-strip texture of glitter
        pad = np.concatenate([stack[:1], stack[:1], stack, stack[-1:], stack[-1:]])
        trend = np.median(np.stack([pad[i:i + n] for i in range(5)]), axis=0)
        resid = stack - trend
    else:
        X = np.stack([np.ones(n), np.linspace(-1, 1, n)], axis=1)
        flat = stack.reshape(n, -1)
        beta, *_ = np.linalg.lstsq(X, flat, rcond=None)
        resid = (flat - X @ beta).reshape(stack.shape)
    spread = 1.4826 * np.median(np.linalg.norm(resid, axis=2), axis=0)
    noise = NOISE_FACTOR * 1.25 * spread / math.sqrt(n) * math.sqrt(2)
    k = max(2, int(round(STEP_MM * ppm)))
    return np.array([float(noise[max(0, i - 2 * k):max(1, i - k + 1)].max()) for i in range(len(noise))])


def _edge_width(profiles, ppm: float, offset: float = 0.0) -> dict:
    """Border width of one edge.

    1. Each strip is screened on its own: a strip whose first mark returns to the border
       colour (text such as the copyright line, a symbol) is set aside, as is any edge found
       after it. Modern fronts print the copyright line across the middle of the bottom
       border; the strips beyond its ends still show the printed edge.
    2. The edge is found on the median profile of the remaining (clean) strips, with the
       texture noise floor and the two-candidates check, then refined in each clean strip near
       that depth; a strip with no step there does not count.
    3. The agreeing strips must be enough, most of the clean ones, and spread along the
       edge (both halves), so that one stretch of edge cannot decide alone."""
    n = len(profiles)
    samples = [{"at": round(fr, 3), "state": "no_edge"} for fr, _ in profiles]
    text = []
    # weak marks the border texture could produce (glitter, foil) are not text: the same noise
    # floor as below, from all strips
    floor_all = _noise_floor(np.stack([p for _, p in profiles]), ppm)
    for i, (fr, prof) in enumerate(profiles):
        r = _first_step(prof, ppm, MIN_STEP, floor_all)
        if r is not None and r[3]:
            text.append(i)
            samples[i]["state"] = "text"
    clean = [i for i in range(n) if i not in text]
    base = {"strips": n, "text_strips": len(text), "clean_strips": len(clean), "samples": samples,
            "method": "strip-profile"}
    if len(clean) < MIN_AGREE:
        why = (f"text or a symbol inside the border in {len(text)} of {n} strips; "
               f"{len(clean)} clean strips are too few: place the guides by hand")
        return {**base, "measured": False, "why": why, "agree": 0, "text_in_border": True}
    stack = np.stack([profiles[i][1] for i in clean])
    med_prof = np.median(stack, axis=0)
    floor = _noise_floor(stack, ppm)
    med = _first_step(med_prof, ppm, MEDIAN_MIN_STEP, floor)
    plain = _first_step(med_prof, ppm, MEDIAN_MIN_STEP)      # text detection ignores the noise floor
    if (med is not None and med[3]) or (plain is not None and plain[3]):
        # the clean strips together still show a mark inside the border (faint text spread
        # over many strips): whichever step follows it cannot be trusted
        return {**base, "measured": False, "why": "text or a symbol lies inside the border before its edge: "
                                                  "place the guides by hand", "agree": 0, "text_in_border": True}
    if med is not None and plain is not None and abs(med[0] - plain[0]) > CONSENSUS_MM * ppm:
        # a weaker step comes first, and it is within what the border texture could produce
        return {**base, "measured": False, "agree": 0,
                "why": f"two candidate edges ({(plain[0] + offset) / ppm:.2f} and {(med[0] + offset) / ppm:.2f} mm in) "
                       "on a textured border: place the guides by hand"}
    found = []
    for i in clean:
        fr, prof = profiles[i]
        r = _near_step(prof, ppm, med[0], med[2]) if med is not None else _first_step(prof, ppm)
        if r is not None and r[0] is not None:
            found.append((i, fr, r[0] + offset, r[1], r[2]))
            samples[i].update(state="found", mm=round((r[0] + offset) / ppm, 3))
    if len(found) < MIN_AGREE:
        return {**base, "measured": False, "agree": len(found),
                "why": f"printed border edge found in {len(found)} of {n} strips"}
    w = np.array([f[2] for f in found])
    m0 = float(np.median(w))
    sig = 1.4826 * float(np.median(np.abs(w - m0)))
    agree = np.abs(w - m0) <= max(3 * sig, AGREE_MM * ppm)
    for f, ok in zip(found, agree):
        samples[f[0]]["state"] = "used" if ok else "rejected"
    na = int(agree.sum())
    fr = np.array([f[1] for f in found])[agree]
    mid = (SPAN_INNER[0] + SPAN_INNER[1]) / 2
    halves = (int((fr < mid).sum()), int((fr >= mid).sum()))
    if na < MIN_AGREE or na < MIN_AGREE_FRACTION * len(clean):
        return {**base, "measured": False, "agree": na,
                "why": f"only {na} of {len(clean)} clean strips agree on the border edge"}
    if min(halves) < MIN_PER_HALF:
        return {**base, "measured": False, "agree": na,
                "why": f"the agreeing strips cover only one half of the edge ({halves[0]} and {halves[1]}): "
                       "place the guides by hand"}
    wa = w[agree]
    # how uniform the border itself is along the edge: a printed border is one colour (with
    # smooth lighting changes); on a full-art card the "border" region is artwork and varies
    s0 = int(round(SKIP_MM * ppm))
    k = max(2, int(round(STEP_MM * ppm)))
    cols = np.array([np.median(profiles[f[0]][1][s0:max(s0 + 2, int(f[2] - offset) - k)], axis=0)
                     for f, ok in zip(found, agree) if ok])
    X = np.stack([np.ones(len(cols)), fr], axis=1)
    beta, *_ = np.linalg.lstsq(X, cols, rcond=None)
    variation = 1.4826 * float(np.median(np.linalg.norm(cols - X @ beta, axis=1)))
    spread = 1.4826 * float(np.median(np.abs(wa - np.median(wa))))
    # trimmed mean: where the art behind the border is uneven (the blue back's swirl) the
    # strips split between two nearby features and a median jumps between them when the
    # strip set changes; the trimmed mean moves smoothly
    ws = np.sort(wa)
    cut = int(len(ws) * 0.2)
    width = float(ws[cut:len(ws) - cut].mean())
    se = max(spread / math.sqrt(len(wa)), 0.25)
    # strips, half a pixel per edge, and how well the edge itself is defined: where the strips
    # split between two nearby features (on the blue back the swirl's dark outline sits up to
    # ~0.13 mm before the edge of its light parts) a person could put the edge anywhere between
    # them, so the range of the middle 60% of strips counts as a uniform spread; it does not
    # shrink with more strips
    defn = (float(np.percentile(wa, 80)) - float(np.percentile(wa, 20))) / math.sqrt(12)
    sigma = math.sqrt(se ** 2 + 0.5 ** 2 + 0.5 ** 2 + defn ** 2)
    border = np.median(np.array([f[4] for f, a in zip(found, agree) if a]), axis=0)
    strength = float(np.median([f[3] for f, a in zip(found, agree) if a]))
    tilt = float(np.polyfit(fr, wa, 1)[0]) / ppm if len(wa) >= 3 else 0.0   # mm over the sampled span
    res = {**base, "measured": True, "width_px": round(width, 2), "width_mm": round(width / ppm, 3),
           "sigma_mm": round(sigma / ppm, 4), "spread_mm": round(spread / ppm, 3),
           "definition_mm": round(defn / ppm, 3), "border_variation": round(variation, 1), "agree": na, "step": round(strength, 1), "tilt_mm": round(tilt, 3),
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
        out[key] = {"status": "measured", **r, **_axis_detail(a, b, wa, wb, r)}
    return out


def _axis_detail(a: str, b: str, wa: dict, wb: dict, r: dict) -> dict:
    """Border widths, method, supporting samples and a confidence score for a measured axis.
    The score (0 to 1) summarises the uncertainty (70%) and the share of usable strips that
    agree (30%); it is a ranking aid, not a probability."""
    manual = wa.get("manual") or wb.get("manual")
    def share(w):
        return (w.get("agree") or 0) / max(1, w.get("clean_strips") or w.get("strips") or 1)
    s_unc = max(0.0, 1.0 - r["uncertainty_pts"] / MAX_UNCERTAINTY_PTS)
    s_agree = 1.0 if manual else min(share(wa), share(wb))
    return {"widths_mm": {a: wa.get("width_mm"), b: wb.get("width_mm")},
            "widths_px": {a: wa.get("width_px"), b: wb.get("width_px")},
            "method": "manual guides" if manual else (wa.get("method") if wa.get("method") == wb.get("method") else
                                                       f"{wa.get('method')} / {wb.get('method')}"),
            "samples": {a: wa.get("agree"), b: wb.get("agree")},
            "confidence_score": round(0.7 * s_unc + 0.3 * s_agree, 2)}


def _confidence(ax: dict, widths: dict) -> str:
    meas = [v for v in ax.values() if v.get("status") == "measured"]
    if not meas:
        return "none"
    worst_unc = max(v["uncertainty_pts"] for v in meas)
    if len(meas) == 2 and worst_unc <= 1.5 and min(v.get("confidence_score", 0) for v in meas) >= 0.75:
        return "high"
    return "medium" if worst_unc <= 3.0 else "low"


def measure(img: np.ndarray, dpi, side: str = "front", layout: str = "standard",
            print_layout: Optional[dict] = None) -> dict:
    """Centering of one side from an original scan. Returns status "measured" (with per-axis
    status, as one axis can abstain while the other is measured) or "abstained" with why."""
    from app.services.card_visual import customer_crop, valid_dpi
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
        full = _silhouette(img)
        ys, xs = np.where(full > 0)
        if len(xs) < 1000 or min(xs.min(), ys.min(), img.shape[1] - xs.max(), img.shape[0] - ys.max()) < ppm:
            return _abstain(f"card edge not visible with background around it ({info.get('how')})")
        view, crop = img, [0, 0, img.shape[1], img.shape[0]]
    mask = _silhouette(view)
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
    rmask = _silhouette(rot)
    fits2 = _fit_edges(rmask, ppm, _bg_dist(rot))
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
    full_art = side == "front" and (print_layout or {}).get("layout") == "full_art"
    for s in SIDES:
        if full_art:
            widths[s] = {"measured": False, "method": "none", "full_art": True,
                         "why": "full-art card (the catalog image shows no printed border): judge the frame by eye "
                                "and place the guides by hand"}
            continue
        profs, off = _strip_profiles(lab, s, outer, ppm)
        widths[s] = _edge_width(profs, ppm, off)
        if widths[s].get("measured"):
            _cross_check(widths[s], lab, s, outer, ppm)
        if widths[s].get("width_px") is not None:
            sign = 1 if s in ("left", "top") else -1
            inner[s] = outer[s] + sign * widths[s]["width_px"]
    ax = axes(widths, layout)
    res = {**base, "status": "measured" if any(v["status"] == "measured" for v in ax.values()) else "abstained",
           "outer": {s: round(outer[s] / (Wv if s in ("left", "right") else Hv), 5) for s in SIDES},
           "inner": {s: round(inner[s] / (Wv if s in ("left", "right") else Hv), 5) for s in inner},
           "outer_px": {s: round(float(outer[s]), 2) for s in SIDES},
           "borders": widths, "axes": ax, "confidence": _confidence(ax, widths),
           "edge_noise_mm": round(edge_noise, 3), "print_layout": (print_layout or {}).get("layout", "unknown")}
    if res["status"] == "abstained":
        res["why"] = "; ".join(f"{k}: {v['why']}" for k, v in ax.items())
    return res


def _line_support(lab: np.ndarray, side: str, outer: dict, ppm: float, fracs: list,
                  limit_px: float = 1e9) -> Optional[float]:
    """Second, independent estimate of a printed edge: the colour gradient across the edge at
    every pixel of the strips that were used, projected along the edge (a Hough search for lines
    parallel to the deskewed edge). The strongest line between the outer edge and just past the
    strip estimate (limit_px) is the edge, provided it stands LINE_PEAK_FACTOR times above the
    median gradient of that range or reaches LINE_PEAK_SHARE of the strongest line in the band
    (else no clear straight edge); in pixels from the exact outer
    edge. Text strips are left out like in the strip method."""
    L, R, T, B = (int(round(outer[s])) for s in SIDES)
    offset_guess = {"left": L - outer["left"], "top": T - outer["top"], "right": outer["right"] - R,
                    "bottom": outer["bottom"] - B}[side]
    depth = int(round(MAX_BORDER_MM * ppm))
    lo = int(round(max(MIN_BORDER_MM - 0.15, SKIP_MM) * ppm))
    span = (B - T) if side in ("left", "right") else (R - L)
    a0 = T if side in ("left", "right") else L
    half = 0.5 * (SPAN_INNER[1] - SPAN_INNER[0]) / STRIPS * span
    rows = []
    for f in fracs:
        c = a0 + f * span
        rows.append((int(c - half), int(c + half)))
    acc = None
    for r0, r1 in rows:
        if side == "left":
            band = lab[r0:r1, L:L + depth]
        elif side == "right":
            band = lab[r0:r1, max(0, R - depth):R][:, ::-1]
        elif side == "top":
            band = lab[T:T + depth, r0:r1].transpose(1, 0, 2)
        else:
            band = lab[max(0, B - depth):B, r0:r1][::-1].transpose(1, 0, 2)
        g = np.linalg.norm(np.diff(band, axis=1), axis=2).sum(axis=0)
        acc = g if acc is None else acc[:len(g)] + g[:len(acc)]
    if acc is None or len(acc) <= lo + 2:
        return None
    acc = np.convolve(acc, np.ones(3) / 3, mode="same")
    seg = acc[lo:]
    peaks = [i for i in range(1, len(seg) - 1) if seg[i] >= seg[i - 1] and seg[i] >= seg[i + 1]]
    # the strongest straight line between the outer edge and just past the strip estimate
    # (artwork further in, such as aligned panels, can print stronger lines; they do not count)
    near = [i for i in peaks if i + lo <= limit_px - offset_guess]
    if not near:
        return None
    best = max(seg[i] for i in near)
    # the first of nearly equal lines: a thin rule line gives two (entering and leaving it), and
    # the border ends at the first
    j = next(i for i in near if seg[i] >= 0.8 * best)
    stop = int(min(len(seg), limit_px - offset_guess - lo + 1))
    if seg[j] < LINE_PEAK_FACTOR * float(np.median(seg[:max(3, stop)])) and \
            seg[j] < LINE_PEAK_SHARE * max(seg[i] for i in peaks):
        return None                     # no line stands out, neither from the band's texture nor among its lines
    den = seg[j - 1] - 2 * seg[j] + seg[j + 1]
    off = max(-0.5, min(0.5, float(0.5 * (seg[j - 1] - seg[j + 1]) / den))) if abs(den) > 1e-6 else 0.0
    # np.diff index i is the boundary between pixels i and i + 1 of the band: position i + 1
    pos = lo + j + off + 1
    o = {"left": L - outer["left"], "top": T - outer["top"], "right": outer["right"] - R,
         "bottom": outer["bottom"] - B}[side]
    return float(pos + o)


def _cross_check(w: dict, lab, side: str, outer: dict, ppm: float) -> None:
    """Compare the strip-profile edge with the line-support edge; when they disagree by more
    than the edge's own uncertainty allows, the edge is not measured (both are reported)."""
    fracs = [s["at"] for s in w.get("samples") or [] if s["state"] == "used"]
    alt = _line_support(lab, side, outer, ppm, fracs, w["width_px"] + CONSENSUS_MM * ppm)
    if alt is None:
        w.update(measured=False, why="no straight edge found by the second method (line support)")
        return
    d = abs(alt - w["width_px"]) / ppm
    tol = max(METHOD_AGREE_MM, 2.5 * w["sigma_mm"])
    w["line_support_mm"] = round(alt / ppm, 3)
    w["methods_diff_mm"] = round(d, 3)
    if d > tol:
        w.update(measured=False, why=f"the two detection methods disagree ({w['width_mm']:.2f} vs {alt / ppm:.2f} mm): "
                                     "place the guides by hand")
    else:
        w["method"] = "strip-profile + line-support"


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


GEOMETRY_KEYS = ("crop", "angle_deg", "view_px")


def same_geometry(a: dict, b: dict) -> bool:
    return all((a or {}).get(k) == (b or {}).get(k) for k in GEOMETRY_KEYS)


def _to_original(geom: dict, x: float, y: float) -> tuple[float, float]:
    """A point of a deskewed view (pixels) in the original scan's pixels."""
    x0, y0, x1, y1 = geom["crop"]
    Wv, Hv = x1 - x0, y1 - y0
    M = cv2.getRotationMatrix2D((Wv / 2, Hv / 2), -float(geom.get("angle_deg") or 0), 1.0)
    Mi = cv2.invertAffineTransform(M)
    ox, oy = Mi @ np.array([x, y, 1.0])
    return float(ox + x0), float(oy + y0)


def _from_original(geom: dict, x: float, y: float) -> tuple[float, float]:
    x0, y0, x1, y1 = geom["crop"]
    Wv, Hv = x1 - x0, y1 - y0
    M = cv2.getRotationMatrix2D((Wv / 2, Hv / 2), -float(geom.get("angle_deg") or 0), 1.0)
    vx, vy = M @ np.array([x - x0, y - y0, 1.0])
    return float(vx), float(vy)


def remap_guides(guides: dict, src: dict, dst: dict) -> dict:
    """Guides placed on one measurement's deskewed view (fractions), expressed in another
    measurement's view of the same scan (after a re-measurement changed the crop or the
    rotation). Each guide's middle point goes through the original scan's pixels; the rotations
    differ by hundredths of a degree, so the guide stays parallel to the new edge."""
    Ws, Hs = src["view_px"]
    Wd, Hd = dst["view_px"]
    out = {}
    for part in ("outer", "inner"):
        g = guides.get(part) or {}
        o = (guides.get("outer") or {})
        # middle of the card along each guide, in the source view
        cy = 0.5 * ((o.get("top", 0.0) + o.get("bottom", 1.0)) * Hs)
        cx = 0.5 * ((o.get("left", 0.0) + o.get("right", 1.0)) * Ws)
        res = {}
        for side, f in g.items():
            px, py = (f * Ws, cy) if side in ("left", "right") else (cx, f * Hs)
            vx, vy = _from_original(dst, *_to_original(src, px, py))
            res[side] = round((vx / Wd) if side in ("left", "right") else (vy / Hd), 6)
        out[part] = res
    return out


def carry_manual(manual: dict, new_auto: dict) -> dict:
    """Saved manual guides after the automatic measurement was re-run: the same guides, moved
    into the new measurement's image geometry, with the ratios recomputed. Nothing a person
    placed is dropped; the previous geometry is kept for reference."""
    out = {}
    for side, man in (manual or {}).items():
        auto = (new_auto or {}).get(side) or {}
        if not isinstance(man, dict) or not man.get("view_px") or not auto.get("view_px"):
            out[side] = man
            continue
        if same_geometry(man, auto):
            out[side] = man
            continue
        g = remap_guides({"outer": man.get("outer") or {}, "inner": man.get("inner") or {}}, man, auto)
        res = manual_measurement(auto, g, man.get("layout") or "standard")
        res["at"] = man.get("at")
        res["carried_from"] = {k: man.get(k) for k in GEOMETRY_KEYS + ("version",)}
        out[side] = res
    return out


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


def measure_card(front_path: Optional[str], back_path: Optional[str], dpi, layout: str = "standard",
                 print_layout: Optional[dict] = None) -> dict:
    out = {"version": VERSION, "print_layout": print_layout or {"layout": "unknown"}}
    for side, p in (("front", front_path), ("back", back_path)):
        if not p:
            out[side] = _abstain("no image")
            continue
        img = cv2.imread(str(p))
        out[side] = _abstain("image could not be read") if img is None else measure(img, dpi, side, layout, print_layout)
    return out
