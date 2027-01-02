"""
Experiment 2, phase B: why CardEdge-M0 does not transfer from synthetic to real scans.

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.forensics extract   # real + synthetic strips, native scanner stats
  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.forensics stats     # distributions, tables and plots
  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.forensics infer     # M0 intermediate outputs and interventions

Real inputs: read-only replay copies of the two development batches (22 cards scanned twice).
centering-v2's per-sample border widths are used only to locate the border region for
statistics; they are never treated as truth and nothing is trained on these scans.
Synthetic inputs: generator sides from the training split at indexes 900,000,000 and up (never
used by Experiment 1's stream, which stopped near 201,500). All outputs go to
~/pcs-private/cardedge/exp2/forensics (private: real strips stay out of Git).
"""

from __future__ import annotations

import argparse
import json
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

PRIV = Path("~/pcs-private/cardedge").expanduser()
OUT = PRIV / "exp2" / "forensics"
REPLAY = PRIV / "replay"
REAL_SETS = ("dev-141349", "dev-165012")
SYN_BASE = 900_000_000
SIDES = ("left", "right", "top", "bottom")


# ------------------------------------------------------------------ helpers

def immerkaer_sigma(x: np.ndarray) -> float:
    """Fast noise standard deviation estimate (Immerkaer 1996) of a 2-D array: a Laplacian-
    difference kernel that cancels linear structure; robust to slow gradients."""
    import cv2
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32)
    r = cv2.filter2D(x.astype(np.float32), -1, k)[1:-1, 1:-1]
    h, w = r.shape
    if h < 3 or w < 3:
        return float("nan")
    # robust version: median absolute response instead of the mean
    return float(math.sqrt(math.pi / 2) * np.median(np.abs(r)) / 6 * 1.2533)


def psd_1d(rows: np.ndarray, px_mm: float) -> tuple[np.ndarray, np.ndarray]:
    """Mean power spectrum along axis 1 of a 2-D array (rows detrended, Hann window).
    Returns (frequency in cycles/mm, power)."""
    x = rows.astype(np.float64)
    x = x - x.mean(axis=1, keepdims=True)
    n = x.shape[1]
    w = np.hanning(n)
    f = np.fft.rfftfreq(n, d=px_mm)
    p = (np.abs(np.fft.rfft(x * w, axis=1)) ** 2).mean(0) / (w ** 2).sum()
    return f, p


def esf(img_l: np.ndarray, line, normal_sign: float, along_range, half_px: float = 14.0, binw: float = 0.125):
    """Edge spread function by the slanted-edge method: every pixel within half_px of the line
    (scan pixel-edge coordinates), within along_range of the line's point, binned by signed
    distance (positive towards normal_sign * normal). Returns (distance bin centres, mean level)."""
    p, d = line
    d = np.asarray(d, float) / np.linalg.norm(d)
    n = np.array([-d[1], d[0]]) * normal_sign
    a0, a1 = along_range
    # bounding box of the region
    pts = [p + a * d + s * n for a in (a0, a1) for s in (-half_px, half_px)]
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    x0, x1 = max(0, int(min(xs)) - 1), min(img_l.shape[1], int(max(xs)) + 2)
    y0, y1 = max(0, int(min(ys)) - 1), min(img_l.shape[0], int(max(ys)) + 2)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1]
    cx, cy = xx + 0.5 - p[0], yy + 0.5 - p[1]
    dist = cx * n[0] + cy * n[1]
    along = cx * d[0] + cy * d[1]
    m = (np.abs(dist) <= half_px) & (along >= a0) & (along <= a1)
    if m.sum() < 200:
        return None
    b = np.floor((dist[m] + half_px) / binw).astype(int)
    nb = int(2 * half_px / binw)
    b = b.clip(0, nb - 1)
    s = np.bincount(b, weights=img_l[y0:y1, x0:x1][m].astype(np.float64), minlength=nb)
    c = np.bincount(b, minlength=nb)
    ok = c > 0
    centres = (np.arange(nb) + 0.5) * binw - half_px
    return centres[ok], s[ok] / c[ok]


