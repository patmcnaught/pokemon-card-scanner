"""
Anniversary stamp detection (deterministic, no language model).

Anniversary reprints (for example the 30th Celebration Classic Collection) keep the original
card's artwork, collector number and set symbol, so number, name and model agreement cannot
separate them from the original printing. What they add is the anniversary Pikachu logo,
printed at a position that depends on the card layout. This module looks for that logo
anywhere on the card, at the card's known scale (scan DPI), in all four orientations.

Method: owner-confirmed stamp templates (cropped from physical scans, with a silhouette mask
including the logo's white outline) are matched against the card's edge map with masked
normalised correlation. Edges, not colours: the logo comes in several colour schemes (yellow,
rainbow on energy cards) but always has the same outline, ears and digits.

Calibration (physical test 3, leave-one-template-out; IDENTIFICATION_ACCURACY.md):
stamped physical fronts 0.70 to 0.95, physical backs at most 0.37; original printings of the
reprints 0.42 to 0.46 (catalog images); 600 high-resolution non-anniversary catalog images:
99th percentile 0.50 (the highest scores were 25th-anniversary products, same logo shape).
The 25th-anniversary logo scores 0.71 to 0.83: the detector says "anniversary logo", not which
anniversary; the catalog candidates say which.

Templates live outside Git (STAMP_TEMPLATES_DIR, default data/stamp_templates/): files
<name>.png and <name>_mask.png.

Second size family (milestone 8): 30th Celebration "Pikachu Rare" cards print an oversized gold
Pikachu silhouette across the lower half (about 55% of card width, 2.4x the templates; no white
outline; glitter texture; attack text across it). The outline templates score 0.40 to 0.47 there
at their scales and 0.34 to 0.39 when scaled to that size (plain cards score up to 0.39), so a
larger scale range alone cannot separate it. logo_layout() instead checks the logo's layout,
normalised by its own size: red "3" (open) and "0" (closed) side by side with two dark ear tips
of similar size at the expected places above them. Its own calibration (no physical scan used to
build it): 0 detections on 5,134 non-anniversary catalog images (2,976 random, 2,158 originals
and same-name products of anniversary cards); both oversized-logo Pikachu cards and every
yellow-logo card detected in both physical batches; 0 of 30 physical non-logo fronts per batch.
It only adds presence evidence; a missing logo is still judged by the outline templates.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

STAMP_PRESENT = float(os.getenv("STAMP_PRESENT", "0.65"))   # at or above: the logo is on the card
STAMP_ABSENT = float(os.getenv("STAMP_ABSENT", "0.50"))     # at or below: no logo found (weak evidence)
WORK_DPI = 200
TEMPLATE_DPI = 600
SCALES = (0.9, 0.95, 1.0, 1.05, 1.1)

# Catalog products that carry an anniversary logo: decided from the catalog's own set and
# product names, never from a list of cards.
ANNIVERSARY = re.compile(r"(?i)\bcelebrations?\b|anniversary")
# Products whose logo the templates are known to detect (30th; the 25th Celebrations logo has
# the same outline). Only for these may a missing logo count against the product.
KNOWN_LOGO = re.compile(r"(?i)30th|\bcelebrations?\b")
EARLY_EXIT = 0.80


def is_anniversary(product) -> bool:
    return bool(ANNIVERSARY.search(f"{product.set_name} {product.name}"))


def has_known_logo(product) -> bool:
    return bool(KNOWN_LOGO.search(f"{product.set_name} {product.name}"))


@dataclass
class StampResult:
    score: float
    template: Optional[str]
    present: bool
    absent: bool
    box: Optional[list] = None      # where the logo was found: [x0, y0, x1, y1] as fractions of the card

    def describe(self) -> str:
        state = "present" if self.present else "not found" if self.absent else "unclear"
        return f"anniversary logo {state} (score {self.score:.2f}{', ' + self.template if self.template else ''})"


def _edges(gray: np.ndarray) -> np.ndarray:
    e = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 40, 120)
    return cv2.GaussianBlur(e.astype(np.float32), (5, 5), 0)


class StampDetector:
    def __init__(self, templates_dir: Optional[Path] = None):
        d = Path(templates_dir or os.getenv("STAMP_TEMPLATES_DIR", str(Path(__file__).resolve().parents[2] / "data" / "stamp_templates")))
        self.templates: list[tuple[str, np.ndarray, np.ndarray]] = []
        if d.exists():
            for p in sorted(d.glob("*.png")):
                if p.stem.endswith("_mask") or not (d / f"{p.stem}_mask.png").exists():
                    continue
                t = cv2.imread(str(p))
                m = cv2.imread(str(d / f"{p.stem}_mask.png"), cv2.IMREAD_GRAYSCALE)
                if t is None or m is None:
                    continue
                m = cv2.dilate(m, np.ones((13, 13), np.uint8))      # include the white outline ring
                f = WORK_DPI / TEMPLATE_DPI
                t = cv2.resize(t, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
                m = (cv2.resize(m, (t.shape[1], t.shape[0])) > 127).astype(np.uint8)
                self.templates.append((p.stem, _edges(cv2.cvtColor(t, cv2.COLOR_BGR2GRAY)), m))

    @property
    def available(self) -> bool:
        return bool(self.templates)

    def detect(self, card: np.ndarray, dpi: Optional[float] = None, exclude: tuple = ()) -> Optional[StampResult]:
        """card: the card image (cropped or with a margin). dpi: the scan DPI; without it the
        card is assumed to be the whole image width (2.5 in). exclude: template names to skip
        (leave-one-out evaluation)."""
        if not self.templates or card is None or card.size == 0:
            return None
        dpi = dpi or card.shape[1] / 2.5
        work = min(WORK_DPI, dpi)
        f = work / dpi
        g = cv2.cvtColor(cv2.resize(card, None, fx=f, fy=f, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        E = _edges(g)
        best, name, loc = -1.0, None, None
        k = work / WORK_DPI
        # cards are fed in the scan's orientation (upright or upside down); sideways layouts
        # (BREAK, LEGEND) are only searched when nothing was found upright
        for rots in ((None, cv2.ROTATE_180), (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE)):
            if best >= STAMP_PRESENT:
                break
            for tname, te, tm, rot, s in ((n, te, tm, r, s) for n, te, tm in self.templates if n not in exclude
                                          for r in rots for s in SCALES):
                if best >= EARLY_EXIT:
                    break
                EE = E if rot is None else cv2.rotate(E, rot)
                tt = cv2.resize(te, None, fx=s * k, fy=s * k)
                mm = cv2.resize(tm, (tt.shape[1], tt.shape[0]), interpolation=cv2.INTER_NEAREST)
                if tt.shape[0] >= EE.shape[0] or tt.shape[1] >= EE.shape[1] or mm.sum() < 50:
                    continue
                r = cv2.matchTemplate(EE, tt, cv2.TM_CCOEFF_NORMED, mask=mm)
                r[~np.isfinite(r)] = -1
                v = float(r.max())
                if v > best:
                    best, name = v, tname
                    _, _, _, (px, py) = cv2.minMaxLoc(r)
                    hh, ww = EE.shape[:2]
                    fb = [px / ww, py / hh, (px + tt.shape[1]) / ww, (py + tt.shape[0]) / hh]
                    if rot == cv2.ROTATE_180:
                        fb = [1 - fb[2], 1 - fb[3], 1 - fb[0], 1 - fb[1]]
                    elif rot == cv2.ROTATE_90_CLOCKWISE:        # rotated x = H - y, rotated y = x
                        fb = [fb[1], 1 - fb[2], fb[3], 1 - fb[0]]
                    elif rot == cv2.ROTATE_90_COUNTERCLOCKWISE:
                        fb = [1 - fb[3], fb[0], 1 - fb[1], fb[2]]
                    loc = [round(max(0.0, min(1.0, x)), 4) for x in fb]
        if best < EARLY_EXIT and "layout" not in exclude:
            # Logo size families the outline templates cannot match: the oversized gold Pikachu
            # silhouette (about 55% of card width, no white outline, glitter texture, attack text
            # across it) on 30th Celebration "Pikachu Rare" cards. Scale-normalised layout check.
            lay = logo_layout(card)
            if lay is not None and lay[0] > best:
                best, name, loc = lay[0], lay[1], lay[2]
        if name is None:      # searched, but no edges anywhere matched (e.g. a plain card): not found
            return StampResult(0.0, None, False, True)
        return StampResult(round(best, 3), name, best >= STAMP_PRESENT, best <= STAMP_ABSENT,
                           loc if best >= STAMP_PRESENT else None)


# ------------------------------------------------------------------ logo layout (any size)
# Geometry of the 30th Celebration logo, measured on the owner-confirmed yellow templates and
# normalised by d, the distance between the centres of the red "3" and "0": digit height
# 0.31 d, ear tips at (-0.93 d, -1.025 d) and (+0.92 d, -1.025 d) from the digits' midpoint,
# ear area about 0.09 d^2. The same layout holds at every printed size, so it detects the
# oversized silhouette (d about 0.25 card widths) and the standard logo (d about 0.10).
LAYOUT_EARS = ((-0.93, -1.025), (0.92, -1.025))
LAYOUT_TOL = 0.12          # ear centre within this many d of its expected place
LAYOUT_WIDTH = 500         # card width in pixels for the colour masks


def _components(mask: np.ndarray):
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    return lab, [(i, st[i], cen[i]) for i in range(1, n) if st[i][4] >= 12]


def _enclosed(lab: np.ndarray, i: int, st) -> int:
    """Background pixels enclosed by component i (the counter of a "0")."""
    x, y, w, h, _ = st
    m = cv2.copyMakeBorder((lab[y:y + h, x:x + w] == i).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    cv2.floodFill(m, None, (0, 0), 1)
    return int((m == 0).sum())


def logo_layout(card: np.ndarray) -> Optional[tuple]:
    """Red "3" (open) and "0" (closed) side by side, two dark ear tips of similar size at the
    expected places above them; searched upright and upside down. Returns (score, name, box)
    with score 0.66 (loose fit) to 0.96 (exact fit), or None. Calibration in
    IDENTIFICATION_ACCURACY.md (milestone 8): 0 detections on 2,976 random non-anniversary
    catalog images and 2,158 originals or same-name products of anniversary cards; every
    yellow-logo physical front and both oversized-logo Pikachu cards detected in both scans.
    Rainbow logos (striped ears, blue digits) are left to the outline templates."""
    if card is None or card.size == 0:
        return None
    W = LAYOUT_WIDTH
    c = cv2.resize(card, (W, max(1, int(round(W * card.shape[0] / card.shape[1])))), interpolation=cv2.INTER_AREA)
    best = None
    for rot in (None, cv2.ROTATE_180):
        cc = c if rot is None else cv2.rotate(c, rot)
        hsv = cv2.cvtColor(cc, cv2.COLOR_BGR2HSV)
        H, S, V = (hsv[..., k].astype(np.int32) for k in range(3))
        rl, red = _components(((H <= 10) | (H >= 170)) & (S > 100) & (V > 70))
        if len(red) < 2 or len(red) > 400:
            continue
        _, dark = _components(V < 70)
        for ia, sa, ca in red:
            for ib, sb, cb in red:
                d = cb[0] - ca[0]
                if not (0.06 * W <= d <= 0.45 * W) or abs(cb[1] - ca[1]) > 0.10 * d:
                    continue
                ha, hb = sa[3], sb[3]
                if not (0.22 * d <= ha <= 0.42 * d and 0.22 * d <= hb <= 0.42 * d and 0.75 <= ha / hb <= 1.33):
                    continue
                if not (0.12 * d <= sa[2] <= 0.32 * d and 0.12 * d <= sb[2] <= 0.32 * d):
                    continue
                if _enclosed(rl, ia, sa) > 0.15 * sa[4] or _enclosed(rl, ib, sb) < 0.15 * sb[4]:
                    continue        # left must be an open "3", right a closed "0"
                mx, my = (ca[0] + cb[0]) / 2, (ca[1] + cb[1]) / 2
                ears = []
                for ex, ey in LAYOUT_EARS:
                    px, py = mx + ex * d, my + ey * d
                    near = [(float(np.hypot(cd[0] - px, cd[1] - py) / d), sd) for _, sd, cd in dark
                            if 0.04 * d * d <= sd[4] <= 0.16 * d * d and 0.30 * d <= sd[3] <= 0.65 * d]
                    near = [x for x in near if x[0] <= LAYOUT_TOL]
                    ears.append(min(near, key=lambda x: x[0]) if near else None)
                if None in ears or not 0.6 <= ears[0][1][4] / ears[1][1][4] <= 1.6:
                    continue
                score = round(0.66 + 0.30 * (1 - (ears[0][0] + ears[1][0]) / 2 / LAYOUT_TOL), 3)
                if best is None or score > best[0]:
                    hh = cc.shape[0]
                    box = [(mx - 1.25 * d) / W, (my - 1.45 * d) / hh, (mx + 1.25 * d) / W, (my + 0.45 * d) / hh]
                    if rot == cv2.ROTATE_180:
                        box = [1 - box[2], 1 - box[3], 1 - box[0], 1 - box[1]]
                    name = "layout:oversized" if d >= 0.18 * W else "layout"
                    best = (score, name, [round(max(0.0, min(1.0, v)), 4) for v in box])
    return best


_default: Optional[StampDetector] = None


def default_detector() -> StampDetector:
    global _default
    if _default is None:
        _default = StampDetector()
    return _default
