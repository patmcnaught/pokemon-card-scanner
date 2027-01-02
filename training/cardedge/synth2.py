"""
CardEdge synthetic generator v2 (`cardedge-synth-2`, Experiment 2; CARDEDGE_EXPERIMENT_2.md section 3).

What changed from v1 (training/cardedge/synth.py, kept unchanged for reproducibility), and why
(phase B forensics):
- Appearance attributes are sampled independently instead of per family: border colour over the
  whole CIELAB gamut (with silver, yellow, dark and navy anchors), border material (flat, sheen,
  mosaic, sparkle, glitter, halftone, print grain), inner polarity and frame bands, art. The same
  materials appear in artwork and full art, so texture or colour cannot identify "border" or
  "no border"; only geometry can. (M0 learned family colour templates: grayscale alone recovered
  88/88 real back axes; a dark sparkle border dropped synthetic coverage from 448 to 119/480.)
- Back layout with the measured statistics of real backs: a dark border (often navy, L* 1 to 14)
  with a lighter swirl interior and a sharp inner edge (v1: mid blue with a darker band and a soft
  ramp). The design is procedural; no real back artwork is copied.
- Scanner model from measurements: optical blur in linear light (anisotropic), low sensor noise
  (real border noise 0.08 L* against v1's 0.68), tone curve with a black-point clip (the real
  background is exactly 0 and dark navy reads L* 2.3), white-balance casts, mild unsharp masking,
  halftone screening of printed areas, feed-direction scale error, rare JPEG.
- Energy-banner style hard negatives on any edge, partial spans, several parallel rule lines,
  frames that stop before the corners.
- One border hue wedge (Lab hue 130 to 170 degrees with chroma above 20) and four materials
  (crosshatch, rings, stripes, marble) are never drawn for training, validation or test: they are
  reserved for the unseen-colour stress set and the out-of-distribution set.

Geometry and truth reuse v1 unchanged (card_lines, edge_states, expected, _shape_dist, scan
frames), so the truth convention is identical: the 50% coverage of every rendered edge lies on the
true line. Every appearance and scanner operation is either applied identically on both sides of
an edge before blur, or is a pointwise tone map or symmetric filter; none moves a line.
"""

from __future__ import annotations

import hashlib
import math

import cv2
import numpy as np

from app.services.cardedge import geom
from training.cardedge import synth as S1

GEN_VERSION = "cardedge-synth-2"
DPI, PPM, ORIGIN = S1.DPI, S1.PPM, S1.ORIGIN
SPLIT_BASE = {"train": 0, "val": 10**9, "sel": 2 * 10**9, "test": 3 * 10**9, "stress": 4 * 10**9, "ood": 5 * 10**9,
              "overfit": 6 * 10**9}
ASSET_POOL = {"train": "train", "overfit": "train", "val": "val", "sel": "val", "test": "test", "stress": "test",
              "ood": "test"}
LAYOUTS = {"front": 0.78, "back": 0.15, "full_art": 0.07}
MATERIALS = {"flat": 0.30, "sheen": 0.16, "mosaic": 0.14, "sparkle": 0.10, "glitter": 0.10, "halftone": 0.10,
             "grain": 0.10}
OOD_MATERIALS = ("crosshatch", "rings", "stripes", "marble")
HELD_OUT_HUE = (130.0, 170.0, 20.0)          # Lab hue range (degrees) and minimum chroma never used for borders


def _h(*parts) -> int:
    return int.from_bytes(hashlib.sha256("/".join(map(str, parts)).encode()).digest()[:8], "little")


def _rng(split: str, index: int) -> np.random.Generator:
    if not 0 <= index < 10**9:
        raise ValueError("index out of range")
    return np.random.default_rng([SPLIT_BASE[split] + index, _h(GEN_VERSION) & 0xFFFFFFFF])


# ------------------------------------------------------------------ colour

def lab2bgr(lab) -> tuple:
    x = np.array([[lab]], np.float32)
    return tuple(float(v) for v in np.clip(cv2.cvtColor(x, cv2.COLOR_LAB2BGR)[0, 0] * 255.0, 0, 255))


def bgr2lab(bgr) -> tuple:
    x = np.array([[bgr]], np.float32) / 255.0
    return tuple(float(v) for v in cv2.cvtColor(np.clip(x, 0, 1), cv2.COLOR_BGR2LAB)[0, 0])


def de(c1, c2) -> float:
    return float(np.linalg.norm(np.array(bgr2lab(c1)) - np.array(bgr2lab(c2))))


def _lch(r, L, C, h) -> tuple:
    return lab2bgr((L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h))))


def held_out(bgr) -> bool:
    L, a, b = bgr2lab(bgr)
    h = math.degrees(math.atan2(b, a)) % 360
    return HELD_OUT_HUE[0] <= h <= HELD_OUT_HUE[1] and math.hypot(a, b) > HELD_OUT_HUE[2]


def sample_colour(r, kind: str) -> tuple:
    if kind == "neutral":
        L = r.uniform(55, 93) if r.random() < 0.65 else r.uniform(15, 95)
        return _lch(r, L, r.uniform(0, 8), r.uniform(0, 360))
    if kind == "yellow":
        return _lch(r, r.uniform(55, 92), r.uniform(30, 85), r.uniform(70, 100))
    if kind == "dark":
        L = r.uniform(3, 12) if r.random() < 0.5 else r.uniform(3, 25)
        return _lch(r, L, r.uniform(0, 45), r.uniform(0, 360))
    if kind == "navy":
        return _lch(r, r.uniform(1, 14), r.uniform(20, 45), r.uniform(275, 310))
    return _lch(r, r.uniform(5, 95), r.uniform(0, 75), r.uniform(0, 360))


def border_colour(r, allow_held_out: bool = False) -> tuple[tuple, str]:
    for _ in range(100):
        u = r.random()
        kind = "neutral" if u < 0.30 else "yellow" if u < 0.48 else "dark" if u < 0.65 else "random"
        c = sample_colour(r, kind)
        if allow_held_out or not held_out(c):
            return c, kind
    raise RuntimeError("no border colour")