def esf_metrics(x: np.ndarray, y: np.ndarray, lo_rng=(-10, -5), hi_rng=(5, 10)) -> dict | None:
    """10-90% width (px), overshoot above the high plateau and undershoot below the low plateau
    (fractions of the step), MTF50 (cycles/px) from the LSF of a smoothed ESF."""
    lo_m = (x >= lo_rng[0]) & (x <= lo_rng[1])
    hi_m = (x >= hi_rng[0]) & (x <= hi_rng[1])
    if lo_m.sum() < 5 or hi_m.sum() < 5:
        return None
    lo, hi = float(np.median(y[lo_m])), float(np.median(y[hi_m]))
    step = hi - lo
    if abs(step) < 5:
        return None
    z = (y - lo) / step
    # smooth lightly (the bins are 1/8 px) and find crossings nearest 0
    k = np.ones(5) / 5
    zs = np.convolve(z, k, mode="same")
    core = (x > -6) & (x < 6)
    xc, zc = x[core], zs[core]

    def cross(level):
        idx = np.where((zc[:-1] < level) & (zc[1:] >= level))[0]
        if not len(idx):
            return None
        i = idx[np.argmin(np.abs(xc[idx]))]
        t = (level - zc[i]) / max(1e-9, zc[i + 1] - zc[i])
        return float(xc[i] + t * (xc[i + 1] - xc[i]))
    c10, c90 = cross(0.1), cross(0.9)
    width = (c90 - c10) if (c10 is not None and c90 is not None) else None
    over = float(zs[(x > 0) & (x < hi_rng[0])].max() - 1) if ((x > 0) & (x < hi_rng[0])).any() else None
    under = float(-zs[(x < 0) & (x > lo_rng[1])].min()) if ((x < 0) & (x > lo_rng[1])).any() else None
    # MTF from the LSF (derivative of the ESF resampled to 1/8 px)
    xi = np.arange(-8, 8, 0.125)
    zi = np.interp(xi, x, zs)
    lsf = np.gradient(zi) * np.hanning(len(zi))
    mtf = np.abs(np.fft.rfft(lsf))
    mtf = mtf / max(1e-12, mtf[0])
    f = np.fft.rfftfreq(len(lsf), d=0.125)
    below = np.where(mtf < 0.5)[0]
    mtf50 = float(f[below[0]]) if len(below) else None
    return {"width_px": width, "overshoot": over, "undershoot": under, "mtf50_cyc_px": mtf50, "step": step,
            "lo": lo, "hi": hi, "mtf_at_0.25": float(np.interp(0.25, f, mtf)), "mtf_at_0.4": float(np.interp(0.4, f, mtf))}


def _inner_from_v2(v2: dict, side: str, fr) -> tuple[float, float] | None:
    """centering-v2's used border-width samples on one side as a strip line v = a + b u
    (region location for statistics only, never truth)."""
    from app.services.cardedge import strips as S
    b = (v2.get("borders") or {}).get(side) or {}
    smp = [s for s in b.get("samples") or [] if s.get("state") == "used" and s.get("mm") is not None]
    if len(smp) < 4:
        return None
    at = np.array([s["at"] for s in smp])
    mm = np.array([s["mm"] for s in smp])
    u = S.U0 + at * fr.length_mm / S.MM_PER_PX
    v = S.V0 + mm / S.MM_PER_PX
    A = np.stack([np.ones_like(u), u], 1)
    coef, *_ = np.linalg.lstsq(A, v, rcond=None)
    return float(coef[0]), float(coef[1])


def _lab_of(bgr: np.ndarray) -> np.ndarray:
    import cv2
    return cv2.cvtColor((np.clip(bgr, 0, 255) / 255.0).astype(np.float32), cv2.COLOR_BGR2LAB)


