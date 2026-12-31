"""Synthetic 600 DPI card scans with known printed border widths, for centering tests.

A card (63 x 88 mm, rounded corners) on the black scanner background, with a printed border of
a chosen style around an inner frame with some artwork, optionally rotated, unevenly lit,
blurred like a scanner and with sensor noise. The true border widths are exact by
construction (the inner frame is drawn with sub-pixel anti-aliasing via supersampling)."""

from __future__ import annotations

import cv2
import numpy as np

DPI = 600
PPM = DPI / 25.4
CARD_MM = (63.0, 88.0)
STYLES = ("yellow", "silver", "blue_back", "textured", "white_vintage")
# milestone 10 failure modes: an underexposed blue back and a dark grey full-art frame (both close
# to the black background), and a regular diamond pattern border aligned with the card
EXTRA_STYLES = ("dark_blue", "dark_grey", "diamond")


def _border_fill(style: str, h: int, w: int, rng) -> np.ndarray:
    if style == "yellow":
        img = np.full((h, w, 3), (40, 200, 240), np.uint8)
    elif style == "silver":
        img = np.full((h, w, 3), (200, 202, 205), np.uint8)
    elif style == "blue_back":
        img = np.full((h, w, 3), (90, 30, 25), np.uint8)
    elif style == "white_vintage":
        img = np.full((h, w, 3), (235, 238, 240), np.uint8)
    elif style == "dark_blue":
        img = np.full((h, w, 3), (50, 16, 12), np.uint8)
    elif style == "dark_grey":
        img = np.full((h, w, 3), (44, 44, 46), np.uint8)
    elif style == "diamond":
        yy, xx = np.mgrid[0:h, 0:w]
        cell = int(1.2 * PPM)
        a = ((xx + yy) // cell + (xx - yy + 10 * cell) // cell) % 2
        img = np.where(a[..., None] == 1, np.array((120, 150, 170), np.uint8), np.array((70, 90, 110), np.uint8)).astype(np.uint8)
    else:   # textured glitter: random grey-purple polygons, about 1 mm cells
        small = rng.integers(90, 200, size=(h // 24 + 2, w // 24 + 2, 3)).astype(np.uint8)
        img = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    return img


def make_card(widths_mm: dict, style: str = "yellow", angle_deg: float = 0.0, light: float = 0.0,
              noise: float = 3.0, blur: float = 0.8, art: bool = True, text_in_bottom: bool = False,
              full_art: bool = False, inner_color=(60, 120, 220), margin_mm: float = 6.0,
              seed: int = 0, copyright: str = "full", rule_line_mm: float = 0.0, sheen: float = 0.0,
              background: int = 8) -> np.ndarray:
    """widths_mm: left, right, top, bottom printed border widths. light: brightness change
    across the card (0.2 = 20% darker on one side)."""
    rng = np.random.default_rng(seed)
    ss = 4                                           # supersampling for exact sub-pixel edges
    cw, ch = int(round(CARD_MM[0] * PPM)), int(round(CARD_MM[1] * PPM))
    card = _border_fill(style, ch, cw, rng)
    if sheen:
        # foil sheen: brightness waves along the card that are not a straight-line trend
        yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
        wave = 1.0 + sheen * np.sin(2 * np.pi * xx / (17 * PPM)) * np.cos(2 * np.pi * yy / (23 * PPM))
        card = np.clip(card.astype(np.float32) * wave[..., None], 0, 255).astype(np.uint8)
    if not full_art:
        big = cv2.resize(card, (cw * ss, ch * ss), interpolation=cv2.INTER_NEAREST)
        l, r, t, b = (int(round(widths_mm[s] * PPM * ss)) for s in ("left", "right", "top", "bottom"))
        inner = np.zeros_like(big)
        inner[:] = inner_color
        if art:
            for _ in range(25):
                x0, y0 = rng.integers(0, cw * ss), rng.integers(0, ch * ss)
                cv2.rectangle(inner, (int(x0), int(y0)), (int(x0 + rng.integers(100, 1200)), int(y0 + rng.integers(100, 1200))),
                              tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
            # keep a 1 mm band of frame colour inside the border, like a printed frame
            band = int(PPM * ss)
            frame = np.zeros_like(big)
            frame[:] = inner_color
            m = np.zeros(big.shape[:2], np.uint8)
            m[t + band:ch * ss - b - band, l + band:cw * ss - r - band] = 1
            inner = np.where(m[..., None] == 1, inner, frame)
        big[t:ch * ss - b, l:cw * ss - r] = inner[t:ch * ss - b, l:cw * ss - r]
        if rule_line_mm:
            # a thin dark printed rule line on the inner side of the border (silver borders)
            lw = max(1, int(round(rule_line_mm * PPM * ss)))
            cv2.rectangle(big, (l, t), (cw * ss - r - 1, ch * ss - b - 1), (60, 60, 60), lw)
        card = cv2.resize(big, (cw, ch), interpolation=cv2.INTER_AREA)
    else:
        card[:] = inner_color
        for _ in range(40):
            x0, y0 = rng.integers(0, cw), rng.integers(0, ch)
            cv2.circle(card, (int(x0), int(y0)), int(rng.integers(20, 300)), tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
    if text_in_bottom:
        b_px = widths_mm["bottom"] * PPM
        y = int(ch - b_px / 2 + 8)
        if copyright == "middle":
            # modern fronts: the copyright line is centred and leaves both ends of the border clear
            cv2.putText(card, "(c)2026 Pokemon/Nintendo/GF", (int(cw * 0.33), y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (40, 40, 40), 2, cv2.LINE_AA)
        else:
            cv2.putText(card, "(c)2026 Pokemon / Nintendo / Creatures / GAME FREAK", (int(cw * 0.12), y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (40, 40, 40), 2, cv2.LINE_AA)
    # rounded corners on the black background
    m = int(margin_mm * PPM)
    H, W = ch + 2 * m, cw + 2 * m
    page = np.full((H, W, 3), (background,) * 3, np.uint8)
    mask = np.zeros((ch, cw), np.uint8)
    rad = int(3.2 * PPM)
    cv2.rectangle(mask, (rad, 0), (cw - rad, ch), 255, -1)
    cv2.rectangle(mask, (0, rad), (cw, ch - rad), 255, -1)
    for cx, cy in ((rad, rad), (cw - rad, rad), (rad, ch - rad), (cw - rad, ch - rad)):
        cv2.circle(mask, (cx, cy), rad, 255, -1)
    roi = page[m:m + ch, m:m + cw]
    roi[mask > 0] = card[mask > 0]
    if angle_deg:
        M = cv2.getRotationMatrix2D((W / 2, H / 2), angle_deg, 1.0)
        page = cv2.warpAffine(page, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=(background,) * 3)
    if light:
        ramp = np.linspace(1.0, 1.0 - light, W, dtype=np.float32)[None, :, None]
        page = np.clip(page.astype(np.float32) * ramp, 0, 255).astype(np.uint8)
    if blur:
        page = cv2.GaussianBlur(page, (0, 0), blur)
    if noise:
        page = np.clip(page.astype(np.float32) + rng.normal(0, noise, page.shape), 0, 255).astype(np.uint8)
    return page


def true_share(a: float, b: float) -> float:
    return 100 * a / (a + b)
