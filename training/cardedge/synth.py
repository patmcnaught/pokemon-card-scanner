"""
Procedural synthetic card sides with exact ground truth (CARDEDGE_DESIGN.md section 5, M12 brief
section 8.2). Deterministic from (split, index): spec() samples every parameter, render() draws the
side at 600 DPI on a scanner background and returns the truth before rasterisation.

No outside images, catalog art, scans, measurements or pretrained weights are used: every colour,
texture, font choice and text string is procedural.

Frames
- Card frame: millimetres, origin at the nominal top-left corner of the cut, x right, y down.
- Scan frame: pixels of the rendered page, pixel-edge convention (pixel k covers [k, k + 1)).
  P = A p + t with A = ppm * R(scanner rotation): a similarity, so truth lines map exactly.
- Texture frame: card-frame artwork at 600 DPI, pixel-edge coordinates (x_mm - ORIGIN) * ppm.

Edges are drawn analytically: every pixel's coverage of the cut shape and of the printed inner
frame comes from its signed distance to the true lines (a one-pixel box filter), so the 50%
level of each rendered edge lies exactly on the true line. Textures are warped with the same
affine. The blue back's inner edge is a soft ramp whose 50% point is the truth (centering-v2's
convention, decision 3).
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

import cv2
import numpy as np

from app.services.cardedge import geom

GEN_VERSION = "cardedge-synth-1"
DPI = 600
PPM = DPI / 25.4
ORIGIN = -0.3                                  # texture origin in card mm (a small pad around the cut)

SPLIT_BASE = {"train": 0, "val": 10**9, "test": 2 * 10**9, "stress": 3 * 10**9, "ood": 4 * 10**9,
              "overfit": 5 * 10**9}
ASSET_POOL = {"train": "train", "overfit": "train", "val": "val", "test": "test", "stress": "test", "ood": "test"}

# family -> share of the training stream (weighted towards the primary objective: modern fronts)
FAMILIES = {
    "modern_silver": 0.26, "modern_yellow": 0.13, "vintage_yellow": 0.09, "energy": 0.09, "textured": 0.08,
    "back": 0.15, "white_border": 0.05, "gold_metallic": 0.05, "full_art": 0.05, "dark_border": 0.05,
}
OOD_FAMILIES = ("ood_colour_halftone",)
FRONT_TEXT = {"modern_silver", "modern_yellow", "vintage_yellow", "energy", "textured", "white_border",
              "gold_metallic", "dark_border"}

MIN_WIDTH_MM = 0.30            # a valid printed border is at least this wide along the whole edge
CLIP_WIDTH_MM = 0.15           # narrower than this at a column: the printed border is clipped there
MAX_DEPTH_MM = 8.6             # deepest inner edge the 10.24 mm strip can show with context beyond it


# ------------------------------------------------------------------ assets and their split

def _h(*parts) -> int:
    return int.from_bytes(hashlib.sha256("/".join(map(str, parts)).encode()).digest()[:8], "little")


def asset_pool(family: str, kind: str, n: int, pool: str) -> list[int]:
    """Asset ids of one kind for one family and pool: a fixed per-family permutation split 70/15/15
    (CARDEDGE_DESIGN section 5). Kinds with fewer than 7 assets are not split (procedural
    variation instead)."""
    if n < 7:
        return list(range(n))
    perm = np.random.default_rng(_h("assets", family, kind)).permutation(n)
    a, b = int(round(0.70 * n)), int(round(0.85 * n))
    return sorted(int(i) for i in {"train": perm[:a], "val": perm[a:b], "test": perm[b:]}[pool])


N_PALETTES, N_FONTS, N_TEXTURE_SEEDS, N_WORDS = 20, 16, 10000, 60
SYLLABLES = ["ka", "to", "mi", "ra", "su", "ne", "ho", "ri", "ya", "ku", "shi", "na", "ta", "mo", "ze", "ji",
             "ba", "ro", "fu", "ke", "no", "sa", "yu", "me", "do", "hi", "gu", "wa", "po", "ni"]


def word(i: int) -> str:
    r = np.random.default_rng(_h("word", i))
    return "".join(SYLLABLES[j] for j in r.integers(0, len(SYLLABLES), r.integers(2, 4))).capitalize()


# ------------------------------------------------------------------ specification

def _rng(split: str, index: int) -> np.random.Generator:
    if not 0 <= index < 10**9:
        raise ValueError("index out of range")
    return np.random.default_rng([SPLIT_BASE[split] + index, _h(GEN_VERSION) & 0xFFFFFFFF])


def spec(split: str, index: int, family: str | None = None, **force) -> dict:
    """Every random choice of one card side. force overrides any top-level key after sampling
    (used by stress sets, for example tilt_deg or family)."""
    r = _rng(split, index)
    pool = ASSET_POOL[split]
    if family is None:
        fams, p = zip(*FAMILIES.items())
        family = fams[int(r.choice(len(fams), p=np.array(p) / sum(p)))]
    ood = family in OOD_FAMILIES
    side = "back" if family == "back" else "front"
    s = {"gen": GEN_VERSION, "split": split, "index": index, "family": family, "side": side, "pool": pool}
    s["card_w"], s["card_h"] = float(r.uniform(62.85, 63.15)), float(r.uniform(87.85, 88.15))
    s["radius"] = float(r.uniform(2.9, 3.5))
    s["negative"] = None
    u = r.random()
    if family != "full_art" and u < 0.03:
        s["negative"] = "miscut"
    elif u < 0.04:
        s["negative"] = "image_clip"
    skew_sd = 0.25 if s["negative"] == "miscut" else 0.02
    s["cut_skew"] = [float(np.clip(r.normal(0, skew_sd), -3 * skew_sd, 3 * skew_sd)) for _ in range(4)]
    # border totals per axis, first share
    thick = r.random()
    if family == "vintage_yellow":
        lo, hi = 5.5, 10.5
    elif family == "back":
        lo, hi = 4.5, 8.5
    else:
        lo, hi = 3.6, 9.0
    s["border_class"] = "normal"
    if thick < 0.10:
        lo, hi, s["border_class"] = 2.0, 3.6, "thin"
    elif thick < 0.18:
        lo, hi, s["border_class"] = 9.0, 11.0, "thick"
    s["totals"] = [float(r.uniform(lo, hi)), float(r.uniform(lo, hi))]
    wide = r.random() < 0.10
    s["shares"] = [float(r.uniform(0.2, 0.8) if wide else r.uniform(0.3, 0.7)) for _ in range(2)]
    if s["negative"] == "miscut":
        ax = int(r.integers(0, 2))
        # the opposite border takes the whole total: keep it inside the strip window
        T = s["totals"][ax] = float(r.uniform(3.6, 8.0))
        thin = float(r.uniform(-0.6, 0.35))          # the clipped border's width at its centre
        sh = thin / T
        s["shares"][ax] = sh if r.random() < 0.5 else 1 - sh
        s["miscut_axis"] = ax
    big = r.random() < 0.10
    s["tilt_deg"] = float(r.uniform(-1.0, 1.0) if big else r.uniform(-0.5, 0.5))
    s["edge_skew_deg"] = [float(r.uniform(-0.1, 0.1)) for _ in range(4)]
    s["inner_radius"] = float(r.uniform(0.0, 1.5))
    s["scan_rot_deg"] = float(r.uniform(-2.5, 2.5))
    s["margin_mm"] = float(r.uniform(3.5, 8.0))
    s["bg_level"] = float(r.uniform(0, 14))
    # scanner and illumination
    s["light"] = float(r.uniform(0, 0.3)); s["light_dir"] = float(r.uniform(0, 2 * math.pi))
    s["light_wave"] = float(r.uniform(0, 0.05))
    s["gain"] = float(r.uniform(0.85, 1.15)); s["gamma"] = float(r.uniform(0.85, 1.2))
    s["blur_px"] = float(r.uniform(0.5, 1.3) if not ood else r.uniform(1.2, 1.8))
    s["noise"] = float(r.uniform(1.0, 5.0) if not ood else r.uniform(4.0, 7.0))
    s["jpeg"] = int(r.integers(70, 96)) if r.random() < 0.3 else 0
    s["dust"] = int(r.poisson(r.uniform(0, 30)))
    s["streaks"] = int(r.poisson(0.7))
    s["whitening"] = [float(r.uniform(0.05, 0.3)), float(r.uniform(0.3, 0.9))] if r.random() < 0.25 else None
    # assets
    s["palette"] = int(r.choice(asset_pool(family, "palette", N_PALETTES, pool)))
    s["font"] = int(r.choice(asset_pool(family, "font", N_FONTS, pool)))
    s["tex_seed"] = int(r.choice(asset_pool(family, "texture", N_TEXTURE_SEEDS, pool)))
    words = asset_pool(family, "word", N_WORDS, pool)
    s["words"] = [int(w) for w in r.choice(words, 6)]
    # features
    front_text = family in FRONT_TEXT or ood
    s["copyright"] = bool(front_text and r.random() < 0.85)
    s["copyright_pos"] = str(r.choice(["middle", "left", "full"], p=[0.6, 0.25, 0.15]))
    s["illustrator"] = bool(front_text and r.random() < 0.7)
    s["number"] = bool(front_text and r.random() < 0.7)
    s["set_symbol"] = bool(front_text and r.random() < 0.6)
    s["name_bar"] = side == "front" and family != "full_art" and r.random() < 0.8
    s["energy_banner"] = family == "energy"
    s["deco_frame"] = family not in ("full_art",) and r.random() < 0.30
    s["intrude"] = family not in ("full_art",) and r.random() < 0.12
    s["holo"] = r.random() < (0.6 if family == "textured" else 0.2)
    s["rule_line"] = family == "modern_silver" and r.random() < 0.3
    s["text_scale"] = float(r.uniform(0.35, 0.65))
    s["art_seed"] = int(r.integers(0, 2**31))
    s["rest_seed"] = int(r.integers(0, 2**31))
    s.update(force)
    # a forced negative changes the border geometry; a separate generator keeps every other
    # draw of the default stream unchanged
    fr = np.random.default_rng([SPLIT_BASE[split] + index, 11])
    if s["negative"] == "miscut" and "miscut_axis" not in force and "miscut_axis" not in s:
        ax = int(fr.integers(0, 2))
        T = s["totals"][ax] = float(fr.uniform(3.6, 8.0))
        sh = float(fr.uniform(-0.6, 0.35)) / T
        s["shares"][ax] = sh if fr.random() < 0.5 else 1 - sh
        s["miscut_axis"] = ax
        s["cut_skew"] = [float(np.clip(fr.normal(0, 0.25), -0.75, 0.75)) for _ in range(4)]
    elif s["negative"] != "miscut" and "miscut_axis" in s and "shares" not in force:
        s.pop("miscut_axis")
        s["shares"] = [float(fr.uniform(0.3, 0.7)) for _ in range(2)]
        s["cut_skew"] = [float(np.clip(fr.normal(0, 0.02), -0.06, 0.06)) for _ in range(4)]
    return s


# ------------------------------------------------------------------ geometry from a spec

def card_lines(s: dict) -> tuple[dict, dict]:
    """(outer, inner) true lines in card mm; inner values are None on borderless sides."""
    W, H = s["card_w"], s["card_h"]
    nominal = {"left": geom.line((0, 0), (0, 1)), "right": geom.line((W, 0), (0, 1)),
               "top": geom.line((0, 0), (1, 0)), "bottom": geom.line((0, H), (1, 0))}
    mids = {"left": (0, H / 2), "right": (W, H / 2), "top": (W / 2, 0), "bottom": (W / 2, H)}
    outer = {}
    for k, side in enumerate(geom.SIDES):
        p, d = nominal[side]
        outer[side] = geom.orient(geom.rotate((np.array(mids[side], float), d), s["cut_skew"][k], mids[side]), side)
    if s["family"] == "full_art":
        return outer, {side: None for side in geom.SIDES}
    (Tx, Ty), (sx, sy) = s["totals"], s["shares"]
    bl, br, bt, bb = sx * Tx, (1 - sx) * Tx, sy * Ty, (1 - sy) * Ty
    x0, x1, y0, y1 = bl, W - br, bt, H - bb
    centre = ((x0 + x1) / 2, (y0 + y1) / 2)
    inner = {}
    base = {"left": ((x0, (y0 + y1) / 2), (0, 1)), "right": ((x1, (y0 + y1) / 2), (0, 1)),
            "top": (((x0 + x1) / 2, y0), (1, 0)), "bottom": (((x0 + x1) / 2, y1), (1, 0))}
    for k, side in enumerate(geom.SIDES):
        p, d = base[side]
        ln = geom.rotate(geom.line(p, d), s["tilt_deg"], centre)
        ln = geom.rotate(ln, s["edge_skew_deg"][k], ln[0])
        inner[side] = geom.orient(ln, side)
    return outer, inner


def edge_states(outer: dict, inner: dict) -> tuple[dict, dict]:
    """Per edge: "absent" (borderless), "clipped" (the printed border runs into the cut along part
    of the edge: a miscut), "valid", or "invalid" (geometry the strip cannot represent: an inner
    edge deeper than MAX_DEPTH_MM). Widths are checked along the whole edge between the corners.
    Returns (states, {side: (min width, max width)})."""
    c = geom.corners(outer)
    states, ext = {}, {}
    for side in geom.SIDES:
        if inner[side] is None:
            states[side] = "absent"
            continue
        L = geom.edge_length(c[side])
        w = geom.width_at(outer[side], inner[side], c[side][0], np.linspace(0, L, 45), side)
        ext[side] = (float(w.min()), float(w.max()))
        if w.max() > MAX_DEPTH_MM:
            states[side] = "invalid"
        elif w.min() < MIN_WIDTH_MM:
            states[side] = "clipped"
        else:
            states[side] = "valid"
    return states, ext


def resolve(s: dict, max_tries: int = 50) -> dict:
    """Resample the border geometry until it is physically valid for the side's intent: a normal
    side needs every edge valid; a miscut needs its axis clipped (and the other valid); no side
    may have an invalid edge. Each rejection is counted by reason in s["rejected"], so nothing
    is silently assigned."""
    r = np.random.default_rng([SPLIT_BASE[s["split"]] + s["index"], 7])
    rej = {}
    for _ in range(max_tries):
        outer, inner = card_lines(s)
        st, ext = edge_states(outer, inner)
        if s["family"] == "full_art":
            ok, why = True, None
        elif "invalid" in st.values():
            ok, why = False, "inner edge outside the strip window"
        elif s["negative"] == "miscut":
            ax = ("left", "right") if s["miscut_axis"] == 0 else ("top", "bottom")
            other = [k for k in geom.SIDES if k not in ax]
            ok = any(st[k] == "clipped" for k in ax) and all(st[k] == "valid" for k in other)
            why = None if ok else "miscut without a clipped edge"
        else:
            ok = all(v == "valid" for v in st.values())
            why = None if ok else "printed border crosses the cut"
        if ok:
            s["rejected"] = rej
            s["edge_states"] = st
            return s
        rej[why] = rej.get(why, 0) + 1
        # resample the geometry that caused it: totals, shares, tilt and skews
        lo, hi = (2.0, 3.6) if s["border_class"] == "thin" else (9.0, 11.0) if s["border_class"] == "thick" else \
            ((5.5, 10.5) if s["family"] == "vintage_yellow" else (4.5, 8.5) if s["family"] == "back" else (3.6, 9.0))
        s["totals"] = [float(r.uniform(lo, hi)), float(r.uniform(lo, hi))]
        s["shares"] = [float(r.uniform(0.3, 0.7)) for _ in range(2)]
        if s["negative"] == "miscut":
            T = s["totals"][s["miscut_axis"]] = float(r.uniform(3.6, 8.0))
            sh = float(r.uniform(-0.6, 0.35)) / T
            s["shares"][s["miscut_axis"]] = sh if r.random() < 0.5 else 1 - sh
        s["tilt_deg"] = float(r.uniform(-0.5, 0.5))
        s["edge_skew_deg"] = [float(r.uniform(-0.1, 0.1)) for _ in range(4)]
    raise RuntimeError(f"no valid geometry for {s['split']}/{s['index']}: {rej}")


def expected(s: dict) -> dict:
    """The correct outcome per axis: "measure", or "abstain" with the reason."""
    st = s["edge_states"]
    out = {}
    for ax, (a, b) in geom.AXES.items():
        if s["negative"] == "image_clip":
            out[ax] = "abstain: card clipped by the image edge"
        elif "absent" in (st[a], st[b]):
            out[ax] = "abstain: borderless"
        elif "clipped" in (st[a], st[b]):
            out[ax] = "abstain: printed border clipped by the cut (miscut)"
        else:
            out[ax] = "measure"
    return out


# ------------------------------------------------------------------ drawing helpers

@dataclass
class Canvas:
    w: int
    h: int

    def px(self, p_mm) -> np.ndarray:
        """card mm -> texture pixel-centre coordinates (cv2 drawing convention)."""
        return (np.asarray(p_mm, float) - ORIGIN) * PPM - 0.5

    def pts(self, pts_mm) -> np.ndarray:
        return np.round(self.px(pts_mm) * 16).astype(np.int32)        # shift=4 sub-pixel drawing


def _palette(family: str, pid: int) -> dict:
    """Colours (BGR) of one palette asset: a family base with a per-asset variation."""
    r = np.random.default_rng(_h("palette", family, pid))
    j = lambda c, a: tuple(float(np.clip(v + r.uniform(-a, a), 0, 255)) for v in c)  # noqa: E731
    base = {
        "modern_silver": (205, 203, 198), "modern_yellow": (40, 205, 245), "vintage_yellow": (30, 200, 240),
        "energy": (45, 195, 240), "textured": (150, 130, 170), "back": (120, 45, 30), "white_border": (238, 240, 242),
        "gold_metallic": (60, 170, 215), "full_art": (128, 128, 128), "dark_border": (38, 36, 40),
        "ood_colour_halftone": (60, 60, 190),
    }[family]
    if family == "ood_colour_halftone":
        base = [(60, 60, 190), (70, 160, 60), (160, 60, 140)][pid % 3]
    frame_cols = [(90, 160, 90), (70, 80, 200), (200, 120, 60), (150, 150, 150), (60, 170, 220), (150, 90, 160),
                  (40, 40, 40), (210, 210, 210)]
    return {"border": j(base, 18), "band": j(frame_cols[int(r.integers(0, len(frame_cols)))], 25),
            "dark_band": j((45, 45, 50), 20), "text": (30, 30, 30) if np.mean(base) > 90 else (230, 230, 230),
            "art": [j(tuple(r.uniform(0, 255, 3)), 0) for _ in range(6)]}


def _noise_field(r, h, w, cell: float, amp: float) -> np.ndarray:
    gh, gw = max(2, int(h / cell) + 2), max(2, int(w / cell) + 2)
    small = r.normal(0, amp, (gh, gw)).astype(np.float32)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)


def _border_texture(s: dict, pal: dict, cv: Canvas, r) -> np.ndarray:
    h, w = cv.h, cv.w
    img = np.empty((h, w, 3), np.float32)
    img[:] = pal["border"]
    fam = s["family"]
    yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    xx = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    if fam in ("modern_silver", "gold_metallic"):
        a = r.uniform(0.03, 0.10)
        sheen = 1 + a * np.sin(2 * np.pi * (xx * r.uniform(0.5, 2) + yy * r.uniform(0.5, 2)) + r.uniform(0, 6))
        img *= sheen[..., None]
        img += _noise_field(r, h, w, r.uniform(30, 120), r.uniform(1, 5))[..., None]
    elif fam in ("textured", "ood_colour_halftone"):
        if fam == "textured":
            cell = int(r.uniform(6, 24))
            small = r.uniform(-45, 45, (h // cell + 2, w // cell + 2, 3)).astype(np.float32)
            img += cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)[:h, :w]
            sparkle = (r.random((h, w)) < 0.004).astype(np.float32)
            img += 90 * cv2.GaussianBlur(sparkle, (0, 0), 1.2)[..., None]
        else:   # halftone dots (OOD only)
            per = r.uniform(8, 16)
            yv, xv = np.mgrid[0:h, 0:w].astype(np.float32)
            dots = ((np.sin(xv * 2 * np.pi / per) * np.sin(yv * 2 * np.pi / per)) > 0.3).astype(np.float32)
            img -= 40 * dots[..., None]
    elif fam == "back":
        img += _noise_field(r, h, w, r.uniform(40, 200), r.uniform(2, 8))[..., None]
    else:
        img += _noise_field(r, h, w, r.uniform(20, 100), r.uniform(0.5, 3))[..., None]
    if s["holo"] and fam == "textured":
        hue = (np.sin(2 * np.pi * (xx * 3 + yy * 2)) * 0.5 + 0.5)
        img += 25 * np.stack([hue, 1 - hue, np.sin(hue * 6) * 0.5 + 0.5], -1)
    return img


def _art_texture(s: dict, pal: dict, cv: Canvas, r, inner_quad: np.ndarray) -> np.ndarray:
    """Artwork inside the printed frame: a frame band (the silver dark band or a coloured type
    band), procedural art, a name bar, an energy banner, a decorative internal frame."""
    h, w = cv.h, cv.w
    art = np.empty((h, w, 3), np.float32)
    c0, c1 = np.array(pal["art"][0]), np.array(pal["art"][1])
    g = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    art[:] = c0 * (1 - g) + c1 * g
    art += _noise_field(r, h, w, r.uniform(15, 80), r.uniform(5, 25))[..., None]
    for _ in range(int(r.integers(8, 30))):
        col = tuple(float(v) for v in r.uniform(0, 255, 3))
        ctr = (float(r.uniform(0, w)), float(r.uniform(0, h)))
        if r.random() < 0.5:
            cv2.circle(art, (int(ctr[0]), int(ctr[1])), int(r.uniform(20, 300)), col, -1, cv2.LINE_AA)
        else:
            pts = np.array([[ctr[0] + r.uniform(-300, 300), ctr[1] + r.uniform(-300, 300)] for _ in range(int(r.integers(3, 7)))],
                           np.int32)
            cv2.fillPoly(art, [pts], col, cv2.LINE_AA)
    if s["holo"]:
        yv = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        xv = np.linspace(0, 1, w, dtype=np.float32)[None, :]
        f = r.uniform(4, 12)
        hue = np.sin(2 * np.pi * f * (xv + 0.7 * yv)) * 0.5 + 0.5
        art = art * 0.7 + 0.3 * 255 * np.stack([hue, np.roll(hue, w // 3, 1), 1 - hue], -1)
    # frame band just inside the printed edge (the second candidate edge)
    fam = s["family"]
    band_col = pal["dark_band"] if fam in ("modern_silver", "back") else pal["band"]
    band_mm = float(r.uniform(0.2, 1.2) if fam == "modern_silver" else r.uniform(0.5, 2.5))
    if fam == "back":
        band_col = tuple(v * 0.8 for v in pal["border"])
        band_mm = float(r.uniform(0.3, 1.5))
    q_in = _inset(inner_quad, band_mm)
    mask = np.zeros((h, w), np.uint8)
    cv2.fillPoly(mask, [cv.pts(inner_quad)], 255, cv2.LINE_AA, shift=4)
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [cv.pts(q_in)], 255, cv2.LINE_AA, shift=4)
    band_alpha = ((mask.astype(np.float32) - inside) / 255.0).clip(0, 1)
    if fam == "full_art":
        band_alpha[:] = 0.0                       # art runs to the cut: no frame band
    if fam == "back":
        # swirl design: concentric ellipses in the back's blues
        yv, xv = np.mgrid[0:h, 0:w].astype(np.float32)
        cx, cy = w * r.uniform(0.3, 0.7), h * r.uniform(0.3, 0.7)
        rr = np.sqrt(((xv - cx) / w) ** 2 * 2 + ((yv - cy) / h) ** 2)
        sw = np.sin(rr * r.uniform(20, 40) + np.arctan2(yv - cy, xv - cx) * 2) * 0.5 + 0.5
        base = np.array(pal["border"], np.float32)
        art = base * (0.6 + 0.6 * sw[..., None])
    art = art * (1 - band_alpha[..., None]) + np.array(band_col, np.float32) * band_alpha[..., None]
    if s["rule_line"]:
        cv2.polylines(art, [cv.pts(_inset(inner_quad, 0.0))], True, (60, 60, 60),
                      max(1, int(r.uniform(0.08, 0.25) * PPM)), cv2.LINE_AA, shift=4)
    # name bar and HP near the top, text box near the bottom (asymmetric layout)
    top, bot = inner_quad[0][1], inner_quad[2][1]
    x0, x1 = inner_quad[0][0], inner_quad[1][0]
    if s["name_bar"]:
        y = top + band_mm + r.uniform(0.2, 2.0)
        bar = np.array([[x0 + band_mm, y], [x1 - band_mm, y], [x1 - band_mm, y + r.uniform(3, 6)], [x0 + band_mm, y + 4.5]])
        cv2.fillPoly(art, [cv.pts(bar)], tuple(float(v) for v in r.uniform(150, 250, 3)), cv2.LINE_AA, shift=4)
        _text(art, word(s["words"][0]).upper(), cv.px((x0 + 3, y + 3.5)), s, r, (20, 20, 20), 0.9)
    if s["energy_banner"]:
        y = top + r.uniform(0.3, 2.5)
        ban = np.array([[x0 - 0.2, y], [x1 + 0.2, y], [x1 + 0.2, y + r.uniform(2.5, 5)], [x0 - 0.2, y + 4]])
        col = tuple(float(v) for v in (r.uniform(200, 255), r.uniform(200, 255), r.uniform(200, 255)))
        cv2.fillPoly(art, [cv.pts(ban)], col, cv2.LINE_AA, shift=4)
        _text(art, "BASIC " + word(s["words"][1]).upper(), cv.px((x0 + 8, y + 3.2)), s, r, (30, 30, 30), 1.0)
    if s["name_bar"] or s["family"] in ("modern_yellow", "modern_silver", "vintage_yellow"):
        yb = bot - r.uniform(12, 25)
        box = np.array([[x0 + band_mm + 0.5, yb], [x1 - band_mm - 0.5, yb], [x1 - band_mm - 0.5, bot - band_mm - 0.5],
                        [x0 + band_mm + 0.5, bot - band_mm - 0.5]])
        cv2.fillPoly(art, [cv.pts(box)], tuple(float(v) for v in r.uniform(180, 245, 3)), cv2.LINE_AA, shift=4)
        for k in range(int(r.integers(1, 4))):
            _text(art, " ".join(word(x) for x in s["words"][2:5]), cv.px((x0 + 3, yb + 3 + 3 * k)), s, r, (30, 30, 30), 0.6)
    if s["deco_frame"]:
        q = _inset(inner_quad, band_mm + float(r.uniform(0.4, 2.5)))
        cv2.polylines(art, [cv.pts(q)], True, tuple(float(v) for v in r.uniform(0, 255, 3)),
                      max(1, int(r.uniform(0.05, 0.3) * PPM)), cv2.LINE_AA, shift=4)
    return art


def _inset(quad: np.ndarray, d: float) -> np.ndarray:
    """A convex quad (TL, TR, BR, BL) moved inward by d mm on every side."""
    lines = []
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        t = (q - p) / np.linalg.norm(q - p)
        n = np.array([-t[1], t[0]])                    # inward for a clockwise (screen) quad
        lines.append((p + d * n, t))
    return np.array([geom.intersect(lines[i - 1], lines[i]) for i in range(4)])


def _text(img, txt: str, org_px, s, r, col, scale: float) -> None:
    """Draw text (procedural Hershey font asset) into a float image by blending an 8-bit patch.
    On a 4-channel overlay the alpha channel (0 to 255) receives the text coverage."""
    font = (s["font"] % 8) | (cv2.FONT_ITALIC if s["font"] >= 8 else 0)
    fs = scale * s["text_scale"] * 4.0
    th = max(1, int(fs * 1.6))
    (tw, tht), base = cv2.getTextSize(txt, font, fs, th)
    x0, y0 = int(org_px[0]) - 2, int(org_px[1]) - tht - 2
    x1, y1 = int(org_px[0]) + tw + 2, int(org_px[1]) + base + 2
    H, W = img.shape[:2]
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    patch = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.putText(patch, txt, (2, tht + 2), font, fs, 255, th, cv2.LINE_AA)
    a = patch[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0].astype(np.float32)[..., None] / 255.0
    roi = img[cy0:cy1, cx0:cx1]
    c = np.array(col[:3], np.float32)
    roi[..., :3] = roi[..., :3] * (1 - a) + c * a
    if img.shape[2] == 4:
        roi[..., 3:] = np.maximum(roi[..., 3:], 255.0 * a)


def _overlay(s: dict, pal: dict, cv: Canvas, r, inner_quad: np.ndarray, outer_quad: np.ndarray) -> np.ndarray:
    """Marks printed over the border (BGRA): copyright, illustrator, collector number, set
    symbol, and artwork intruding across the printed edge. Its alpha is the occlusion truth."""
    h, w = cv.h, cv.w
    ov = np.zeros((h, w, 4), np.float32)
    col = pal["text"]
    fill = pal["text"] + (255.0,)
    bot_in, bot_out = inner_quad[2][1], outer_quad[2][1]
    bw = bot_out - bot_in
    yb = bot_in + bw * r.uniform(0.45, 0.75)
    if s["copyright"]:
        t = f"(c){int(r.integers(1995, 2027))} {word(s['words'][3])}/{word(s['words'][4])}/{word(s['words'][5])}"
        x = {"middle": 0.30, "left": 0.08, "full": 0.05}[s["copyright_pos"]] * s["card_w"]
        if s["copyright_pos"] == "full":
            t = t + " / " + t
        _text(ov, t, cv.px((x, yb)), s, r, col, 0.55)
    if s["illustrator"]:
        _text(ov, "Illus. " + word(s["words"][2]), cv.px((inner_quad[3][0] + 0.5, yb - bw * 0.05)), s, r, col, 0.5)
    if s["number"]:
        _text(ov, f"{int(r.integers(1, 300)):03d}/{int(r.integers(60, 300)):03d}",
              cv.px((inner_quad[2][0] - 12, yb)), s, r, col, 0.5)
    if s["set_symbol"]:
        c = cv.px((inner_quad[2][0] - r.uniform(15, 20), bot_in + bw * 0.5))
        rad = int(bw * PPM * r.uniform(0.15, 0.3))
        if r.random() < 0.5:
            cv2.circle(ov, (int(c[0]), int(c[1])), max(2, rad), fill, -1, cv2.LINE_AA)
        else:
            pts = np.array([[c[0] + rad * math.cos(a), c[1] + rad * math.sin(a)] for a in np.linspace(0, 2 * np.pi, 6)[:-1]],
                           np.int32)
            cv2.fillPoly(ov, [pts], fill, cv2.LINE_AA)
    if s["family"] == "ood_colour_halftone":
        # vertical text along the left border (unseen layout)
        tmp = np.zeros((cv.w, cv.h, 4), np.float32)
        _text(tmp, word(s["words"][0]) + " " + word(s["words"][1]), (int(0.3 * cv.h), int(0.6 * (inner_quad[0][0] - ORIGIN) * PPM)),
              s, r, col, 0.5)
        ov = np.maximum(ov, cv2.rotate(tmp, cv2.ROTATE_90_COUNTERCLOCKWISE))
    if s["intrude"]:
        side = int(r.integers(0, 4))
        t = r.uniform(0.2, 0.8)
        a, b = inner_quad[side], inner_quad[(side + 1) % 4]
        p = a + t * (b - a)
        n = np.array([-(b - a)[1], (b - a)[0]]); n /= np.linalg.norm(n)
        ctr = p - n * r.uniform(-0.5, 1.5)
        axes = (int(r.uniform(1.5, 7) * PPM), int(r.uniform(0.8, 3) * PPM))
        ang = math.degrees(math.atan2((b - a)[1], (b - a)[0]))
        c = cv.px(ctr)
        cv2.ellipse(ov, (int(c[0]), int(c[1])), axes, ang, 0, 360, tuple(float(v) for v in r.uniform(0, 255, 3)) + (255.0,),
                    -1, cv2.LINE_AA)
    ov[..., 3] /= 255.0
    return ov


# ------------------------------------------------------------------ render

def scan_affine(s: dict) -> tuple[np.ndarray, np.ndarray, tuple[int, int]]:
    """(A, t, (W, H)): card mm -> scan pixel-edge coordinates, and the page size."""
    a = math.radians(s["scan_rot_deg"])
    A = PPM * np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    cw, ch = s["card_w"], s["card_h"]
    cs = np.array([[0, 0], [cw, 0], [cw, ch], [0, ch]]) @ A.T
    lo, hi = cs.min(0), cs.max(0)
    m = s["margin_mm"] * PPM
    Wp, Hp = int(math.ceil(hi[0] - lo[0] + 2 * m)), int(math.ceil(hi[1] - lo[1] + 2 * m))
    t = -lo + m
    return A, t, (Wp, Hp)


def to_scan(ln: geom.Line, A: np.ndarray, t: np.ndarray) -> geom.Line:
    p, d = ln
    return geom.line(A @ p + t, A @ d)


def render(s: dict) -> tuple[np.ndarray, dict]:
    """(page BGR uint8, truth). s must have been through resolve()."""
    r = np.random.default_rng(s["art_seed"])
    rr = np.random.default_rng(s["rest_seed"])
    tex_r = np.random.default_rng(_h("tex", s["family"], s["tex_seed"]))
    pal = _palette(s["family"], s["palette"])
    outer, inner = card_lines(s)
    cw, ch = s["card_w"], s["card_h"]
    cv = Canvas(int(math.ceil((cw - 2 * ORIGIN) * PPM)), int(math.ceil((ch - 2 * ORIGIN) * PPM)))
    c_out = geom.corners(outer)
    outer_quad = np.array([c_out["top"][0], c_out["top"][1], c_out["bottom"][1], c_out["bottom"][0]])
    border = _border_texture(s, pal, cv, tex_r)
    if inner["left"] is not None:
        c_in = geom.corners(inner)
        inner_quad = np.array([c_in["top"][0], c_in["top"][1], c_in["bottom"][1], c_in["bottom"][0]])
        art = _art_texture(s, pal, cv, r, inner_quad)
        ov = _overlay(s, pal, cv, r, inner_quad, outer_quad)
    else:
        inner_quad = None
        art = _art_texture(s, pal, cv, r, _inset(outer_quad, 4.0))
        ov = np.zeros((cv.h, cv.w, 4), np.float32)
    A, t, (Wp, Hp) = scan_affine(s)
    # texture pixel-centre -> scan pixel-centre: P = A ((x + 0.5) / PPM + ORIGIN) + t - 0.5
    Mt = np.hstack([A / PPM, (A @ (np.array([0.5, 0.5]) / PPM + ORIGIN) + t - 0.5)[:, None]])
    warp = lambda im: cv2.warpAffine(im, Mt, (Wp, Hp), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)  # noqa: E731
    border_w, art_w, ov_w = warp(border), warp(art), warp(ov)
    # card-frame mm of every scan pixel centre
    Ai = np.linalg.inv(A)
    xs = np.arange(Wp, dtype=np.float32) + 0.5 - t[0]
    ys = np.arange(Hp, dtype=np.float32) + 0.5 - t[1]
    X = (Ai[0, 0] * xs[None, :] + Ai[0, 1] * ys[:, None]).astype(np.float32)
    Y = (Ai[1, 0] * xs[None, :] + Ai[1, 1] * ys[:, None]).astype(np.float32)
    d_cut = _shape_dist(X, Y, outer, s["radius"])
    cut_cov = np.clip(0.5 + d_cut * PPM, 0, 1)
    if inner_quad is not None:
        d_in = _shape_dist(X, Y, inner, s["inner_radius"])
        soft = 1.0 if s["family"] != "back" else float(rr.uniform(2.0, 5.0))   # back: soft ramp (px)
        in_cov = np.clip(0.5 + d_in * PPM / soft, 0, 1)
    else:
        in_cov = np.ones_like(cut_cov)
    card = border_w * (1 - in_cov[..., None]) + art_w * in_cov[..., None]
    a = (ov_w[..., 3] * cut_cov)[..., None]
    card = card * (1 - a) + ov_w[..., :3] * a
    if s["whitening"]:
        wmm, k = s["whitening"]
        along = _noise_field(rr, Hp, Wp, 60, 0.5)
        wdepth = np.clip(wmm * (1 + along), 0, 0.5)
        wh = np.clip((wdepth - d_cut) / 0.05, 0, 1) * k
        card = card * (1 - wh[..., None]) + np.array([235, 238, 240], np.float32) * wh[..., None]
    bg = np.full(3, s["bg_level"], np.float32) + rr.uniform(-2, 2, 3).astype(np.float32)
    page = bg * (1 - cut_cov[..., None]) + card * cut_cov[..., None]
    page = _scanner(page, s, rr, Wp, Hp)
    truth = {"outer_mm": outer, "inner_mm": inner, "A": A, "t": t, "ppm": PPM, "edge_states": s["edge_states"],
             "expected": expected(s), "occlusion": _occlusion(ov), "measure": geom.measure_lines(outer, inner)}
    if s["negative"] == "image_clip":
        # cut the page through the card on one side
        k = int(rr.integers(0, 4))
        cut = int(s["margin_mm"] * PPM + rr.uniform(1, 6) * PPM)
        page = [page[:, cut:], page[:, :-cut], page[cut:], page[:-cut]][k]
        if k == 0:
            truth["t"] = t - np.array([cut, 0])
        elif k == 2:
            truth["t"] = t - np.array([0, cut])
    return page, truth


def _shape_dist(X, Y, lines: dict, radius: float) -> np.ndarray:
    """Signed distance in mm (positive inside) to a quad bounded by four lines, with rounded
    corners of the given radius."""
    d = {}
    for side in geom.SIDES:
        p, dd = lines[side]
        n = geom.inward_normal(side, dd)
        d[side] = (n[0] * (X - p[0]) + n[1] * (Y - p[1])).astype(np.float32)
    dist = np.minimum(np.minimum(d["left"], d["right"]), np.minimum(d["top"], d["bottom"]))
    if radius > 0:
        for a, b in (("left", "top"), ("right", "top"), ("left", "bottom"), ("right", "bottom")):
            zone = (d[a] < radius) & (d[b] < radius)
            if not zone.any():
                continue
            # corner circle centre: inset by the radius from both lines
            pa, da = lines[a]
            pb, db = lines[b]
            na, nb = geom.inward_normal(a, da), geom.inward_normal(b, db)
            cc = geom.intersect((pa + radius * na, da), (pb + radius * nb, db))
            dc = radius - np.sqrt((X[zone] - cc[0]) ** 2 + (Y[zone] - cc[1]) ** 2)
            dist[zone] = np.minimum(dist[zone], dc)
    return dist


def _occlusion(ov: np.ndarray) -> np.ndarray:
    """Texture-frame mask of marks over the border, dilated by 0.3 mm (the visibility rule:
    text or texture within 0.3 mm of the printed edge hides it)."""
    m = (ov[..., 3] > 0.25).astype(np.uint8)
    rad = int(round(0.3 * PPM))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rad + 1, 2 * rad + 1))
    return cv2.dilate(m, k)


def _scanner(page: np.ndarray, s: dict, r, Wp: int, Hp: int) -> np.ndarray:
    """Scanner model: light falloff and waves, exposure and contrast, optical blur, streaks along
    the feed direction, dust, sensor noise, JPEG."""
    yy = np.linspace(-0.5, 0.5, Hp, dtype=np.float32)[:, None]
    xx = np.linspace(-0.5, 0.5, Wp, dtype=np.float32)[None, :]
    ramp = 1 - s["light"] * (0.5 + xx * math.cos(s["light_dir"]) + yy * math.sin(s["light_dir"]))
    ramp = ramp * (1 + s["light_wave"] * np.sin(2 * np.pi * (xx * r.uniform(1, 3) + yy * r.uniform(1, 3))))
    page = page * (ramp * s["gain"])[..., None]
    page = 255.0 * (np.clip(page, 0, 255) / 255.0) ** s["gamma"]
    page = cv2.GaussianBlur(page, (0, 0), s["blur_px"])
    for _ in range(s["streaks"]):
        x = int(r.integers(0, Wp))
        wdt = int(r.integers(1, 4))
        page[:, x:x + wdt] += float(r.uniform(-12, 12))
    for _ in range(s["dust"]):
        c = (int(r.integers(0, Wp)), int(r.integers(0, Hp)))
        v = float(r.uniform(0, 60) if r.random() < 0.5 else r.uniform(190, 255))
        cv2.circle(page, c, int(r.integers(1, 4)), (v, v, v), -1, cv2.LINE_AA)
    page = page + s["noise"] * r.standard_normal(page.shape, dtype=np.float32)
    out = np.clip(page, 0, 255).astype(np.uint8)
    if s["jpeg"]:
        ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, s["jpeg"]])
        out = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    return out


def lines_scan(truth: dict) -> tuple[dict, dict]:
    """True outer and inner lines in scan pixels."""
    A, t = truth["A"], truth["t"]
    o = {k: to_scan(v, A, t) for k, v in truth["outer_mm"].items()}
    i = {k: (to_scan(v, A, t) if v is not None else None) for k, v in truth["inner_mm"].items()}
    return o, i


def make(split: str, index: int, family: str | None = None, **force) -> tuple[dict, np.ndarray, dict]:
    s = resolve(spec(split, index, family, **force))
    page, truth = render(s)
    return s, page, truth
