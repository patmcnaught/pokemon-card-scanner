"""
Basic Energy type from the card image (deterministic, no language model).

Every Basic Energy card, in every era, prints its type as a large black glyph in the centre
of the card (leaf, flame, drop, bolt, eye, fist, crescent, triangle, fairy star). OCR cannot
read that glyph in the title line ("Basic ⚡ Energy" comes out as "Basic • Energy",
"Basic 4 Energy", "Basic C Energy" or "Basic Energy"), so the title alone cannot say which
Energy a card is. This module classifies the central glyph by shape against reference glyphs
extracted the same way from catalog images of Basic Energy cards (all eras), so the type is
established by evidence independent of the OCR text and of the collector number.

It is only consulted for cards whose OCR title has the Basic Energy structure and for
candidates that are Basic Energy products; it never changes how other cards are read.

Method: the card is normalised to 400 x 558; in the central region the glyph is the largest
dark connected component near the centre (dark = below a threshold relative to the region's
median brightness, because scanned blacks are lighter than catalog blacks). The component is
squared and resized to 96 x 96 and compared with every reference glyph by intersection over
union, in both orientations (cards can be fed upside down). The type is reported only with a
clear score and a clear margin over the best other type; otherwise it is unknown.

References: an .npz built by scripts/build_energy_glyphs.py from catalog images (outside Git;
ENERGY_GLYPHS, default data/energy_glyphs.npz). Without references the classifier reports
"unavailable" and nothing is corroborated.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

ENERGY_TYPES = ("grass", "fire", "water", "lightning", "psychic", "fighting", "darkness", "metal", "fairy")
GLYPH = 96
MIN_SCORE = float(os.getenv("ENERGY_GLYPH_MIN", "0.70"))       # IoU with the best reference of the type
MIN_MARGIN = float(os.getenv("ENERGY_GLYPH_MARGIN", "0.10"))   # over the best reference of any other type
CONSISTENT_SCORE = float(os.getenv("ENERGY_GLYPH_CONSISTENT", "0.62"))  # every segmentation agrees
CONSISTENT_MIN_READS = 3

# A Basic Energy product name: "Basic Lightning Energy - 012 (30th Celebration)", "Lightning Energy",
# "Basic Fire Energy (Cosmos Holo)". Special Energy names ("R Energy", "Double Turbo Energy") do not match.
_PRODUCT = re.compile(r"(?i)^\s*(?:basic\s+)?(" + "|".join(ENERGY_TYPES) + r")\s+energy\b")


def energy_type_of(product_name: str, card_type: Optional[str] = None) -> Optional[str]:
    """The Energy type of a Basic Energy product, from the catalog's own name; None otherwise."""
    if card_type and "special" in card_type.lower():
        return None
    m = _PRODUCT.match(product_name or "")
    return m.group(1).lower() if m else None


@dataclass
class EnergyReading:
    type: Optional[str]                    # established type, or None
    score: float = 0.0                     # best IoU of that type
    margin: float = 0.0                    # gap to the best other type
    scores: dict = field(default_factory=dict)
    status: str = "unknown"                # classified | unknown | no_glyph | unavailable
    conflict: list = field(default_factory=list)   # disagreeing segmentations or card colour
    hue: Optional[float] = None
    consistent: bool = False               # accepted by the all-segmentations-agree rule

    def describe(self) -> str:
        if self.status == "classified":
            return f"Energy symbol classified {self.type} (glyph match {self.score:.2f}, margin {self.margin:.2f})"
        if self.status == "unavailable":
            return "Energy symbol check unavailable (no reference glyphs)"
        if self.status == "no_glyph":
            return "Energy symbol not found on the card"
        if self.conflict:
            return "Energy symbol not established (conflicting evidence: " + " vs ".join(map(str, self.conflict)) + ")"
        top = sorted(self.scores.items(), key=lambda kv: -kv[1])[:2]
        return "Energy symbol not established (" + ", ".join(f"{k} {v:.2f}" for k, v in top) + ")"