def _oriented(ln, fr):
    """(line with its point nearest the start corner and direction along the strip, normal sign
    so positive distance points into the card)."""
    p, e = ln
    e = np.asarray(e, float) / np.linalg.norm(e)
    if e @ fr.d < 0:
        e = -e
    nsign = 1.0 if (np.array([-e[1], e[0]]) @ fr.n) > 0 else -1.0
    return (p + ((fr.C - p) @ e) * e, e), nsign


def _native(img: np.ndarray, fr, outer_ab, inner_ab, ppm: float) -> dict:
    """Native 600 DPI statistics of one edge: outer and inner ESF (slanted edge), border noise
    (Immerkaer on L) and the border's power spectrum along the edge."""
    from app.services.cardedge import strips as S
    L = _lab_of(img.astype(np.float32))[..., 0]
    out = {}
    length_px = fr.length_px
    a_rng = (0.2 * length_px, 0.8 * length_px)
    e = esf(L, *_oriented(fr.line_to_scan(*outer_ab), fr), a_rng)
    if e is not None:
        out["outer_esf"] = [e[0].tolist(), e[1].tolist()]
        out["outer_esf_m"] = esf_metrics(*e)
    if inner_ab is not None:
        e2 = esf(L, *_oriented(fr.line_to_scan(*inner_ab), fr), a_rng, half_px=10.0)
        if e2 is not None:
            out["inner_esf"] = [e2[0].tolist(), e2[1].tolist()]
            out["inner_esf_m"] = esf_metrics(*e2, lo_rng=(-9, -5), hi_rng=(5, 9))
        # border band at native resolution, resampled along the edge at 1 scan px steps (the
        # strip frame is near axis-aligned: rotation under 3 degrees), 0.35 mm inside the outer
        # line to 0.3 mm before the inner line
        w_mm = (inner_ab[0] + inner_ab[1] * S.U0 + 0.5 * fr.length_mm / S.MM_PER_PX * inner_ab[1]
                - outer_ab[0] - outer_ab[1] * (S.U0 + 0.5 * fr.length_mm / S.MM_PER_PX)) * S.MM_PER_PX
        if w_mm > 1.0:
            import cv2
            step_u = 1.0 / fr.s                    # one scan pixel in strip units
            us = np.arange(S.U0 + 0.15 * fr.length_mm / S.MM_PER_PX, S.U0 + 0.85 * fr.length_mm / S.MM_PER_PX, step_u)
            vs_rel = np.arange(0.35 / S.MM_PER_PX, (w_mm - 0.3) / S.MM_PER_PX, step_u)
            vo = outer_ab[0] + outer_ab[1] * us
            V = vo[None, :] + vs_rel[:, None]
            U = np.broadcast_to(us[None, :], V.shape)
            P = fr.to_scan(U, V)
            # nearest-pixel sampling (no interpolation: noise and halftone are not smoothed)
            X = np.clip(np.floor(P[..., 0]).astype(int), 0, L.shape[1] - 1)
            Y = np.clip(np.floor(P[..., 1]).astype(int), 0, L.shape[0] - 1)
            band = L[Y, X]
            bgr_band = img[Y, X].astype(np.float32)
            out["border_noise_L"] = immerkaer_sigma(band)
            out["border_noise_bgr"] = [immerkaer_sigma(bgr_band[..., c]) for c in range(3)]
            f, p = psd_1d(band, 25.4 / 600)
            out["border_psd_native"] = [f.tolist(), p.tolist()]
            # background noise outside the outer edge: 0.4 to 0.9 mm outside
            vb = np.arange(-0.9 / S.MM_PER_PX, -0.4 / S.MM_PER_PX, step_u)
            Vb = vo[None, :] + vb[:, None]
            Pb = fr.to_scan(np.broadcast_to(us[None, :], Vb.shape), Vb)
            Xb = np.clip(np.floor(Pb[..., 0]).astype(int), 0, L.shape[1] - 1)
            Yb = np.clip(np.floor(Pb[..., 1]).astype(int), 0, L.shape[0] - 1)
            bg = img[Yb, Xb].astype(np.float32)
            out["bg_noise_bgr"] = [immerkaer_sigma(bg[..., c]) for c in range(3)]
            out["bg_level_bgr"] = [float(np.median(bg[..., c])) for c in range(3)]
            del cv2
    return out


