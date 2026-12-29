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
        if name is None:      # searched, but no edges anywhere matched (e.g. a plain card): not found
            return StampResult(0.0, None, False, True)
        return StampResult(round(best, 3), name, best >= STAMP_PRESENT, best <= STAMP_ABSENT,
                           loc if best >= STAMP_PRESENT else None)


_default: Optional[StampDetector] = None


def default_detector() -> StampDetector:
    global _default
    if _default is None:
        _default = StampDetector()
    return _default
