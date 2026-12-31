"""
Condition assessment from the 600 DPI front and back scans: a suggestion with evidence for a
person to confirm, never a grade.

Deterministic measurements (on the edge-preserving condition view: the whole card with real
scanner background around it):
  - corners: card silhouette against an ideal rounded corner (missing card = chipped or worn
    tip), and whitening (bright, colourless pixels) just inside the corner
  - edges: whitening in a thin band along each edge (only measurable on coloured or dark
    borders; on white or silver borders it is reported as not assessable) and nicks
    (deviations of the silhouette from a straight edge)
  - centering: printed border width on each side, measured along several scan lines
  - scanner artifacts: thin vertical streaks found in the background margin are excluded from
    every measurement and reported as artifacts, not defects
A local vision model (default qwen3-vl:32b) looks at magnified views of all eight corners and
both sides and reports wear, whitening, creases and scratches as structured observations.

What flatbed scans cannot show: surface scratches and dents on glossy or holo areas (one fixed
light angle), soft creases without a printed line break, back-side gloss. These are listed as
limitations, not assumed absent.

Near Mint is only suggested when every corner and edge was measurable on both sides, the
measurements are clean, and the model agrees. Missing evidence (no visible card edge,
hardware-cropped scan, no DPI) gives no suggestion. Thresholds are provisional: they have not
been calibrated against cards of known condition (calibration plan in CONDITION_ASSESSMENT.md).
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

VERSION = "condition-v3 (provisional, uncalibrated)"
CORNER_RADIUS_MM = 3.2           # standard trading card corner radius (about 1/8 inch)
CORNER_BOX_MM = 6.0              # magnified corner region
EDGE_BAND_MM = 0.8               # whitening band inside the card edge
GRADES = ("NM", "LP", "MP", "HP", "DMG")
# Provisional thresholds (worst corner, worst measurable edge), not calibrated. Corner values on
# the owner's 11 overscan cards (condition not independently known) were 0.02 to 0.08: that is
# the measurement baseline (corner radius and pixel alignment), so "minor" starts above it.
CORNER_MINOR, CORNER_MODERATE, CORNER_HEAVY = 0.10, 0.18, 0.30
# Milestone 10: two scans of the same 22 cards differ by up to 0.03 in corner "missing" (95th
# percentile; max 0.057). A worst corner less than this above the minor limit is within
# repeat-scan noise: it blocks Near Mint and asks for a look, but does not make a grade.
CORNER_REPEAT_NOISE = 0.03
EDGE_MINOR, EDGE_MODERATE, EDGE_HEAVY = 0.015, 0.05, 0.12
CENTERING_LIMIT = 0.65           # worst side share above this (65/35) is noted


def _mm(px_per_mm: float, mm: float) -> int:
    return max(2, int(round(px_per_mm * mm)))


def _streak_columns(view: np.ndarray, card_rect) -> list[int]:
    """Columns lit in most rows of the background margin above and below the card: scanner
    streaks (dust or a mark on the sensor glass), not card defects."""
    x0, y0, x1, y1 = card_rect
    H, W = view.shape[:2]
    rows = [r for r in (view[:max(0, y0 - 3)], view[min(H, y1 + 3):]) if r.size and r.shape[0] >= 5]
    if not rows:
        return []
    bg = np.concatenate([r.reshape(-1, 3) for r in rows]).astype(np.int32)
    med = np.median(bg, axis=0)
    cols = set()
    for r in rows:
        lit = (np.abs(r.astype(np.int32) - med).max(axis=2) > 25).mean(axis=0)
        cols |= set(int(c) for c in np.where(lit > 0.5)[0])
    return sorted(cols)


def _bg_distance(view: np.ndarray) -> np.ndarray:
    """Per pixel: largest channel difference from the scanner background colour."""
    from app.services.card_visual import _ring
    bg = np.median(_ring(view), axis=0).astype(np.int32)
    return np.abs(view.astype(np.int32) - bg).max(axis=2)


# Minimum colour difference between the card just inside a corner or edge and the scanner
# background for the silhouette there to be measurable. Dark full-art borders on the black
# background fall below it (M7: Mew ex and Mega Gardevoir ex corners read as 100% "missing").
CARD_MM = (63.0, 88.0)
EDGE_CONTRAST_MIN = 35       # the blue back measures 46 to 57 against the black background


def _card_mask(view: np.ndarray) -> np.ndarray:
    """Card silhouette: everything except the background-coloured area connected to the image
    border (dark artwork inside the card is enclosed by the card and stays card)."""
    from app.services.card_visual import _ring
    d = _bg_distance(view)
    bglike = (d <= 40).astype(np.uint8)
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


CORNER_MASK_THR = 40            # _card_mask's background threshold


def _corner_mask(dist: np.ndarray, cx: int, cy: int, box: int, name: str, thr: float) -> np.ndarray:
    """Card pixels of one corner box with a threshold of its own: background is what is
    background-coloured AND connected to the outside of the corner (the two outer sides of a
    region extended outward), so dark artwork inside the corner stays card."""
    H, W = dist.shape
    m = box // 2
    x0 = cx - m if "l" in name else cx
    y0 = cy - m if "t" in name else cy
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x0 + box + m), min(H, y0 + box + m)
    reg = (dist[y0:y1, x0:x1] <= thr).astype(np.uint8)
    n, lab = cv2.connectedComponents(reg, connectivity=4)
    edges = [lab[0] if "t" in name else lab[-1], lab[:, 0] if "l" in name else lab[:, -1]]
    outside = set(np.unique(np.concatenate(edges))) - {0}
    bg = np.isin(lab, list(outside)) & (reg == 1)
    card = (~bg).astype(np.uint8)
    card = cv2.morphologyEx(card, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    return card[cy - y0:cy - y0 + box, cx - x0:cx - x0 + box]


def _light_border(px: np.ndarray) -> bool:
    """Colourless borders (white, silver, grey at ANY brightness) hide edge whitening: wear is
    white on white, and silver foil has bright colourless highlights that read as wear. Only
    coloured borders (the blue back, gold, yellow) and near-black ones are assessable.
    Milestone 7: a dark silver bottom border (median V below the old 140 cut-off) was judged
    assessable and its foil highlights gave Basic Grass Energy a false Lightly Played."""
    if px.size == 0:
        return True
    hsv = cv2.cvtColor(px, cv2.COLOR_BGR2HSV)
    v, sat = float(np.median(hsv[..., 2])), float(np.median(hsv[..., 1]))
    return sat < 70 and v > 60


def _ideal_corner(size: int, radius: int, corner: str) -> np.ndarray:
    """Card area of a perfect rounded corner in a size x size box (corner of the card at the
    box's outer corner)."""
    m = np.ones((size, size), np.uint8)
    yy, xx = np.mgrid[0:size, 0:size]
    cy = cx = radius
    outside = (yy < radius) & (xx < radius) & (np.hypot(yy - cy, xx - cx) > radius)
    m[outside] = 0
    if "r" in corner:
        m = m[:, ::-1]
    if corner.startswith("b"):
        m = m[::-1]
    return m


def _white(px: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(px, cv2.COLOR_BGR2HSV)
    return (hsv[..., 2] > 200) & (hsv[..., 1] < 45)


def measure_side(view: np.ndarray, dpi: float, side_name: str = "back") -> dict:
    """Measurements for one side of the card (view: whole card with background margin)."""
    ppm = dpi / 25.4
    H, W = view.shape[:2]
    mask = _card_mask(view)
    dist = _bg_distance(view)
    ys, xs = np.where(mask > 0)
    if len(xs) < 1000:
        return {"measurable": False, "why": "card outline not found"}
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    # outline sanity: a card is 63 x 88 mm and fills its bounding box (rounded corners only). A
    # dark border close to the background colour lets the background leak into the card (M7:
    # Mega Gardevoir ex lost its top third and read as "heavily played").
    bw, bh = (x1 - x0) / ppm, (y1 - y0) / ppm
    short, long_ = sorted((bw, bh))
    fill = float(mask[y0:y1, x0:x1].mean())
    if abs(short - CARD_MM[0]) > 2.5 or abs(long_ - CARD_MM[1]) > 2.5 or fill < 0.97:      # a card fed about 0.5 degrees askew fills about 98% of its box
        return {"measurable": False, "why": f"card outline unreliable ({bw:.1f} x {bh:.1f} mm, {fill:.1%} filled): "
                                            "border colour too close to the scanner background"}
    margin_px = min(x0, y0, W - x1, H - y1)
    if margin_px < _mm(ppm, 1.0):
        return {"measurable": False, "why": "card edge touches the image border (edge not fully visible)"}
    streaks = _streak_columns(view, (x0, y0, x1, y1))
    keep = np.ones(W, bool)
    for c in streaks:
        keep[max(0, c - 2):c + 3] = False
    box = _mm(ppm, CORNER_BOX_MM)
    rad = _mm(ppm, CORNER_RADIUS_MM)
    band = _mm(ppm, EDGE_BAND_MM)
    rel = lambda bx0, by0, bx1, by1: [round(bx0 / W, 4), round(by0 / H, 4), round(bx1 / W, 4), round(by1 / H, 4)]
    corners = {}
    for name, (cx, cy) in {"tl": (x0, y0), "tr": (x1 - box, y0), "bl": (x0, y1 - box), "br": (x1 - box, y1 - box)}.items():
        actual = mask[cy:cy + box, cx:cx + box]
        ideal = _ideal_corner(box, rad, name)[:actual.shape[0], :actual.shape[1]]
        missing = float(((ideal == 1) & (actual == 0)).sum()) / max(1, int(ideal.sum()))
        # whitening just inside the silhouette of the corner
        inner = cv2.erode(actual, np.ones((band, band), np.uint8))
        rim = (actual == 1) & (inner == 0) & keep[cx:cx + box][None, :]
        px = view[cy:cy + box, cx:cx + box]
        white = float((_white(px) & rim).sum()) / max(1, int(rim.sum()))
        light = _light_border(px[(actual == 1) & (inner == 1)].reshape(-1, 1, 3) if ((actual == 1) & (inner == 1)).any() else px)
        interior = cv2.erode(ideal.astype(np.uint8), np.ones((2 * band, 2 * band), np.uint8)) == 1
        dbox = dist[cy:cy + box, cx:cx + box][:interior.shape[0], :interior.shape[1]]
        contrast = float(np.median(dbox[interior])) if interior.any() else 0.0
        if EDGE_CONTRAST_MIN <= contrast < 2 * CORNER_MASK_THR:
            # milestone 10: a dark corner just above the contrast minimum (Mew ex: 39) crosses
            # the silhouette's fixed threshold of 40 in places, and those pixels read as missing
            # card (Heavily Played on one scan, not measurable on the other). Its outline is
            # taken at half its own contrast instead, the same rule as the centering outer edge;
            # bright corners keep the fixed threshold (their corner baseline is unchanged).
            actual = _corner_mask(dist, cx, cy, box, name, 0.5 * contrast)
            missing = float(((ideal == 1) & (actual[:ideal.shape[0], :ideal.shape[1]] == 0)).sum()) / max(1, int(ideal.sum()))
        if contrast < EDGE_CONTRAST_MIN:
            corners[name] = {"missing": None, "whitening": None, "wear": None, "measurable": False,
                             "contrast": round(contrast), "box": rel(cx, cy, cx + box, cy + box),
                             "why": "card colour too close to the scanner background at this corner"}
            continue
        corners[name] = {"missing": round(missing, 3), "whitening": None if light else round(white, 3),
                         "wear": round(missing + (0 if light else 0.5 * white), 3), "measurable": True,
                         "contrast": round(contrast), "box": rel(cx, cy, cx + box, cy + box)}
    # edges: whitening in a band that follows the real silhouette, and nicks measured against a
    # line fitted to the edge (a card fed slightly askew is not "nicked")
    rim_all = (mask == 1) & (cv2.erode(mask, np.ones((band, band), np.uint8)) == 0) & keep[None, :]
    white_all = _white(view)
    edges = {}
    spans = {"top": (slice(y0, y0 + 3 * band), slice(x0 + box, x1 - box)),
             "bottom": (slice(y1 - 3 * band, y1), slice(x0 + box, x1 - box)),
             "left": (slice(y0 + box, y1 - box), slice(x0, x0 + 3 * band)),
             "right": (slice(y0 + box, y1 - box), slice(x1 - 3 * band, x1))}
    # the printed border just inside the rim (1.2 to 2 mm in; modern borders are 2.4 mm or wider)
    i0, i1 = int(1.5 * band), int(2.5 * band)
    inner = {"top": (slice(y0 + i0, y0 + i1), slice(x0 + box, x1 - box)),
             "bottom": (slice(y1 - i1, y1 - i0), slice(x0 + box, x1 - box)),
             "left": (slice(y0 + box, y1 - box), slice(x0 + i0, x0 + i1)),
             "right": (slice(y0 + box, y1 - box), slice(x1 - i1, x1 - i0))}
    for side, (sy, sx) in spans.items():
        rim = rim_all[sy, sx]
        white = float((white_all[sy, sx] & rim).sum()) / max(1, int(rim.sum()))
        border = view[inner[side]]
        border_white = 1.0 if _light_border(border) else float(_white(border).mean())
        m = mask[sy, sx]
        # distance from the outer side of the strip to the first card pixel, per scan line
        if side == "top":
            pos = np.argmax(m > 0, axis=0).astype(float)
        elif side == "bottom":
            pos = np.argmax(m[::-1] > 0, axis=0).astype(float)
        elif side == "left":
            pos = np.argmax(m > 0, axis=1).astype(float)
        else:
            pos = np.argmax(m[:, ::-1] > 0, axis=1).astype(float)
        nick = 0.0
        if pos.size > 10:
            t = np.arange(pos.size)
            fit = np.polyval(np.polyfit(t, pos, 1), t)
            nick = float(((pos - fit) > max(2.0, 0.5 * band)).mean())
        hsv_b = cv2.cvtColor(border, cv2.COLOR_BGR2HSV) if border.size else None
        uniform = hsv_b is not None and float(np.std(hsv_b[..., 2])) < 45
        ec = float(np.median(dist[inner[side]])) if border.size else 0.0
        visible = ec >= EDGE_CONTRAST_MIN
        edges[side] = {"whitening": round(white, 3), "assessable": border_white < 0.5 and uniform and visible,
                       "border_white_share": round(border_white, 2), "nicks": round(nick, 3) if visible else None,
                       "contrast": round(ec), "edge_visible": visible,
                       "box": rel(sx.start, sy.start, sx.stop, sy.stop)}
    # centering: printed border width along several lines (first strong colour change inside the edge)
    g = cv2.GaussianBlur(view, (5, 5), 0).astype(np.int32)

    def border_width(line: np.ndarray) -> Optional[int]:
        lo, hi = _mm(ppm, 0.4), _mm(ppm, 8.0)
        if len(line) <= hi + 2:
            return None
        ref = np.median(line[lo:lo + _mm(ppm, 0.6)], axis=0)
        diff = np.abs(line[lo:hi] - ref).max(axis=1)
        idx = np.where(diff > 45)[0]
        return int(idx[0] + lo) if idx.size else None
    widths = {}
    for side in ("left", "right", "top", "bottom"):
        vals = []
        for f in np.linspace(0.3, 0.7, 7):
            if side in ("left", "right"):
                y = int(y0 + f * (y1 - y0))
                line = g[y, x0:x1] if side == "left" else g[y, x0:x1][::-1]
            else:
                x = int(x0 + f * (x1 - x0))
                line = g[y0:y1, x] if side == "top" else g[y0:y1, x][::-1]
            w = border_width(line)
            if w is not None:
                vals.append(w)
        widths[side] = round(float(np.median(vals)) / ppm, 2) if len(vals) >= 4 else None
    cen = {}
    # fronts: top/bottom borders carry text (name bar, copyright line) that ends the "border"
    # early, so only left/right centering is reported for fronts
    pairs = (("left", "right"),) if side_name == "front" else (("left", "right"), ("top", "bottom"))
    for a, b in pairs:
        if widths[a] and widths[b]:
            share = max(widths[a], widths[b]) / (widths[a] + widths[b])
            cen[f"{a}_{b}"] = f"{round(100 * widths[a] / (widths[a] + widths[b]))}/{round(100 * widths[b] / (widths[a] + widths[b]))}"
            cen[f"{a}_{b}_worst_share"] = round(share, 3)
    return {"measurable": True, "corners": corners, "edges": edges, "border_mm": widths, "centering": cen,
            "streak_columns": streaks, "card_box": rel(x0, y0, x1, y1), "margin_mm": round(margin_px / ppm, 1)}


def _severity(v: float, minor: float, moderate: float, heavy: float) -> str:
    return "heavy" if v >= heavy else "moderate" if v >= moderate else "minor" if v >= minor else "none"


MODEL_SCHEMA = {"type": "object", "properties": {
    "corners": {"type": "object", "properties": {k: {"type": "string", "enum": ["none", "slight", "moderate", "heavy", "unsure"]}
                                                  for k in ("front_tl", "front_tr", "front_bl", "front_br", "back_tl", "back_tr", "back_bl", "back_br")}},
    "edge_whitening": {"type": "string", "enum": ["none", "slight", "moderate", "heavy", "unsure"]},
    "creases_or_bends": {"type": "string", "enum": ["none visible", "possible", "visible", "unsure"]},
    "scratches_or_marks": {"type": "string", "enum": ["none visible", "possible", "visible", "unsure"]},
    "suggested": {"type": "string", "enum": ["NM", "LP", "MP", "HP", "DMG", "unsure"]},
    "notes": {"type": "string"}},
    "required": ["corners", "edge_whitening", "creases_or_bends", "scratches_or_marks", "suggested", "notes"]}

MODEL_PROMPT = (
    "These are scans of one Pokemon trading card. Image 1: a grid of its eight corners magnified (top row: front "
    "top-left, front top-right, back top-left, back top-right; bottom row: front bottom-left, front bottom-right, back "
    "bottom-left, back bottom-right). Image 2: the front. Image 3: the back. Every Pokemon card has evenly rounded "
    "corners by design (radius about 3 mm): a smooth, even curve is NOT wear. Judge only damage that differs from a new "
    "card: frayed or flattened corner tips, chips, white wear (white specks or lines on the coloured border, mostly visible "
    "on the dark blue back), creases, bends, scratches or marks. If the corners look like smooth even curves with no white "
    "specks, answer 'none'. Thin perfectly "
    "straight vertical lines running across the whole image are scanner streaks, not card damage. Flatbed scans hide "
    "many surface scratches, so answer 'unsure' rather than 'none visible' when the surface cannot be judged. Suggest a "
    "condition (NM, LP, MP, HP, DMG) only if the evidence supports it; otherwise 'unsure'. Notes: one short sentence.")


# Output budget for the condition question. qwen3-vl:32b reasons internally even with think
# disabled (and with a /no_think prompt): 11 of 20 physical cards used up 4,000 tokens before
# answering, and with 12,000 tokens all 4 retried cards still did (about 44,000 characters of
# reasoning, 325 s each; M7 diagnostics, CONDITION_ASSESSMENT.md). A same-budget retry at
# temperature 0 repeats the result, so by default a budget failure goes straight to the next
# model; CONDITION_RETRY_NUM_PREDICT above the budget enables one larger retry. Other technical
# failures (connection, invalid output) are retried once as is.
MODEL_BUDGET = int(os.getenv("CONDITION_NUM_PREDICT", "4000"))
MODEL_RETRY_BUDGET = int(os.getenv("CONDITION_RETRY_NUM_PREDICT", str(MODEL_BUDGET)))


def _ask_model(mdl, imgs) -> tuple[Optional[dict], dict]:
    """(answer or None, attempt record). Outcomes: answered, abstained (a valid 'unsure' answer)
    or technical_failure (budget used up, empty or invalid output, connection error): a technical
    failure is never treated as the model's opinion."""
    from app.services.local_vision import ModelBudgetExhausted, ModelTechnicalFailure, ask_json
    name = getattr(mdl, "model", None)
    tries = []
    budget = MODEL_BUDGET
    for attempt in range(2):
        t0 = time.time()
        try:
            ans = ask_json(mdl, imgs, MODEL_PROMPT, MODEL_SCHEMA, max_edge=1024, num_ctx=24576, num_predict=budget)
            tries.append({"num_predict": budget, "seconds": round(time.time() - t0, 1), "ok": True})
            outcome = "abstained" if ans.get("suggested") == "unsure" else "answered"
            return ans, {"model": name, "outcome": outcome, "tries": tries}
        except ModelBudgetExhausted as e:
            tries.append({"num_predict": budget, "seconds": round(time.time() - t0, 1), "error": str(e), **e.meta})
            if budget >= MODEL_RETRY_BUDGET:
                break
            budget = MODEL_RETRY_BUDGET
        except ModelTechnicalFailure as e:
            tries.append({"num_predict": budget, "seconds": round(time.time() - t0, 1), "error": str(e), **e.meta})
        except Exception as e:                       # connection, timeout, HTTP error
            tries.append({"num_predict": budget, "seconds": round(time.time() - t0, 1), "error": type(e).__name__})
    return None, {"model": name, "outcome": "technical_failure", "reason": tries[-1].get("error", "failed"),
                  "tries": tries}


def model_defects(m: Optional[dict]) -> list[str]:
    """Defects the model itself reported (its grade counts only when it names one)."""
    if not m:
        return []
    out = [f"corner {k}: {v}" for k, v in (m.get("corners") or {}).items() if v in ("slight", "moderate", "heavy")]
    if m.get("edge_whitening") in ("slight", "moderate", "heavy"):
        out.append(f"edge whitening: {m['edge_whitening']}")
    if m.get("creases_or_bends") in ("possible", "visible"):
        out.append(f"crease or bend: {m['creases_or_bends']}")
    if m.get("scratches_or_marks") == "visible":
        out.append("scratches or marks: visible")
    return out


def _corner_montage(views: dict, measures: dict, path: Path) -> Optional[Path]:
    tiles = []
    for row in (("front", "tl"), ("front", "tr"), ("back", "tl"), ("back", "tr")), (("front", "bl"), ("front", "br"), ("back", "bl"), ("back", "br")):
        r = []
        for side, c in row:
            m = (measures.get(side) or {}).get("corners", {}).get(c)
            v = views.get(side)
            if m is None or v is None:
                r.append(np.zeros((360, 360, 3), np.uint8))
                continue
            H, W = v.shape[:2]
            x0, y0, x1, y1 = m["box"]
            crop = v[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)]
            r.append(cv2.resize(crop, (360, 360), interpolation=cv2.INTER_CUBIC))
        tiles.append(np.hstack(r))
    cv2.imwrite(str(path), np.vstack(tiles))
    return path


def assess(front_path: str, back_path: Optional[str], dpi, model=None) -> dict:
    """Condition suggestion for one card from its original scans. model: an
    OllamaVisionIdentifier (or None to skip the model)."""
    from app.services.card_visual import customer_crop, valid_dpi
    out = {"version": VERSION, "suggested": None, "confidence": "none", "observations": [], "regions": [],
           "reasons": [], "limitations": [
               "flatbed scans show surface scratches, dents and holo wear poorly (one fixed light angle)",
               "thresholds are provisional and not calibrated against cards of known condition",
               "a suggestion, not a grade: a person confirms before an individual listing"],
           "measured": {}, "model": None}
    views, measures = {}, {}
    for side, p in (("front", front_path), ("back", back_path)):
        if not p:
            continue
        img = cv2.imread(str(p))
        if img is None:
            continue
        d, why = valid_dpi(dpi, img.shape)
        view, info = customer_crop(img, d)
        if not info.get("cropped") or not d:
            measures[side] = {"measurable": False, "why": "card edge not visible with background around it "
                                                         f"({info.get('how', why)})"}
            continue
        views[side] = view
        measures[side] = measure_side(view, d, side)
    out["measured"] = measures
    missing = [s for s in ("front", "back") if not (measures.get(s) or {}).get("measurable")]
    for s in missing:
        out["reasons"].append(f"{s}: not measurable ({(measures.get(s) or {}).get('why', 'no image')})")
    worst_corner, worst_edge, assessable_edges, centering_notes = 0.0, 0.0, 0, []
    unmeasured_corners: list[str] = []
    for side, m in measures.items():
        if not m.get("measurable"):
            continue
        for c, v in m["corners"].items():
            if not v.get("measurable", True):
                unmeasured_corners.append(f"{side} {c}")
                out["regions"].append({"side": side, "kind": "corner", "name": c, "box": v["box"], "severity": "unmeasured"})
                continue
            sev = _severity(v["wear"], CORNER_MINOR, CORNER_MODERATE, CORNER_HEAVY)
            worst_corner = max(worst_corner, v["wear"])
            out["regions"].append({"side": side, "kind": "corner", "name": c, "box": v["box"], "severity": sev})
            if sev != "none":
                out["observations"].append({"side": side, "region": f"corner {c}", "kind": "corner wear", "severity": sev,
                                            "value": v, "box": v["box"]})
        for e, v in m["edges"].items():
            if not v["assessable"]:
                continue
            assessable_edges += 1
            sev = _severity(v["whitening"], EDGE_MINOR, EDGE_MODERATE, EDGE_HEAVY)
            worst_edge = max(worst_edge, v["whitening"])
            if sev != "none":
                out["observations"].append({"side": side, "region": f"{e} edge", "kind": "edge whitening", "severity": sev,
                                            "value": v, "box": v["box"]})
                out["regions"].append({"side": side, "kind": "edge", "name": e, "box": v["box"], "severity": sev})
            if (v.get("nicks") or 0) > 0.01:
                out["observations"].append({"side": side, "region": f"{e} edge", "kind": "edge nicks", "severity": "minor",
                                            "value": v, "box": v["box"]})
        light = [e for e, v in m["edges"].items() if not v["assessable"]]
        if light:
            out["reasons"].append(f"{side}: edge whitening not assessable on the colourless (white, silver or grey) {', '.join(light)} border")
        for k, v in m["centering"].items():
            if k.endswith("worst_share") and v > CENTERING_LIMIT:
                centering_notes.append(f"{side} centering {m['centering'][k.replace('_worst_share', '')]}")
        if m["streak_columns"]:
            out["observations"].append({"side": side, "region": "whole image", "kind": "scanner artifact",
                                        "severity": "none", "value": {"columns": m["streak_columns"][:10]},
                                        "note": "thin vertical streak(s) in the background margin: scanner, excluded"})
    if unmeasured_corners:
        out["reasons"].append("corners not measurable (card colour too close to the scanner background): "
                              + ", ".join(unmeasured_corners) + "; inspect them by eye")
    out["unmeasured_corners"] = unmeasured_corners
    for n in centering_notes:
        out["observations"].append({"side": n.split()[0], "region": "borders", "kind": "off-centre", "severity": "minor", "value": n})
    # local vision model
    models = model if isinstance(model, (list, tuple)) else ([model] if model is not None else [])
    if models and views:
        from app.services.local_vision import ask_json
        errors = []
        with tempfile.TemporaryDirectory() as td:
            mont = _corner_montage(views, measures, Path(td) / "corners.jpg")
            imgs = [mont]
            for side in ("front", "back"):
                if side in views:
                    p = Path(td) / f"{side}.jpg"
                    cv2.imwrite(str(p), views[side])
                    imgs.append(p)
            attempts = []
            for mdl_ in models:          # first model that answers; the next one is a fallback
                ans, att = _ask_model(mdl_, imgs)
                attempts.append(att)
                if ans is not None:      # an answer, including an abstention ("unsure"), ends the chain
                    out["model"] = {"name": mdl_.model, **ans}
                    break
                errors.append(f"{att['model']}: {att['reason']}")
            if out.get("model") is None and errors:
                out["model"] = {"name": None, "error": "; ".join(errors)[:300]}
            out["model_attempts"] = attempts
            if out.get("model") and len(attempts) > 1:
                out["model"]["fallback_after"] = errors
    # combine
    det = "NM"
    cs = _severity(worst_corner, CORNER_MINOR, CORNER_MODERATE, CORNER_HEAVY)
    es = _severity(worst_edge, EDGE_MINOR, EDGE_MODERATE, EDGE_HEAVY)
    order = {"none": 0, "minor": 1, "moderate": 2, "heavy": 3}
    worst = max(order[cs], order[es])
    near_limit = cs == "minor" and worst_corner < CORNER_MINOR + CORNER_REPEAT_NOISE and order[es] == 0
    if near_limit:
        worst = 0
        out["observations"].append({"side": "both", "region": "corners", "kind": "corner near the minor limit",
                                    "severity": "inspect", "value": round(worst_corner, 3)})
    det = GRADES[min(worst, 3)]
    if near_limit:
        out["reasons"].append(f"worst corner {worst_corner:.3f} is within repeat-scan noise ({CORNER_REPEAT_NOISE}) of the "
                              f"minor limit {CORNER_MINOR}: inspect it by eye (not counted as wear, not Near Mint)")
    out["reasons"].append(f"worst corner wear {worst_corner:.3f} ({cs}); worst measurable edge whitening {worst_edge:.3f} ({es}) "
                          f"on {assessable_edges} assessable edges")
    mdl = (out.get("model") or {}).get("suggested")
    cited = model_defects(out.get("model"))
    if mdl in GRADES and mdl != "NM" and not cited:
        out["reasons"].append(f"local model grade {mdl} ignored: it named no defect (every corner, edge and surface "
                              "answer was none or unsure)")
        out["model"]["unsupported_grade"] = mdl
        mdl = "unsure"
    if mdl == "NM" and cited:
        out["reasons"].append("local model said NM but reported " + "; ".join(cited[:3]) + ": treated as unsure")
        mdl = "unsure"
    if missing:
        out["suggested"], out["confidence"] = None, "none"
        out["reasons"].append("no suggestion: the card edge must be visible on both sides (Near Mint is never assumed)")
        return out
    measured = det
    model_only = False
    if mdl in GRADES and GRADES.index(mdl) > GRADES.index(det):
        det = mdl                       # the model saw something the measurements did not: the worse one wins
        model_only = True
        out["reasons"].append(f"local model reports more wear ({mdl}: {'; '.join(cited[:3])}) than the measurements "
                              f"({measured}): check the highlighted corners and edges")
    if (out.get("model") or {}).get("creases_or_bends") in ("visible", "possible"):
        out["observations"].append({"side": "both", "region": "surface", "kind": "possible crease or bend",
                                    "severity": "inspect", "value": out["model"]["creases_or_bends"]})
        out["reasons"].append("possible crease or bend reported by the local model: inspect the physical card")
        det = det if GRADES.index(det) >= 1 else "LP"
    if det == "NM":
        complete = assessable_edges >= 2 and len(measures) == 2 and not unmeasured_corners and not near_limit
        if not complete or mdl != "NM":
            out["suggested"] = None
            out["confidence"] = "none"
            out["reasons"].append("measurements show no wear, but Near Mint needs both sides measurable, assessable edges and "
                                  "the local model's agreement" + ("" if complete else " (edges not assessable on this border)") +
                                  ": confirm by eye")
            out["clean_measurements"] = True
            return out
    out["suggested"] = det
    agree = mdl in GRADES and mdl == measured
    out["confidence"] = "medium" if agree else "low"
    out["reasons"].append("measurements and local model agree" if agree else
                          "only the measurements support this (model unsure or unavailable)" if mdl not in GRADES else
                          "model only: the measurements do not show this wear" if model_only else
                          f"measurements suggest {measured}, local model {mdl}")
    return out


def condition_model():
    """Local vision models for condition observations, in order of preference
    (CONDITION_MODELS, default qwen3-vl:32b then qwen4 as fallback). Measured on 10 physical
    cards: qwen3-vl:32b answered 5 of 10 (its reasoning sometimes exhausts the output budget),
    20 to 110 s each; qwen4 answered 10 of 10 in about 2 s but said "unsure" for every card."""
    from app.services.local_vision import OllamaVisionIdentifier
    names = [n.strip() for n in os.getenv("CONDITION_MODELS", os.getenv("CONDITION_MODEL", "qwen3-vl:32b,qwen4:35b-a3b-nvfp4")).split(",")]
    out = []
    for name in names:
        if not name or name.lower() in ("none", "off"):
            continue
        m = OllamaVisionIdentifier(model=name, timeout=600)
        if m.health().get("ok"):
            out.append(m)
    return out or None