def contrasting(r, ref, min_de: float, kind: str = "random") -> tuple:
    for _ in range(200):
        c = sample_colour(r, kind if r.random() < 0.5 else "random")
        if de(c, ref) >= min_de:
            return c
    L = bgr2lab(ref)[0]
    return lab2bgr((100.0 if L < 50 else 0.0, 0.0, 0.0))


# ------------------------------------------------------------------ specification

def spec(split: str, index: int, layout: str | None = None, stress: str | None = None, **force) -> dict:
    """Every random choice of one card side. stress names a forced condition (STRESS below);
    force overrides any top-level key at the end."""
    r = _rng(split, index)
    pool = ASSET_POOL[split]
    if layout is None:
        ls, p = zip(*LAYOUTS.items())
        layout = ls[int(r.choice(len(ls), p=np.array(p) / sum(p)))]
    s = {"gen": GEN_VERSION, "split": split, "index": index, "family": layout, "side": "back" if layout == "back" else "front",
         "pool": pool, "stress": stress}
    # ---- geometry (v1 distributions, v1 truth)
    s["card_w"], s["card_h"] = float(r.uniform(62.85, 63.15)), float(r.uniform(87.85, 88.15))
    s["radius"] = float(r.uniform(2.9, 3.5))
    s["negative"] = None
    u = r.random()
    if layout != "full_art" and u < 0.03:
        s["negative"] = "miscut"
    elif u < 0.04:
        s["negative"] = "image_clip"
    skew_sd = 0.25 if s["negative"] == "miscut" else 0.02
    s["cut_skew"] = [float(np.clip(r.normal(0, skew_sd), -3 * skew_sd, 3 * skew_sd)) for _ in range(4)]
    t = r.random()
    s["border_class"] = "thin" if t < 0.10 else "thick" if t < 0.18 else "wide" if t < 0.30 else "normal"
    s["totals"] = [float(r.uniform(*_total_range(s))) for _ in range(2)]
    wide = r.random() < 0.10
    s["shares"] = [float(r.uniform(0.2, 0.8) if wide else r.uniform(0.3, 0.7)) for _ in range(2)]
    if s["negative"] == "miscut":
        ax = int(r.integers(0, 2))
        T = s["totals"][ax] = float(r.uniform(3.6, 8.0))
        sh = float(r.uniform(-0.6, 0.35)) / T
        s["shares"][ax] = sh if r.random() < 0.5 else 1 - sh
        s["miscut_axis"] = ax
    s["tilt_deg"] = float(r.uniform(-1.0, 1.0) if r.random() < 0.10 else r.uniform(-0.5, 0.5))
    s["edge_skew_deg"] = [float(r.uniform(-0.1, 0.1)) for _ in range(4)]
    s["inner_radius"] = float(r.uniform(0.0, 1.5))
    s["scan_rot_deg"] = float(r.uniform(-2.5, 2.5))
    s["feed_scale"] = float(r.uniform(0.997, 1.003))
    s["margin_mm"] = float(r.uniform(3.5, 8.0))
    # ---- appearance
    if layout == "back":
        if r.random() < 0.65:
            s["border_bgr"], s["border_kind"] = sample_colour(r, "navy"), "navy"
        else:
            s["border_bgr"], s["border_kind"] = border_colour(r)
    else:
        s["border_bgr"], s["border_kind"] = border_colour(r)
    mats, mp = zip(*MATERIALS.items())
    s["border_mat"] = str(mats[int(r.choice(len(mats), p=np.array(mp) / sum(mp)))]) if layout != "back" or r.random() < 0.3 else "flat"
    s["mat_seed"] = int(r.integers(0, 2**31))
    s["nonuni"] = float(r.uniform(0, 4))
    # frame bands inside the printed edge (first band contrasts with the border)
    nb = int(r.choice(4, p=[0.25, 0.45, 0.22, 0.08])) if layout == "front" else int(r.random() < 0.3)
    bands, prev = [], s["border_bgr"]
    for i in range(nb):
        c = contrasting(r, prev, 10.0 if i == 0 else 6.0)
        bands.append({"w": float(r.uniform(0.15, 3.0) if i == 0 else r.uniform(0.1, 2.0)), "bgr": c,
                      "mat": str(r.choice(["flat", "flat", "sheen", "halftone", "shade", "mosaic"])), "seed": int(r.integers(0, 2**31))})
        prev = c
    s["bands"] = bands
    # art (inside the frame) must contrast with the border where no band separates them
    s["art_seed"] = int(r.integers(0, 2**31))
    s["art_mats"] = [str(m) for m in r.choice(list(MATERIALS), int(r.integers(0, 3)), replace=False)]
    s["art_halftone"] = bool(r.random() < 0.5)
    s["art_dark"] = bool(r.random() < 0.15)
    # decoys
    front = layout == "front"
    s["banner"] = None
    if layout in ("front", "full_art") and r.random() < 0.14:
        s["banner"] = _banner(r, s)
    s["rules"] = [_rule(r) for _ in range(int(r.choice(4, p=[0.55, 0.25, 0.12, 0.08])) if layout != "back" else 0)]
    s["deco_frame"] = bool(layout != "back" and r.random() < 0.25)
    s["name_bar"] = bool(front and r.random() < 0.75)
    s["text_box"] = bool(front and r.random() < 0.7)
    s["intrude"] = bool(layout != "full_art" and r.random() < 0.12)
    s["holo"] = bool(r.random() < 0.2)
    # text printed over the border (fronts)
    s["copyright"] = bool(front and r.random() < 0.8)
    s["copyright_pos"] = str(r.choice(["middle", "left", "full"], p=[0.6, 0.25, 0.15]))
    s["illustrator"] = bool(front and r.random() < 0.65)
    s["number"] = bool(front and r.random() < 0.65)
    s["set_symbol"] = bool(front and r.random() < 0.55)
    s["text_scale"] = float(r.uniform(0.35, 0.65))
    s["font"] = int(r.choice(S1.asset_pool("v2", "font", S1.N_FONTS, pool)))
    s["words"] = [int(w) for w in r.choice(S1.asset_pool("v2", "word", S1.N_WORDS, pool), 6)]
    s["rest_seed"] = int(r.integers(0, 2**31))
    # ---- scanner (measured: low noise, black clip, mild sharpening)
    s["light"] = float(r.uniform(0, 0.15)); s["light_dir"] = float(r.uniform(0, 2 * math.pi))
    s["light_wave"] = float(r.uniform(0, 0.03))
    s["gain"] = float(r.uniform(0.9, 1.1)); s["gamma"] = float(r.uniform(0.85, 1.2))
    s["wb"] = [float(r.uniform(0.94, 1.06)) for _ in range(3)]
    s["black_pt"] = float(r.uniform(0, 20)) if r.random() < 0.8 else 0.0
    s["blur"] = [float(r.uniform(0.5, 1.3)), float(r.uniform(0.5, 1.3))]
    s["blur_linear"] = bool(r.random() < 0.5)
    s["sharpen"] = [float(r.uniform(0, 0.8)), float(r.uniform(0.6, 1.5))] if r.random() < 0.6 else [0.0, 1.0]
    s["noise"] = float(r.uniform(0.2, 2.0) if r.random() < 0.85 else r.uniform(2.0, 4.5))
    s["halftone"] = ({"amp": float(r.uniform(0.02, 0.12)), "period": float(r.uniform(3.0, 5.0)),
                      "angles": [float(a) for a in r.uniform(0, 180, 2)]} if r.random() < 0.7 else None)
    s["bg_level"] = 0.0 if r.random() < 0.6 else float(r.uniform(0, 14))
    s["jpeg"] = int(r.integers(75, 96)) if r.random() < 0.10 else 0
    s["dust"] = int(r.poisson(r.uniform(0, 10)))
    s["streaks"] = int(r.poisson(0.5))
    s["whitening"] = [float(r.uniform(0.05, 0.3)), float(r.uniform(0.3, 0.9))] if r.random() < 0.25 else None
    if stress:
        STRESS[stress](s, np.random.default_rng([SPLIT_BASE[split] + index, 97]))
    s.update(force)
    return s