def _frame_dict(fr) -> dict:
    return {"side": fr.side, "C": fr.C.tolist(), "d": fr.d.tolist(), "n": fr.n.tolist(), "s": fr.s,
            "length_px": fr.length_px}


def frame_from(d: dict):
    from app.services.cardedge import strips as S
    return S.Frame(d["side"], np.array(d["C"]), np.array(d["d"]), np.array(d["n"]), d["s"], d["length_px"])


def _extract_one(args) -> dict:
    import cv2
    cv2.setNumThreads(1)
    from app.services.cardedge import strips as S
    from training.cardedge import sample, synth
    kind = args[0]
    if kind == "real":
        set_name, rec, path = args[1:4]
        img = cv2.imread(path)
        v2 = rec["v2"]
        meta = {"kind": "real", "set": set_name, "id": rec["id"], "name": rec["name"], "card_set": rec.get("set"),
                "side": rec["side"], "print_layout": rec.get("print_layout")}
        g, frames = sample.geometry(img)
        truth_lines = None
    else:
        _, idx = args
        r = sample.build("train", SYN_BASE + idx)
        s = r["spec"]
        meta = {"kind": "synthetic", "index": SYN_BASE + idx, "family": s["family"], "side": s["side"],
                "negative": s["negative"], "blur_px": s["blur_px"], "noise": s["noise"], "jpeg": s["jpeg"]}
        if "x" not in r:
            return {"meta": {**meta, "geometry": r["geometry"]}}
        img = r["page"]
        frames = r["frames"]
        g = {"status": "ok", "ppm": r["g"]["ppm"]}
        truth_lines = r["lines"]
        meta["st_in_share"] = [float((r["st_in"][k] == 1).mean()) for k in range(4)]
        meta["st_in"] = r["st_in"].tolist()
    meta["geometry"] = g["status"]
    if frames is None:
        return {"meta": meta}
    img_f = img.astype(np.float32)
    bgr = np.stack([S.sample_bgr(img_f, frames[sd]) for sd in SIDES])          # (4, D, A, 3)
    _, valid = S.extract(img, frames)
    meta["ppm"] = g["ppm"]
    meta["frames"] = {sd: _frame_dict(frames[sd]) for sd in SIDES}
    meta["valid"] = valid.tolist()
    edges = {}
    for k, sd in enumerate(SIDES):
        fr = frames[sd]
        if truth_lines is not None:
            oa = tuple(map(float, truth_lines[k, 0]))
            ia = None if np.isnan(truth_lines[k, 1, 0]) else tuple(map(float, truth_lines[k, 1]))
        else:
            oa = (S.V0, 0.0)                     # production outer line sits at v = V0 by construction
            ia = _inner_from_v2(v2, sd, fr)
        e = {"outer": oa, "inner": ia}
        try:
            e.update(_native(img, fr, oa, ia, g["ppm"]))
        except Exception as ex:                  # a statistic must never stop the extraction
            e["native_error"] = repr(ex)
        edges[sd] = e
    meta["edges"] = edges
    return {"meta": meta, "bgr": bgr.astype(np.float32 if kind == "real" and args[-1:] == ("f32",) else np.float16)}


