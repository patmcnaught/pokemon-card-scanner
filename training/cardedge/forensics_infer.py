"""
Experiment 2 forensics: CardEdge-M0's intermediate outputs on real and synthetic strips, and
inference-only interventions (run through `forensics infer`). Exploratory: no intervention here is a
valid production preprocessing, and safety thresholds are unchanged (decoding as in Experiment 1,
network lines, T from Experiment 1's calibration).

Per intervention and group: axes measured, the reason each inner edge was rejected, and the
per-column quantities the decoder uses (p_absent, visibility, window mass, weight >= 0.5).
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from training.cardedge.forensics import OUT, PRIV, SIDES, frame_from

T_NET = 0.11199241850296461
CKPT = PRIV / "checkpoints" / "exp1" / "best.pt"


def load_model(ckpt=CKPT, in_ch: int = 3):
    import torch
    from training.cardedge import model as M
    m = M.CardEdgeM0()
    m.load_state_dict(torch.load(ckpt, map_location="cpu")["model"])
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    return m.to(dev).eval(), dev


def run(model, dev, x: np.ndarray) -> dict:
    """x (N, 4, C, D, A) -> outputs per side as numpy, batched over strips."""
    import torch
    n = x.shape[0]
    flat = x.reshape((-1,) + x.shape[2:])
    outs = {"outer": [], "inner": [], "vis": []}
    with torch.no_grad():
        for j in range(0, len(flat), 32):
            o, i, v = model(torch.from_numpy(np.ascontiguousarray(flat[j:j + 32])).float().to(dev))
            outs["outer"].append(o.cpu().numpy())
            outs["inner"].append(i.cpu().numpy())
            outs["vis"].append(v.cpu().numpy())
    return {k: np.concatenate(v).reshape((n, 4) + v[0].shape[1:]) for k, v in outs.items()}


# ------------------------------------------------------------------ interventions (BGR or Lab)

def to_lab_norm(bgr: np.ndarray) -> np.ndarray:
    """(4, D, A, 3) BGR -> (4, 3, D, A) normalised Lab, as strips.to_lab."""
    from app.services.cardedge import strips as S
    return np.stack([S.to_lab(b) for b in bgr])


def _region_masks(meta: dict, k: int):
    """Strip row masks (D,) for background and per column border bands (approximate)."""
    from app.services.cardedge import strips as S
    e = meta["edges"][SIDES[k]]
    vo = e["outer"][0]
    return np.arange(S.DEPTH) + 0.5 < vo - 1.5


def iv_none(bgr, meta, rng):
    return to_lab_norm(bgr)


def iv_gray(bgr, meta, rng):
    x = to_lab_norm(bgr)
    x[:, 1:] = 0.0
    return x


def iv_zero_L(bgr, meta, rng):
    x = to_lab_norm(bgr)
    x[:, 0] = 0.0
    return x


def iv_blur(bgr, meta, rng, s=1.2):
    import cv2
    return to_lab_norm(np.stack([cv2.GaussianBlur(b.astype(np.float32), (0, 0), s) for b in bgr]))


def iv_median(bgr, meta, rng):
    import cv2
    return to_lab_norm(np.stack([cv2.medianBlur(np.clip(b, 0, 255).astype(np.uint8), 5).astype(np.float32) for b in bgr]))


def iv_noise(bgr, meta, rng, sd=1.6):
    """Synthetic-like noise at strip resolution (sensor noise sd 1 to 5 at 600 DPI, reduced about
    twofold by the 2x2 strip box filter) and a lifted background as in the generator."""
    out = bgr.astype(np.float32).copy()
    for k in range(4):
        bgm = _region_masks(meta, k)
        lvl = rng.uniform(0, 14)
        out[k][bgm] = np.maximum(out[k][bgm], lvl)
    out += rng.normal(0, sd, out.shape).astype(np.float32)
    return to_lab_norm(out)


def iv_bg_lift(bgr, meta, rng):
    out = bgr.astype(np.float32).copy()
    for k in range(4):
        bgm = _region_masks(meta, k)
        out[k][bgm] = np.maximum(out[k][bgm], 6.0) + rng.normal(0, 1.5, out[k][bgm].shape)
    return to_lab_norm(out)


def iv_back_recolour(bgr, meta, rng):
    """Backs only: shift every pixel inside the card by the Lab offset that moves the real back
    border median to the synthetic back border median (L 19.5, a 15.5, b -40.8); polarity and
    texture are kept. Fronts unchanged."""
    x = to_lab_norm(bgr)
    if meta["side"] != "back":
        return x
    return _recolour(x, meta, (19.5, 15.5, -40.8))


def iv_back_template(bgr, meta, rng):
    """Backs only: recolour to the synthetic back border and also reverse the inner polarity
    (interior made darker than the border by the real contrast): what the generator drew."""
    x = iv_back_recolour(bgr, meta, rng)
    if meta["side"] != "back":
        return x
    from app.services.cardedge import strips as S
    for k in range(4):
        e = meta["edges"][SIDES[k]]
        if e["inner"] is None:
            continue
        u = np.arange(S.ALONG) + 0.5
        vi = e["inner"][0] + e["inner"][1] * u
        rows = np.arange(S.DEPTH)[:, None] + 0.5
        inside = rows > vi[None, :]
        L = x[k, 0]
        bL = (19.5 - 50) / 30
        L[inside] = bL - 0.6 * (L[inside] - bL).clip(0)          # darker than the border, 60% of the step
    return x


def iv_front_silver_recolour(bgr, meta, rng):
    """Fronts with near-neutral light borders: shift to the synthetic silver median (L 74.5,
    a -0.8, b -3.7)."""
    x = to_lab_norm(bgr)
    if meta["side"] != "front":
        return x
    return _recolour(x, meta, (74.5, -0.84, -3.65), only_neutral=True)


def _recolour(x, meta, target, only_neutral=False):
    from app.services.cardedge import strips as S
    for k in range(4):
        e = meta["edges"][SIDES[k]]
        if e["inner"] is None:
            continue
        u = np.arange(S.NCOL) * S.COL + S.COL / 2
        vo = e["outer"][0]
        vi = e["inner"][0] + e["inner"][1] * u
        v0, v1 = int(math.ceil(vo + 4)), int(math.floor(np.median(vi) - 3))
        if v1 - v0 < 3:
            continue
        blk = x[k, :, v0:v1, 80:-80].reshape(3, -1)
        med = np.median(blk, axis=1) * 30 + np.array([50, 0, 0])
        if only_neutral and (math.hypot(med[1], med[2]) > 14 or med[0] < 55):
            continue
        off = (np.array(target) - med) / 30
        card = np.arange(S.DEPTH) + 0.5 >= vo - 0.5
        x[k][:, card] += off[:, None, None]
    return x


INTERVENTIONS = {"none": iv_none, "grayscale (a=b=0)": iv_gray, "zero L (colour only)": iv_zero_L,
                 "blur 1.2 px": iv_blur, "median 5x5": iv_median, "synthetic-like noise + background": iv_noise,
                 "background lifted to 6 + noise": iv_bg_lift, "backs recoloured to synthetic back": iv_back_recolour,
                 "backs recoloured + polarity reversed": iv_back_template,
                 "silver recoloured to synthetic silver": iv_front_silver_recolour}


# ------------------------------------------------------------------ synthetic-direction interventions

def sv_none(bgr, meta, rng):
    return to_lab_norm(bgr)


def sv_clean(bgr, meta, rng):
    """Synthetic made real-like in noise and background: 3x3 median denoise inside the card,
    background set to 0 (the clipped fi-7160 black)."""
    import cv2
    out = np.stack([cv2.medianBlur(np.clip(b, 0, 255).astype(np.uint8), 3).astype(np.float32) for b in bgr])
    for k in range(4):
        vo = meta["edges"][SIDES[k]]["outer"][0]
        rows = np.arange(out.shape[1]) + 0.5 < vo - 1.0
        out[k][rows] = 0.0
    return to_lab_norm(out)


def sv_bg_zero(bgr, meta, rng):
    out = bgr.astype(np.float32).copy()
    for k in range(4):
        vo = meta["edges"][SIDES[k]]["outer"][0]
        rows = np.arange(out.shape[1]) + 0.5 < vo - 1.0
        out[k][rows] = 0.0
    return to_lab_norm(out)


def sv_halftone(bgr, meta, rng):
    """A halftone-like rosette (two screens, periods 0.17 and 0.15 mm seen through the strip's box
    filter as moire) multiplied into everything inside the card, amplitude 8% of the level."""
    out = bgr.astype(np.float32).copy()
    D, A = out.shape[1:3]
    yy, xx = np.mgrid[0:D, 0:A].astype(np.float32)
    th1, th2 = rng.uniform(0, np.pi), rng.uniform(0, np.pi)
    p1, p2 = rng.uniform(1.8, 2.6), rng.uniform(1.8, 2.6)          # strip px (aliased screen)
    pat = (np.cos(2 * np.pi * (xx * np.cos(th1) + yy * np.sin(th1)) / p1) +
           np.cos(2 * np.pi * (xx * np.cos(th2) + yy * np.sin(th2)) / p2)) / 2
    for k in range(4):
        vo = meta["edges"][SIDES[k]]["outer"][0]
        card = (np.arange(D) + 0.5 >= vo)[:, None]
        out[k] *= np.where(card, 1 + 0.08 * pat, 1.0)[..., None]
    return to_lab_norm(out)


def sv_back_dark(bgr, meta, rng):
    """Synthetic backs with the real back's lightness: border moved to L 2.3 (a 16, b -31) by a
    Lab offset inside the card; fronts unchanged."""
    x = to_lab_norm(bgr)
    if meta.get("family") != "back":
        return x
    return _recolour(x, meta, (2.3, 16.3, -31.1))


SYN_INTERVENTIONS = {"none": sv_none, "background set to 0": sv_bg_zero, "denoised + background 0 (real-like)": sv_clean,
                     "halftone-like texture": sv_halftone, "backs darkened to real back lightness": sv_back_dark}


# ------------------------------------------------------------------ evaluation of one intervention

def decode_side(outs: dict, meta: dict, x_lab: np.ndarray) -> dict:
    from app.services.cardedge import lines as LN
    frames = {sd: frame_from(meta["frames"][sd]) for sd in SIDES}
    el = LN.edge_lines(outs, frames)
    m = LN.measure(el, frames, meta["ppm"], T_NET, strips=x_lab)
    col = {}
    for k, sd in enumerate(SIDES):
        e = el[sd]
        span = e["span"]
        di = e["decoded_inner"]
        do = e["decoded_outer"]
        col[sd] = {"p_abs_in": float(np.mean(di["p_abs"][span])), "share_abs_in": float(np.mean(di["p_abs"][span] > 0.5)),
                   "vis": float(np.mean(e["vis"][span])), "mass_in": float(np.mean(di["mass"][span])),
                   "w_in_ok": float(np.mean(e["w_in"][span] >= 0.5)), "p_abs_out": float(np.mean(do["p_abs"][span])),
                   "why": e.get("why"), "outer_ok": e.get("outer") is not None,
                   "inner_v_mid": None if e.get("inner") is None else float(LN.at(e["inner"], np.mean(np.where(span)[0]) * 8 + 4))}
    return {"axes": {ax: {"status": a["status"], "why": a.get("why"), "first_pct": a.get("first_pct")} for ax, a in m["axes"].items()},
            "cols": col}


def _reason(why: str | None) -> str:
    if why is None:
        return "line found"
    for key in ("no printed border", "too few supported", "one half", "too little", "varies"):
        if key in why:
            return key
    return why[:30]


def evaluate(kind: str, ivs: dict, model, dev, limit: int | None = None) -> dict:
    metas = json.loads((OUT / f"meta_{kind}.json").read_text())
    X = np.load(OUT / f"strips_{kind}.npy", mmap_mode="r")
    metas = [m for m in metas if m.get("row") is not None][:limit]
    res = {}
    for name, fn in ivs.items():
        rng = np.random.default_rng(0)
        xs = np.stack([fn(np.asarray(X[m["row"]], np.float32), m, rng) for m in metas])
        outs = run(model, dev, xs)
        per = []
        for j, m in enumerate(metas):
            o = {k: v[j] for k, v in outs.items()}
            per.append({"meta_i": j, **decode_side(o, m, xs[j])})
        res[name] = per
        print(kind, name, "done", flush=True)
    return {"metas": metas, "res": res}


def group_of(m: dict) -> str:
    if m["kind"] == "real":
        return f"{m['set']} {m['side']}"
    return m["family"]


def summarise(ev: dict, kind: str) -> dict:
    metas = ev["metas"]
    out = {}
    for name, per in ev["res"].items():
        g = defaultdict(lambda: {"sides": 0, "axes_measured": 0, "axes": 0, "edges": 0, "reasons": Counter(),
                                 "p_abs_in": [], "share_abs_in": [], "vis": [], "w_in_ok": [], "p_abs_out": [], "outer_ok": 0})
        for p in per:
            m = metas[p["meta_i"]]
            for key in (group_of(m), f"ALL {kind}", f"ALL {kind} {m['side']}"):
                s = g[key]
                s["sides"] += 1
                for ax, a in p["axes"].items():
                    s["axes"] += 1
                    s["axes_measured"] += a["status"] == "measured"
                for sd, c in p["cols"].items():
                    if kind == "synthetic" and np.mean(np.array(m["st_in"][SIDES.index(sd)]) == 1) < 0.4:
                        continue
                    s["edges"] += 1
                    s["reasons"][_reason(c["why"])] += 1
                    for kk in ("p_abs_in", "share_abs_in", "vis", "w_in_ok", "p_abs_out"):
                        s[kk].append(c[kk])
                    s["outer_ok"] += c["outer_ok"]
        out[name] = {k: {"sides": v["sides"], "axes_measured": v["axes_measured"], "axes": v["axes"], "edges": v["edges"],
                         "reasons": dict(v["reasons"]), "outer_ok": v["outer_ok"],
                         **{kk: float(np.mean(v[kk])) if v[kk] else None for kk in ("p_abs_in", "share_abs_in", "vis", "w_in_ok", "p_abs_out")}}
                     for k, v in sorted(g.items())}
    return out


def main():
    model, dev = load_model()
    ev_r = evaluate("real", INTERVENTIONS, model, dev)
    sr = summarise(ev_r, "real")
    ev_s = evaluate("synthetic", SYN_INTERVENTIONS, model, dev, limit=240)
    ss = summarise(ev_s, "synthetic")
    (OUT / "infer_real.json").write_text(json.dumps({"summary": sr, "per": ev_r["res"]}, default=str))
    (OUT / "infer_synthetic.json").write_text(json.dumps({"summary": ss, "per": ev_s["res"]}, default=str))
    for title, S_ in (("REAL", sr), ("SYNTHETIC", ss)):
        print(f"\n######## {title}")
        for name, groups in S_.items():
            print(f"== {name}")
            for gname, v in groups.items():
                if title == "SYNTHETIC" and not gname.startswith("ALL") and gname not in ("back", "modern_silver", "textured", "energy"):
                    continue
                print(f"   {gname:28s} axes {v['axes_measured']:3d}/{v['axes']:3d}  edges {v['edges']:3d}  p_abs_in {v['p_abs_in']:.2f} "
                      f"share_abs {v['share_abs_in']:.2f} vis {v['vis']:.2f} w_ok {v['w_in_ok']:.2f} p_abs_out {v['p_abs_out']:.2f} "
                      f"outer_ok {v['outer_ok']}  reasons {v['reasons']}")


# ------------------------------------------------------------------ texture transplant (added after the first run)

def _border_mask(meta, k, D, A):
    from app.services.cardedge import strips as S
    e = meta["edges"][SIDES[k]]
    if e["inner"] is None:
        return None
    u = np.arange(A) + 0.5
    vo = e["outer"][0] + e["outer"][1] * u
    vi = e["inner"][0] + e["inner"][1] * u
    rows = np.arange(D)[:, None] + 0.5
    return (rows > vo[None, :] + 1.0) & (rows < vi[None, :] - 0.5)


def _mosaic(rng, D, A, cell_px, grey: bool, dark: bool = False):
    """Voronoi-cell mosaic (real holo borders look like this at strip resolution)."""
    import cv2
    n = int(D * A / cell_px ** 2)
    pts = np.stack([rng.uniform(0, A, n), rng.uniform(0, D, n)], 1).astype(np.float32)
    idx = np.zeros((D, A), np.int32)
    # nearest seed by brute force on a coarse grid is slow; use cv2 distance transform labels
    seeds = np.full((D, A), 255, np.uint8)
    seeds[pts[:, 1].astype(int).clip(0, D - 1), pts[:, 0].astype(int).clip(0, A - 1)] = 0
    _, lab = cv2.distanceTransformWithLabels(seeds, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    base = (rng.uniform(15, 60, (lab.max() + 1, 1)) if dark else rng.uniform(90, 230, (lab.max() + 1, 1)))
    col = np.repeat(base, 3, 1) if grey else np.clip(base + rng.normal(0, 25, (lab.max() + 1, 3)), 0, 255)
    img = col[lab].astype(np.float32)
    if dark:        # sparkles
        sp = rng.random((D, A)) < 0.01
        img[sp] = rng.uniform(150, 255)
    return img


def sv_mosaic(bgr, meta, rng):
    out = bgr.astype(np.float32).copy()
    D, A = out.shape[1:3]
    for k in range(4):
        m = _border_mask(meta, k, D, A)
        if m is None:
            continue
        mos = _mosaic(rng, D, A, rng.uniform(6, 16), grey=rng.random() < 0.5)
        out[k][m] = mos[m]
    return to_lab_norm(out)


def sv_dark_sparkle(bgr, meta, rng):
    out = bgr.astype(np.float32).copy()
    D, A = out.shape[1:3]
    for k in range(4):
        m = _border_mask(meta, k, D, A)
        if m is None:
            continue
        mos = _mosaic(rng, D, A, rng.uniform(6, 16), grey=True, dark=True)
        out[k][m] = mos[m]
    return to_lab_norm(out)


def main_texture():
    model, dev = load_model()
    ivs = {"none": sv_none, "mosaic holo border": sv_mosaic, "dark sparkle border": sv_dark_sparkle}
    ev = evaluate("synthetic", ivs, model, dev, limit=240)
    ss = summarise(ev, "synthetic")
    (OUT / "infer_synthetic_texture.json").write_text(json.dumps({"summary": ss}, default=str))
    for name, groups in ss.items():
        v = groups["ALL synthetic"]
        print(f"{name:22s} axes {v['axes_measured']}/{v['axes']} p_abs_in {v['p_abs_in']:.2f} vis {v['vis']:.2f} reasons {v['reasons']}")