def _total_range(s) -> tuple[float, float]:
    c = s["border_class"]
    if c == "thin":
        return 2.0, 3.6
    if c == "thick":
        return 9.0, 11.0
    if c == "wide":
        return 5.5, 10.5
    return (4.5, 8.5) if s["family"] == "back" else (3.6, 9.0)


def _banner(r, s) -> dict:
    u = r.random()
    edge = "top" if u < 0.7 else "bottom" if u < 0.8 else "left" if u < 0.9 else "right"
    f0 = float(r.uniform(0.0, 0.25)) if r.random() < 0.6 else 0.0
    f1 = float(1.0 - r.uniform(0.0, 0.25)) if r.random() < 0.6 else 1.0
    return {"edge": edge, "depth": float(r.uniform(0.1, 4.0)), "height": float(r.uniform(2.0, 6.0)), "span": (f0, f1),
            "bgr": tuple(float(v) for v in (r.uniform(170, 255, 3) if r.random() < 0.6 else r.uniform(0, 255, 3))),
            "text": bool(r.random() < 0.8)}


def _rule(r) -> dict:
    full = r.random() < 0.5
    return {"inset": float(r.uniform(0.2, 4.0)), "w": float(r.uniform(0.05, 0.3)), "edge": int(r.integers(0, 4)), "full": bool(full),
            "span": (float(r.uniform(0.02, 0.3)), float(r.uniform(0.7, 0.98))),
            "bgr": tuple(float(v) for v in (r.uniform(0, 60, 3) if r.random() < 0.4 else r.uniform(0, 255, 3)))}


# ------------------------------------------------------------------ stress conditions (applied after sampling)

def _st_silver(s, r):
    s["family"], s["side"] = "front", "front"
    s["border_bgr"] = sample_colour(r, "neutral"); s["border_mat"] = str(r.choice(["flat", "sheen", "grain"]))
    s["bands"] = [{"w": float(r.uniform(0.2, 1.2)), "bgr": sample_colour(r, "dark"), "mat": "flat", "seed": 1}] + s["bands"][:1]
    s["copyright"] = True


def _st_yellow(s, r, wide=False):
    s["family"], s["side"] = "front", "front"
    s["border_bgr"] = sample_colour(r, "yellow"); s["border_mat"] = str(r.choice(["flat", "grain", "halftone"]))
    if wide:
        s["border_class"] = "wide"
        s["totals"] = [float(r.uniform(5.5, 10.5)) for _ in range(2)]


def _st_energy(s, r):
    s["family"], s["side"] = "front", "front"
    s["banner"] = _banner(r, s)
    s["banner"].update(edge="top", depth=float(r.uniform(0.1, 2.5)), span=(0.0, 1.0))


def _st_textured(s, r):
    s["family"], s["side"] = "front", "front"
    s["border_mat"] = str(r.choice(["mosaic", "sparkle", "glitter"]))


def _st_back(s, r):
    s["family"], s["side"] = "back", "back"
    s["border_bgr"] = sample_colour(r, "navy"); s["border_mat"] = "flat"
    for k in ("copyright", "illustrator", "number", "set_symbol", "name_bar", "text_box"):
        s[k] = False
    s["banner"], s["rules"], s["deco_frame"] = None, [], False
    s["bands"] = []


def _st_white(s, r):
    s["family"], s["side"] = "front", "front"
    s["border_bgr"] = _lch(r, r.uniform(88, 97), r.uniform(0, 5), r.uniform(0, 360)); s["border_mat"] = "flat"


def _st_gold(s, r):
    s["family"], s["side"] = "front", "front"
    s["border_bgr"] = _lch(r, r.uniform(50, 75), r.uniform(35, 65), r.uniform(70, 90)); s["border_mat"] = "sheen"


def _st_dark(s, r):
    s["family"], s["side"] = "front", "front"
    s["border_bgr"] = sample_colour(r, "dark"); s["border_mat"] = str(r.choice(["flat", "sparkle", "mosaic", "grain"]))
    s["bg_level"] = float(r.uniform(0, 14))


def _st_full_art(s, r):
    s["family"], s["side"] = "full_art", "front"
    s["negative"] = None


def _st_thin(s, r):
    s["border_class"] = "thin"; s["totals"] = [float(r.uniform(2.0, 3.6)) for _ in range(2)]