LEVELS = (0.6, 0.7, 0.8)      # dark = below this fraction of the region's median brightness


def glyph_masks(card: np.ndarray) -> list[np.ndarray]:
    """The central glyph segmented at each darkness level (a shaded glyph, such as the 30th
    Celebration bolt, is dark at the top and lighter at the bottom)."""
    if card is None or card.size == 0:
        return []
    c = cv2.resize(card, (400, 558), interpolation=cv2.INTER_AREA)
    reg = c[int(558 * .22):int(558 * .80), int(400 * .12):int(400 * .88)]
    v = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)[..., 2]
    med = float(np.median(v))
    out = []
    for lv in LEVELS:
        thr = min(110.0, 0.6 * med) if lv == LEVELS[0] else lv * med
        g = _component((v < thr).astype(np.uint8))
        if g is not None:
            out.append(g)
    # local contrast: a glyph lighter at one end than the background is at the other
    L = cv2.cvtColor(reg, cv2.COLOR_BGR2LAB)[..., 0]
    ad = cv2.adaptiveThreshold(L, 1, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 151, 20)
    g = _component(cv2.morphologyEx(ad, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)))
    if g is not None:
        out.append(g)
    return out


def glyph_mask(card: np.ndarray) -> Optional[np.ndarray]:
    """The glyph at the first level (used to build references from catalog images)."""
    m = glyph_masks(card)
    return m[0] if m else None