def extract_real32(workers: int) -> None:
    """Exact float32 strips of the development and M10 sides for evaluation (the float16 copies
    used for the statistics differ by up to 0.125 of a level, enough to flip one borderline axis)."""
    for kind, names in (("real32", REAL_SETS), ("m1032", ("val-112351", "val-113415", "val-135613"))):
        jobs = []
        for name in names:
            d = REPLAY / name
            cards = {c["id"]: c for c in json.loads((d / "set.json").read_text())["cards"]}
            for line in (d / "results.jsonl").read_text().splitlines():
                rec = json.loads(line)
                jobs.append(("real", name, rec, cards[rec["id"]][rec["side"]], "f32"))
        metas, strips = [], []
        with ProcessPoolExecutor(workers) as ex:
            for res in ex.map(_extract_one, jobs, chunksize=1):
                res["meta"]["row"] = len(strips) if "bgr" in res else None
                metas.append(res["meta"])
                if "bgr" in res:
                    strips.append(res["bgr"])
        np.save(OUT / f"strips_{kind}.npy", np.stack(strips))
        (OUT / f"meta_{kind}.json").write_text(json.dumps(metas))
        print(kind, len(metas), "sides,", len(strips), "with strips")


def extract_m10(workers: int) -> None:
    """Strips of the 16 M10 cards (historical regression evidence only; read-only replay copies)."""
    jobs = []
    for name in ("val-112351", "val-113415", "val-135613"):
        d = REPLAY / name
        cards = {c["id"]: c for c in json.loads((d / "set.json").read_text())["cards"]}
        for line in (d / "results.jsonl").read_text().splitlines():
            rec = json.loads(line)
            jobs.append(("real", name, rec, cards[rec["id"]][rec["side"]]))
    metas, strips = [], []
    with ProcessPoolExecutor(workers) as ex:
        for res in ex.map(_extract_one, jobs, chunksize=1):
            res["meta"]["kind"] = "m10"
            res["meta"]["row"] = len(strips) if "bgr" in res else None
            metas.append(res["meta"])
            if "bgr" in res:
                strips.append(res["bgr"])
    np.save(OUT / "strips_m10.npy", np.stack(strips))
    (OUT / "meta_m10.json").write_text(json.dumps(metas))
    print("m10", len(metas), "sides,", len(strips), "with strips")


def extract(n_syn: int, workers: int) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = []
    for name in REAL_SETS:
        d = REPLAY / name
        cards = {c["id"]: c for c in json.loads((d / "set.json").read_text())["cards"]}
        for line in (d / "results.jsonl").read_text().splitlines():
            rec = json.loads(line)
            jobs.append(("real", name, rec, cards[rec["id"]][rec["side"]]))
    jobs += [("synthetic", i) for i in range(n_syn)]
    metas, strips = {"real": [], "synthetic": []}, {"real": [], "synthetic": []}
    with ProcessPoolExecutor(workers) as ex:
        for res in ex.map(_extract_one, jobs, chunksize=2):
            k = res["meta"]["kind"]
            res["meta"]["row"] = len(strips[k]) if "bgr" in res else None
            metas[k].append(res["meta"])
            if "bgr" in res:
                strips[k].append(res["bgr"])
    for k in metas:
        np.save(OUT / f"strips_{k}.npy", np.stack(strips[k]))
        (OUT / f"meta_{k}.json").write_text(json.dumps(metas[k]))
        print(k, len(metas[k]), "sides,", len(strips[k]), "with strips")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["extract", "extract-m10", "extract-real32", "stats", "infer"])
    ap.add_argument("--n-syn", type=int, default=400)
    ap.add_argument("--workers", type=int, default=30)
    a = ap.parse_args()
    if a.cmd == "extract":
        extract(a.n_syn, a.workers)
    elif a.cmd == "extract-m10":
        extract_m10(a.workers)
    elif a.cmd == "extract-real32":
        extract_real32(a.workers)
    elif a.cmd == "stats":
        from training.cardedge import forensics_stats
        forensics_stats.main()
    else:
        from training.cardedge import forensics_infer
        forensics_infer.main()