def _st_thick(s, r):
    s["border_class"] = "thick"; s["totals"] = [float(r.uniform(9.0, 11.0)) for _ in range(2)]


def _st_tilt(s, r):
    s["tilt_deg"] = float(r.choice([-1, 1]) * r.uniform(0.5, 1.0)); s["negative"] = None


def _st_rotation(s, r):
    s["scan_rot_deg"] = float(r.choice([-1, 1]) * r.uniform(2.0, 2.5))


def _st_print_texture(s, r):
    s["halftone"] = {"amp": float(r.uniform(0.3, 0.5)), "period": float(r.uniform(3.0, 5.0)), "angles": [float(a) for a in r.uniform(0, 180, 2)]}
    s["border_mat"] = str(r.choice(["halftone", "grain", "mosaic"])); s["art_halftone"] = True


def _st_blur(s, r):
    s["blur"] = [float(r.uniform(1.2, 1.6)), float(r.uniform(1.2, 1.6))]


def _st_sharpen(s, r):
    s["sharpen"] = [float(r.uniform(0.8, 1.2)), float(r.uniform(0.8, 1.5))]


def _st_low_contrast(s, r):
    s["family"], s["side"] = "front", "front"
    b = s["border_bgr"]
    for _ in range(200):
        c = sample_colour(r, "random")
        if 8.0 <= de(c, b) <= 14.0:
            break
    s["bands"] = [{"w": float(r.uniform(0.5, 3.0)), "bgr": c, "mat": "flat", "seed": 1}]


def _st_isoluminant(s, r):
    s["family"], s["side"] = "front", "front"
    L, a, b = bgr2lab(s["border_bgr"])
    L = float(np.clip(L, 30, 80))
    s["border_bgr"] = lab2bgr((L, a, b))
    h = math.degrees(math.atan2(b, a)) + r.uniform(90, 270)
    c = lab2bgr((L, 45 * math.cos(math.radians(h)), 45 * math.sin(math.radians(h))))
    s["bands"] = [{"w": float(r.uniform(0.8, 3.0)), "bgr": c, "mat": "flat", "seed": 1}]
    s["border_mat"] = "flat"


def _st_unseen_colour(s, r):
    s["family"], s["side"] = "front", "front"
    h = r.uniform(*HELD_OUT_HUE[:2])
    s["border_bgr"] = _lch(r, r.uniform(30, 85), r.uniform(30, 70), h)


def _st_multi(s, r):
    _st_blur(s, r); _st_print_texture(s, r)
    s["noise"] = float(r.uniform(2.5, 4.5)); s["light"] = float(r.uniform(0.1, 0.2)); s["jpeg"] = int(r.integers(70, 85))
    s["tilt_deg"] = float(r.choice([-1, 1]) * r.uniform(0.4, 0.8))


def _st_decoys(s, r):
    s["family"], s["side"] = "front", "front"
    s["banner"] = _banner(r, s)
    s["rules"] = [_rule(r) for _ in range(3)]
    s["deco_frame"] = True
    s["bands"] = [{"w": float(r.uniform(0.15, 0.6)), "bgr": contrasting(r, s["border_bgr"], 12.0), "mat": "flat", "seed": 1},
                  {"w": float(r.uniform(0.15, 0.6)), "bgr": sample_colour(r, "random"), "mat": "flat", "seed": 2}]


def _st_negatives(s, r):
    kind = str(r.choice(["full_art", "miscut", "image_clip"]))
    if kind == "full_art":
        _st_full_art(s, r)
    else:
        if s["family"] == "full_art":
            s["family"], s["side"] = "front", "front"
        s["negative"] = kind
        if kind == "miscut":
            ax = int(r.integers(0, 2))
            T = s["totals"][ax] = float(r.uniform(3.6, 8.0))
            sh = float(r.uniform(-0.6, 0.35)) / T
            s["shares"][ax] = sh if r.random() < 0.5 else 1 - sh
            s["miscut_axis"] = ax
            s["cut_skew"] = [float(np.clip(r.normal(0, 0.25), -0.75, 0.75)) for _ in range(4)]


def _st_ood(s, r):
    """Out of distribution: held-out materials for border and art, scanner outside training ranges,
    any border hue including the held-out wedge, vertical text along a border."""
    s["border_bgr"], s["border_kind"] = border_colour(r, allow_held_out=True)
    s["border_mat"] = str(r.choice(OOD_MATERIALS))
    s["art_mats"] = [str(r.choice(OOD_MATERIALS))]
    s["blur"] = [float(r.uniform(1.4, 2.0)), float(r.uniform(1.4, 2.0))] if r.random() < 0.5 else s["blur"]
    s["noise"] = float(r.uniform(4.0, 7.0)) if r.random() < 0.5 else s["noise"]
    s["sharpen"] = [float(r.uniform(1.0, 1.5)), float(r.uniform(0.6, 1.2))] if r.random() < 0.4 else s["sharpen"]
    s["gamma"] = float(r.choice([0.7, 1.4])) if r.random() < 0.3 else s["gamma"]
    s["vertical_text"] = bool(s["family"] == "front" and r.random() < 0.5)


STRESS = {"modern_silver": _st_silver, "modern_yellow": _st_yellow, "vintage_yellow": lambda s, r: _st_yellow(s, r, wide=True),
          "energy": _st_energy, "textured": _st_textured, "back": _st_back, "white_border": _st_white,
          "gold_metallic": _st_gold, "dark_border": _st_dark, "full_art": _st_full_art, "thin": _st_thin, "thick": _st_thick,
          "tilt": _st_tilt, "rotation": _st_rotation, "print_texture": _st_print_texture, "blur": _st_blur,
          "sharpen": _st_sharpen, "low_contrast": _st_low_contrast, "isoluminant": _st_isoluminant,
          "unseen_colour": _st_unseen_colour, "multi_nuisance": _st_multi, "decoys": _st_decoys,
          "negatives": _st_negatives, "ood": _st_ood}


# ------------------------------------------------------------------ geometry resolution (v1 rules, v2 seeds)