def _component(dark: np.ndarray) -> Optional[np.ndarray]:
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(dark)
    rh, rw = dark.shape
    best = None
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        if a < 0.01 * rh * rw or a < 0.18 * bw * bh:     # specks; thin rings (a bubble outline)
            continue
        d = np.hypot(cen[i][0] - rw / 2, cen[i][1] - rh / 2) / rw
        s = a * (1 - min(d, 0.9))
        if best is None or s > best[0]:
            best = (s, i)
    if best is None:
        return None
    i = best[1]
    x, y, bw, bh, _ = st[i]
    m = (lab[y:y + bh, x:x + bw] == i).astype(np.uint8) * 255
    s = max(bw, bh)
    pad = np.zeros((s, s), np.uint8)
    pad[(s - bh) // 2:(s - bh) // 2 + bh, (s - bw) // 2:(s - bw) // 2 + bw] = m
    return cv2.resize(pad, (GLYPH, GLYPH), interpolation=cv2.INTER_AREA) > 127


# Card colour compatible with each type (OpenCV hue 0..180, wide on purpose): a conflict check,
# never evidence on its own. "neutral" = too few saturated pixels to have a colour.
HUES = {"grass": [(28, 95)], "fire": [(0, 22), (160, 180)], "water": [(78, 135)],
        "lightning": [(8, 52)], "psychic": [(115, 172)], "fighting": [(0, 32), (160, 180)],
        "darkness": [(60, 140)], "metal": [], "fairy": [(135, 180), (0, 8)]}
NEUTRAL_OK = {"darkness", "metal"}


def card_hue(card: np.ndarray) -> Optional[float]:
    """Dominant hue of the saturated pixels of the card body (None: no dominant colour)."""
    c = cv2.resize(card, (200, 279), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(c[int(279 * .15):int(279 * .9), int(200 * .08):int(200 * .92)], cv2.COLOR_BGR2HSV)
    sat = (hsv[..., 1] > 80) & (hsv[..., 2] > 60)
    if sat.mean() < 0.15:
        return None
    hist = np.bincount(hsv[..., 0][sat].ravel() // 4, minlength=45).astype(float)
    hist = hist + np.roll(hist, 1) + np.roll(hist, -1)      # hue is circular
    return float(np.argmax(hist) * 4 + 2)


def hue_compatible(energy: str, hue: Optional[float]) -> bool:
    if hue is None:
        return energy in NEUTRAL_OK
    if energy == "metal":
        return True       # silver cards pick up any tint from the holo
    return any(lo <= hue <= hi for lo, hi in HUES.get(energy, []))


def _iou(a: np.ndarray, refs: np.ndarray) -> np.ndarray:
    inter = np.logical_and(refs, a).sum(axis=(1, 2))
    union = np.logical_or(refs, a).sum(axis=(1, 2))
    return inter / np.maximum(union, 1)


class EnergySymbolClassifier:
    def __init__(self, path: Optional[Path] = None):
        p = Path(path or os.getenv("ENERGY_GLYPHS", str(Path(__file__).resolve().parents[2] / "data" / "energy_glyphs.npz")))
        self.masks = np.zeros((0, GLYPH, GLYPH), bool)
        self.types: list[str] = []
        self.ids: list[int] = []
        if p.exists():
            z = np.load(p)
            self.masks = z["masks"].astype(bool)
            self.types = [str(t) for t in z["types"]]
            self.ids = [int(i) for i in z["ids"]] if "ids" in z else [0] * len(self.types)

    @property
    def available(self) -> bool:
        return len(self.types) > 0

    def classify_mask(self, g: Optional[np.ndarray], exclude_ids: tuple = ()) -> EnergyReading:
        if not self.available:
            return EnergyReading(None, status="unavailable")
        if g is None:
            return EnergyReading(None, status="no_glyph")
        keep = np.array([i not in exclude_ids for i in self.ids])
        refs, types = self.masks[keep], [t for t, k in zip(self.types, keep) if k]
        iou = np.maximum(_iou(g, refs), _iou(np.rot90(g, 2), refs))
        scores: dict[str, float] = {}
        for t, s in zip(types, iou):
            scores[t] = max(scores.get(t, 0.0), float(s))
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        best_t, best = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        r = EnergyReading(None, round(best, 3), round(best - second, 3), {k: round(v, 3) for k, v in scores.items()})
        if best >= MIN_SCORE and best - second >= MIN_MARGIN:
            r.type, r.status = best_t, "classified"
        return r

    def classify(self, card: np.ndarray, exclude_ids: tuple = ()) -> EnergyReading:
        """Each darkness level is classified; the type is established only when every level
        that classifies agrees (two levels naming different types: unknown)."""
        if not self.available:
            return EnergyReading(None, status="unavailable")
        masks = glyph_masks(card)
        if not masks:
            return EnergyReading(None, status="no_glyph")
        reads = [self.classify_mask(g, exclude_ids) for g in masks]
        named = {r.type for r in reads if r.type}
        if len(named) > 1:
            best = max(reads, key=lambda r: r.score)
            return EnergyReading(None, best.score, 0.0, best.scores, "unknown", sorted(named))
        r = max(reads, key=lambda r: (r.type is not None, r.score))
        if r.type is None and len(reads) >= CONSISTENT_MIN_READS:
            # A shaded glyph (the 30th Celebration bolt) is only partly segmented at any one
            # level, so no single mask reaches MIN_SCORE. Every segmentation ranking the same
            # type first, with a clear margin, is accepted at a slightly lower score.
            tops = {max(x.scores, key=x.scores.get) for x in reads if x.scores}
            if len(tops) == 1 and r.score >= CONSISTENT_SCORE and r.margin >= MIN_MARGIN:
                r.type, r.status = tops.pop(), "classified"
                r.consistent = True
        if r.type:
            hue = card_hue(card)
            r.hue = hue
            if not hue_compatible(r.type, hue):
                # e.g. a dark leaf on a dark green disc segments like a drop: colour says grass
                r.conflict, r.type, r.status = [r.type, f"card colour hue {hue}"], None, "unknown"
        return r


_default: Optional[EnergySymbolClassifier] = None


def default_classifier() -> EnergySymbolClassifier:
    global _default
    if _default is None:
        _default = EnergySymbolClassifier()
    return _default