def resolve(s: dict, max_tries: int = 50) -> dict:
    r = np.random.default_rng([SPLIT_BASE[s["split"]] + s["index"], 7, _h(GEN_VERSION) & 0xFFFF])
    rej = {}
    for _ in range(max_tries):
        outer, inner = S1.card_lines(s)
        st, _ = S1.edge_states(outer, inner)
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
            s["rejected"], s["edge_states"] = rej, st
            return s
        rej[why] = rej.get(why, 0) + 1
        s["totals"] = [float(r.uniform(*_total_range(s))) for _ in range(2)]
        s["shares"] = [float(r.uniform(0.3, 0.7)) for _ in range(2)]
        if s["negative"] == "miscut":
            T = s["totals"][s["miscut_axis"]] = float(r.uniform(3.6, 8.0))
            sh = float(r.uniform(-0.6, 0.35)) / T
            s["shares"][s["miscut_axis"]] = sh if r.random() < 0.5 else 1 - sh
        if s.get("stress") != "tilt":
            s["tilt_deg"] = float(r.uniform(-0.5, 0.5))
        s["edge_skew_deg"] = [float(r.uniform(-0.1, 0.1)) for _ in range(4)]
    raise RuntimeError(f"no valid geometry for {s['split']}/{s['index']}: {rej}")


# ------------------------------------------------------------------ materials

def _noise_field(r, h, w, cell, amp):
    return S1._noise_field(r, h, w, cell, amp)


def material(kind: str, base, h: int, w: int, r) -> np.ndarray:
    """A (h, w, 3) float32 texture of one material around a base colour."""
    img = np.empty((h, w, 3), np.float32)
    img[:] = base
    L = bgr2lab(base)[0]
    if kind == "flat":
        img += _noise_field(r, h, w, r.uniform(20, 120), r.uniform(0.3, 3))[..., None]
    elif kind == "sheen":
        yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        xx = np.linspace(0, 1, w, dtype=np.float32)[None, :]
        a = r.uniform(0.03, 0.14)
        img *= (1 + a * np.sin(2 * np.pi * (xx * r.uniform(0.5, 3) + yy * r.uniform(0.5, 3)) + r.uniform(0, 6)))[..., None]
        img += _noise_field(r, h, w, r.uniform(8, 60), r.uniform(1, 6))[..., None]
    elif kind == "mosaic":
        cell = r.uniform(0.3, 2.0) * PPM
        f = max(1, int(cell / 5))
        hh, ww = h // f + 1, w // f + 1
        n = max(4, int(hh * ww / (cell / f) ** 2))
        seeds = np.full((hh, ww), 255, np.uint8)
        seeds[r.integers(0, hh, n), r.integers(0, ww, n)] = 0
        _, lab = cv2.distanceTransformWithLabels(seeds, cv2.DIST_L2, 3, labelType=cv2.DIST_LABEL_PIXEL)
        m = int(lab.max()) + 1
        jl = r.uniform(10, 45)
        sc = np.clip(1 + r.normal(0, jl / max(L, 20), (m, 1)), 0.2, 3.0)
        cols = np.clip(np.array(base, np.float32)[None] * sc + r.normal(0, r.uniform(3, 25), (m, 3)), 0, 255).astype(np.float32)
        img = cv2.resize(cols[lab], (w, h), interpolation=cv2.INTER_NEAREST)[:h, :w]
        if r.random() < 0.5:
            img += _sparkles(r, h, w, r.uniform(0.001, 0.01))
    elif kind == "sparkle":
        img += _noise_field(r, h, w, r.uniform(20, 80), r.uniform(0.5, 4))[..., None]
        img += _sparkles(r, h, w, r.uniform(0.002, 0.03))
    elif kind == "glitter":
        cell = int(r.uniform(4, 24))
        small = r.uniform(-1, 1, (h // cell + 2, w // cell + 2, 3)).astype(np.float32) * r.uniform(10, 45)
        img += cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)[:h, :w]
        img += _sparkles(r, h, w, r.uniform(0.001, 0.006))
    elif kind == "halftone":
        ink = np.array(base, np.float32)
        paper = np.array(lab2bgr((r.uniform(85, 98), r.uniform(-3, 3), r.uniform(-3, 8))), np.float32)
        tint = r.uniform(0.35, 0.9)
        scr = _screen(h, w, r.uniform(3.0, 6.0), r.uniform(0, 180), r.uniform(0, 180))
        cov = np.clip((tint - (scr * 0.5 + 0.5)) / 0.15 + 0.5, 0, 1)[..., None]
        img = paper * (1 - cov) + ink * cov
    elif kind == "grain":
        img += cv2.GaussianBlur(r.normal(0, r.uniform(2, 8), (h, w)).astype(np.float32), (0, 0), r.uniform(0.6, 1.5))[..., None]
    elif kind == "shade":           # a metallic frame band: light to dark across (applied by the band renderer)
        img += _noise_field(r, h, w, r.uniform(20, 80), r.uniform(0.5, 3))[..., None]
    elif kind == "crosshatch":
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        p = r.uniform(6, 20)
        g = (np.cos(2 * np.pi * (xx + yy) / p) + np.cos(2 * np.pi * (xx - yy) / p)) / 2
        img += (r.uniform(15, 45) * (g > 0.6))[..., None] * (1 if L < 50 else -1)
    elif kind == "rings":
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx, cy = r.uniform(0, w), r.uniform(0, h)
        img += (r.uniform(10, 35) * np.cos(np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) * 2 * np.pi / r.uniform(8, 40)))[..., None]
    elif kind == "stripes":
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        a = r.uniform(0, np.pi)
        img += (r.uniform(10, 40) * np.sign(np.cos(2 * np.pi * (xx * np.cos(a) + yy * np.sin(a)) / r.uniform(4, 30))))[..., None]
    elif kind == "marble":
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        turb = _noise_field(r, h, w, r.uniform(40, 150), r.uniform(5, 15))
        img += (r.uniform(15, 40) * np.sin((xx + yy) / r.uniform(20, 60) + turb))[..., None]
    return img


def _sparkles(r, h, w, density) -> np.ndarray:
    m = (r.random((h, w), dtype=np.float32) < density).astype(np.float32)
    m = cv2.GaussianBlur(m, (0, 0), r.uniform(0.6, 1.5))
    m /= max(1e-6, float(m.max()))
    col = np.array([r.uniform(150, 255)] * 3, np.float32) + r.normal(0, 20, 3).astype(np.float32)
    return m[..., None] * col[None, None, :]


def _screen(h, w, period, a1, a2) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t1, t2 = math.radians(a1), math.radians(a2)
    return (np.cos(2 * np.pi * (xx * math.cos(t1) + yy * math.sin(t1)) / period) *
            np.cos(2 * np.pi * (xx * math.cos(t2) + yy * math.sin(t2)) / period)).astype(np.float32)


# ------------------------------------------------------------------ drawing

def _quad_mask(cv: S1.Canvas, quad) -> np.ndarray:
    m = np.zeros((cv.h, cv.w), np.uint8)
    cv2.fillPoly(m, [cv.pts(quad)], 255, cv2.LINE_AA, shift=4)
    return m.astype(np.float32) / 255.0


def _art(s: dict, cv: S1.Canvas, r, inner_quad, border) -> np.ndarray:
    """Artwork inside the printed frame (or to the cut on full art), frame bands, decoys."""
    h, w = cv.h, cv.w
    if s["family"] == "back":
        yv, xv = np.mgrid[0:h, 0:w].astype(np.float32)
        cx, cy = w * r.uniform(0.3, 0.7), h * r.uniform(0.3, 0.7)
        rr = np.sqrt(((xv - cx) / w) ** 2 * 2 + ((yv - cy) / h) ** 2)
        sw = np.sin(rr * r.uniform(15, 40) + np.arctan2(yv - cy, xv - cx) * 2) * 0.5 + 0.5
        L, a, b = bgr2lab(border)
        lite = np.array(lab2bgr((min(92.0, L + r.uniform(20, 55)), a * r.uniform(0.6, 1.2), b * r.uniform(0.6, 1.2))), np.float32)
        dark = np.array(lab2bgr((min(80.0, L + r.uniform(5, 20)), a, b)), np.float32)
        art = dark + (lite - dark) * sw[..., None] ** r.uniform(0.5, 2.0)
        art += _noise_field(r, h, w, r.uniform(30, 150), r.uniform(1, 6))[..., None]
    else:
        c0, c1 = (np.array([r.uniform(0, 255) for _ in range(3)], np.float32) for _ in range(2))
        if s["art_dark"]:
            c0, c1 = c0 * 0.25, c1 * 0.4
        g = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        art = c0 * (1 - g) + c1 * g
        art = art + _noise_field(r, h, w, r.uniform(15, 80), r.uniform(5, 25))[..., None]
        for _ in range(int(r.integers(8, 30))):
            col = tuple(float(v) for v in r.uniform(0, 255, 3) * (0.35 if s["art_dark"] else 1))
            ctr = (float(r.uniform(0, w)), float(r.uniform(0, h)))
            if r.random() < 0.5:
                cv2.circle(art, (int(ctr[0]), int(ctr[1])), int(r.uniform(20, 300)), col, -1, cv2.LINE_AA)
            else:
                pts = np.array([[ctr[0] + r.uniform(-300, 300), ctr[1] + r.uniform(-300, 300)] for _ in range(int(r.integers(3, 7)))], np.int32)
                cv2.fillPoly(art, [pts], col, cv2.LINE_AA)
        # patches of materials (the same materials as borders: texture cannot mean "border")
        for mk in s["art_mats"]:
            tex = material(mk, tuple(float(v) for v in r.uniform(0, 255, 3)), h, w, r)
            mask = np.zeros((h, w), np.float32)
            for _ in range(int(r.integers(1, 5))):
                cv2.circle(mask, (int(r.uniform(0, w)), int(r.uniform(0, h))), int(r.uniform(100, 700)), 1.0, -1, cv2.LINE_AA)
            art = art * (1 - mask[..., None]) + tex * mask[..., None]
        if r.random() < 0.5:
            art += cv2.GaussianBlur(r.normal(0, r.uniform(4, 18), (h, w)).astype(np.float32), (0, 0), 0.8)[..., None]
        if s["holo"]:
            yv = np.linspace(0, 1, h, dtype=np.float32)[:, None]
            xv = np.linspace(0, 1, w, dtype=np.float32)[None, :]
            hue = np.sin(2 * np.pi * r.uniform(4, 12) * (xv + 0.7 * yv)) * 0.5 + 0.5
            art = art * 0.7 + 0.3 * 255 * np.stack([hue, np.roll(hue, w // 3, 1), 1 - hue], -1)
    if inner_quad is None:
        return art
    # frame bands from the printed edge inward
    d = 0.0
    for b in s["bands"]:
        outer_m = _quad_mask(cv, S1._inset(inner_quad, d))
        inner_m = _quad_mask(cv, S1._inset(inner_quad, d + b["w"]))
        alpha = np.clip(outer_m - inner_m, 0, 1)
        br = np.random.default_rng(b["seed"])
        tex = material("flat" if b["mat"] == "shade" else b["mat"], b["bgr"], h, w, br) if b["mat"] != "flat" else \
            np.broadcast_to(np.array(b["bgr"], np.float32), (h, w, 3)) + _noise_field(br, h, w, 60, 1.0)[..., None]
        if b["mat"] == "shade":
            dist = cv2.distanceTransform((alpha > 0.5).astype(np.uint8), cv2.DIST_L2, 3) / PPM
            prof = np.clip(dist / max(0.05, b["w"] / 2), 0, 1)
            tex = tex * (0.75 + 0.5 * prof[..., None])
        art = art * (1 - alpha[..., None]) + tex * alpha[..., None]
        d += b["w"]
    for ru in s["rules"]:
        q = S1._inset(inner_quad, d + ru["inset"])
        th = max(1, int(round(ru["w"] * PPM)))
        if ru["full"]:
            cv2.polylines(art, [cv.pts(q)], True, ru["bgr"], th, cv2.LINE_AA, shift=4)
        else:
            a, b2 = q[ru["edge"]], q[(ru["edge"] + 1) % 4]
            p0, p1 = a + ru["span"][0] * (b2 - a), a + ru["span"][1] * (b2 - a)
            cv2.polylines(art, [cv.pts(np.array([p0, p1]))], False, ru["bgr"], th, cv2.LINE_AA, shift=4)
    if s["deco_frame"]:
        q = S1._inset(inner_quad, d + float(r.uniform(0.3, 2.5)))
        cv2.polylines(art, [cv.pts(q)], True, tuple(float(v) for v in r.uniform(0, 255, 3)),
                      max(1, int(r.uniform(0.05, 0.3) * PPM)), cv2.LINE_AA, shift=4)
    top, bot = inner_quad[0][1], inner_quad[2][1]
    x0, x1 = inner_quad[0][0], inner_quad[1][0]
    pal = {"text": (20, 20, 20)}
    if s["name_bar"]:
        y = top + d + r.uniform(0.2, 2.0)
        bar = np.array([[x0 + d, y], [x1 - d, y], [x1 - d, y + r.uniform(3, 6)], [x0 + d, y + 4.5]])
        cv2.fillPoly(art, [cv.pts(bar)], tuple(float(v) for v in r.uniform(120, 250, 3)), cv2.LINE_AA, shift=4)
        S1._text(art, S1.word(s["words"][0]).upper(), cv.px((x0 + 3, y + 3.5)), s, r, pal["text"], 0.9)
    if s["text_box"]:
        yb = bot - r.uniform(12, 25)
        box = np.array([[x0 + d + 0.5, yb], [x1 - d - 0.5, yb], [x1 - d - 0.5, bot - d - 0.5], [x0 + d + 0.5, bot - d - 0.5]])
        cv2.fillPoly(art, [cv.pts(box)], tuple(float(v) for v in r.uniform(150, 245, 3)), cv2.LINE_AA, shift=4)
        for k in range(int(r.integers(1, 4))):
            S1._text(art, " ".join(S1.word(x) for x in s["words"][2:5]), cv.px((x0 + 3, yb + 3 + 3 * k)), s, r, (30, 30, 30), 0.6)
    if s["banner"]:
        _draw_banner(art, s, cv, r, inner_quad, border)
    return art


def _draw_banner(art, s, cv, r, inner_quad, border) -> None:
    bn = s["banner"]
    k = {"top": 0, "right": 1, "bottom": 2, "left": 3}[bn["edge"]]
    q_a = S1._inset(inner_quad, bn["depth"])
    q_b = S1._inset(inner_quad, bn["depth"] + bn["height"])
    a0, a1 = q_a[k], q_a[(k + 1) % 4]
    b0, b1 = q_b[k], q_b[(k + 1) % 4]
    f0, f1 = bn["span"]
    poly = np.array([a0 + f0 * (a1 - a0), a0 + f1 * (a1 - a0), b0 + f1 * (b1 - b0), b0 + f0 * (b1 - b0)])
    col = bn["bgr"]
    if de(col, border) < 12:
        col = contrasting(r, border, 12.0)
    cv2.fillPoly(art, [cv.pts(poly)], col, cv2.LINE_AA, shift=4)
    if bn["text"] and k in (0, 2):
        tc = (30, 30, 30) if np.mean(col) > 110 else (230, 230, 230)
        S1._text(art, "BASIC " + S1.word(s["words"][1]).upper(), cv.px(((poly[0][0] + poly[1][0]) / 2 - 10, poly[0][1] + bn["height"] * 0.7)),
                 s, r, tc, 1.0)


def render(s: dict) -> tuple[np.ndarray, dict]:
    """(page BGR uint8, truth). s must have been through resolve()."""
    r = np.random.default_rng(s["art_seed"])
    rr = np.random.default_rng(s["rest_seed"])
    mr = np.random.default_rng(s["mat_seed"])
    outer, inner = S1.card_lines(s)
    cw, ch = s["card_w"], s["card_h"]
    cv = S1.Canvas(int(math.ceil((cw - 2 * ORIGIN) * PPM)), int(math.ceil((ch - 2 * ORIGIN) * PPM)))
    c_out = geom.corners(outer)
    outer_quad = np.array([c_out["top"][0], c_out["top"][1], c_out["bottom"][1], c_out["bottom"][0]])
    border_c = s["border_bgr"]
    border = material(s["border_mat"], border_c, cv.h, cv.w, mr)
    if s["nonuni"] > 0:
        border += _noise_field(mr, cv.h, cv.w, 400, s["nonuni"])[..., None]
    text_col = (25, 25, 25) if bgr2lab(border_c)[0] > 50 else (235, 235, 235)
    if inner["left"] is not None:
        c_in = geom.corners(inner)
        inner_quad = np.array([c_in["top"][0], c_in["top"][1], c_in["bottom"][1], c_in["bottom"][0]])
        art = _art(s, cv, r, inner_quad, border_c)
        if s["family"] == "back":
            ov = np.zeros((cv.h, cv.w, 4), np.float32)
        else:
            ov = S1._overlay({**s, "family": "ood_colour_halftone" if s.get("vertical_text") else s["family"]},
                             {"text": text_col}, cv, r, inner_quad, outer_quad)
    else:
        inner_quad = None
        art = _art({**s, "bands": []}, cv, r, None, border_c)
        q = S1._inset(outer_quad, 4.0)
        if s["name_bar"] or s["banner"]:
            art = _art_decoys_full(s, cv, r, q, art, border_c)
        ov = np.zeros((cv.h, cv.w, 4), np.float32)
    A, t, (Wp, Hp) = scan_affine(s)
    Mt = np.hstack([A / PPM, (A @ (np.array([0.5, 0.5]) / PPM + ORIGIN) + t - 0.5)[:, None]])
    warp = lambda im: cv2.warpAffine(im, Mt, (Wp, Hp), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)  # noqa: E731
    border_w, art_w, ov_w = warp(border), warp(art), warp(ov)
    Ai = np.linalg.inv(A)
    xs = np.arange(Wp, dtype=np.float32) + 0.5 - t[0]
    ys = np.arange(Hp, dtype=np.float32) + 0.5 - t[1]
    X = (Ai[0, 0] * xs[None, :] + Ai[0, 1] * ys[:, None]).astype(np.float32)
    Y = (Ai[1, 0] * xs[None, :] + Ai[1, 1] * ys[:, None]).astype(np.float32)
    d_cut = S1._shape_dist(X, Y, outer, s["radius"])
    cut_cov = np.clip(0.5 + d_cut * PPM, 0, 1)
    if inner_quad is not None:
        d_in = S1._shape_dist(X, Y, inner, s["inner_radius"])
        soft = float(rr.uniform(1.0, 2.5)) if s["family"] == "back" else 1.0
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
    if s["halftone"]:
        ht = s["halftone"]
        scr = _screen(Hp, Wp, ht["period"], *ht["angles"])
        v = np.clip(card.mean(-1, keepdims=True) / 255.0, 0, 1)
        card = card * (1 + ht["amp"] * 4 * v * (1 - v) * scr[..., None])
    bg = np.full(3, s["bg_level"], np.float32)
    page = bg * (1 - cut_cov[..., None]) + np.clip(card, 0, 255) * cut_cov[..., None]
    page = _scanner(page, s, rr, Wp, Hp)
    truth = {"outer_mm": outer, "inner_mm": inner, "A": A, "t": t, "ppm": PPM, "edge_states": s["edge_states"],
             "expected": S1.expected(s), "occlusion": S1._occlusion(ov), "measure": geom.measure_lines(outer, inner)}
    if s["negative"] == "image_clip":
        k = int(rr.integers(0, 4))
        cut = int(s["margin_mm"] * PPM + rr.uniform(1, 6) * PPM)
        page = [page[:, cut:], page[:, :-cut], page[cut:], page[:-cut]][k]
        if k == 0:
            truth["t"] = t - np.array([cut, 0])
        elif k == 2:
            truth["t"] = t - np.array([0, cut])
    return page, truth


def _art_decoys_full(s, cv, r, q, art, border_c):
    s2 = {**s, "bands": [], "rules": [], "deco_frame": False, "text_box": False, "holo": False, "art_mats": []}
    top = q[0][1]
    x0, x1 = q[0][0], q[1][0]
    if s["name_bar"]:
        y = top + r.uniform(0.2, 2.0)
        bar = np.array([[x0, y], [x1, y], [x1, y + r.uniform(3, 6)], [x0, y + 4.5]])
        cv2.fillPoly(art, [cv.pts(bar)], tuple(float(v) for v in r.uniform(120, 250, 3)), cv2.LINE_AA, shift=4)
    if s["banner"]:
        _draw_banner(art, s2, cv, r, q, border_c)
    return art


def scan_affine(s: dict):
    """Card mm -> scan pixel-edge coordinates: rotation then a feed-direction (y) scale error, so A
    is affine (lines stay lines; truth transforms exactly)."""
    a = math.radians(s["scan_rot_deg"])
    A = np.diag([1.0, s.get("feed_scale", 1.0)]) @ (PPM * np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]))
    cw, ch = s["card_w"], s["card_h"]
    cs = np.array([[0, 0], [cw, 0], [cw, ch], [0, ch]]) @ A.T
    lo, hi = cs.min(0), cs.max(0)
    m = s["margin_mm"] * PPM
    Wp, Hp = int(math.ceil(hi[0] - lo[0] + 2 * m)), int(math.ceil(hi[1] - lo[1] + 2 * m))
    return A, -lo + m, (Wp, Hp)


def _scanner(page: np.ndarray, s: dict, r, Wp: int, Hp: int) -> np.ndarray:
    """Illumination, optical blur in linear light (separate x and y sigma), sensor noise, tone curve
    (gain, gamma, white balance, black-point clip), unsharp masking, streaks, dust, 8-bit, JPEG."""
    yy = np.linspace(-0.5, 0.5, Hp, dtype=np.float32)[:, None]
    xx = np.linspace(-0.5, 0.5, Wp, dtype=np.float32)[None, :]
    ramp = 1 - s["light"] * (0.5 + xx * math.cos(s["light_dir"]) + yy * math.sin(s["light_dir"]))
    ramp = ramp * (1 + s["light_wave"] * np.sin(2 * np.pi * (xx * r.uniform(1, 3) + yy * r.uniform(1, 3))))
    if s.get("blur_linear", True):
        # optical blur in linear light: moves the encoded 50% crossing of a high-contrast edge up
        # to about 40 um towards its dark side; whether the fi-7160 behaves so is not settled
        # (CARDEDGE_EXPERIMENT_2.md section 6), so half of the sides blur the encoded values instead
        lin = (np.clip(page, 0, 255) / 255.0) ** 2.2 * ramp[..., None]
        lin = cv2.GaussianBlur(lin, (0, 0), sigmaX=s["blur"][0], sigmaY=s["blur"][1])
        v = np.clip(lin, 0, None) ** (1 / 2.2) * 255.0
    else:
        v = cv2.GaussianBlur(np.clip(page, 0, 255) * ramp[..., None], (0, 0), sigmaX=s["blur"][0], sigmaY=s["blur"][1])
    v = v + s["noise"] * r.standard_normal(v.shape, dtype=np.float32)
    v = 255.0 * (np.clip(v * s["gain"], 0, 255) / 255.0) ** s["gamma"]
    v = v * np.array(s["wb"], np.float32)
    bp = s["black_pt"]
    v = (v - bp) * (255.0 / (255.0 - bp))
    amt, rad = s["sharpen"]
    if amt > 0:
        v = v + amt * (v - cv2.GaussianBlur(v, (0, 0), rad))
    for _ in range(s["streaks"]):
        x = int(r.integers(0, Wp))
        v[:, x:x + int(r.integers(1, 4))] += float(r.uniform(-8, 8))
    for _ in range(s["dust"]):
        c = (int(r.integers(0, Wp)), int(r.integers(0, Hp)))
        val = float(r.uniform(0, 60) if r.random() < 0.5 else r.uniform(190, 255))
        cv2.circle(v, c, int(r.integers(1, 4)), (val, val, val), -1, cv2.LINE_AA)
    out = np.clip(np.round(v), 0, 255).astype(np.uint8)
    if s["jpeg"]:
        ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, s["jpeg"]])
        out = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    return out


def lines_scan(truth: dict):
    return S1.lines_scan(truth)


def make(split: str, index: int, layout: str | None = None, stress: str | None = None, **force):
    s = resolve(spec(split, index, layout, stress, **force))
    page, truth = render(s)
    return s, page, truth
