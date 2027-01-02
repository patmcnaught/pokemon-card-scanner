"""
Experiment 2 forensics: quantitative real-versus-synthetic comparison of edge strips
(run through `forensics stats`). Inputs and outputs are private (~/pcs-private/cardedge/exp2/forensics).

Regions per strip column (strip v units, 0.08 mm): background 0.15 to 0.7 mm outside the outer line;
border 0.32 mm inside the outer line to 0.24 mm before the inner line; interior 0.32 to 2.0 mm past
the inner line. Synthetic lines are the truth; real inner lines come from centering-v2's used
samples and only locate the regions (edges without them are left out of border statistics).
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from training.cardedge.forensics import OUT, SIDES


def lab(bgr: np.ndarray) -> np.ndarray:
    import cv2
    return cv2.cvtColor((np.clip(bgr.astype(np.float32), 0, 255) / 255.0), cv2.COLOR_BGR2LAB)


def real_class(side: str, border_lab, tex: float) -> str:
    if side == "back":
        return "real back"
    L, a, b = border_lab
    C = math.hypot(a, b)
    if tex > 4.0:
        return "real front textured"
    if L < 35:
        return "real front dark"
    if b > 25:
        return "real front yellow"
    if C < 14 and L >= 55:
        return "real front silver/white"
    return "real front other"


def strip_stats(x_bgr: np.ndarray, outer_ab, inner_ab, valid_cols: np.ndarray) -> dict | None:
    """Statistics of one strip (DEPTH, ALONG, 3 float BGR)."""
    from app.services.cardedge import strips as S
    if inner_ab is None:
        return None
    L = lab(x_bgr)
    u = np.arange(S.NCOL) * S.COL + S.COL / 2
    vo = outer_ab[0] + outer_ab[1] * u
    vi = inner_ab[0] + inner_ab[1] * u
    width = (vi - vo) * S.MM_PER_PX
    cols = np.where(valid_cols & (width > 1.0))[0]
    # keep away from the rounded corners
    cols = cols[(cols > 8) & (cols < valid_cols.sum() - 8)]
    if len(cols) < 20:
        return None
    bg, bo, it, prof_o, prof_i = [], [], [], [], []
    tex = []
    for c in cols:
        sl = slice(c * S.COL, (c + 1) * S.COL)
        v_o, v_i = vo[c], vi[c]
        r_bg = slice(max(0, int(v_o - 0.7 / 0.08)), int(v_o - 0.15 / 0.08))
        r_bo = slice(int(math.ceil(v_o + 4)), int(math.floor(v_i - 3)))
        r_it = slice(int(math.ceil(v_i + 4)), min(S.DEPTH, int(v_i + 25)))
        if r_bo.stop - r_bo.start < 3 or r_it.stop - r_it.start < 3:
            continue
        bg.append(np.median(L[r_bg, sl].reshape(-1, 3), 0))
        blk = L[r_bo, sl]
        bo.append(np.median(blk.reshape(-1, 3), 0))
        it.append(np.median(L[r_it, sl].reshape(-1, 3), 0))
        tex.append(blk[..., 0] - blk[..., 0].mean())
        # edge profiles of L across the outer and the inner line, resampled at 0.25 strip px around each
        vv = np.arange(-10, 10.01, 0.25)
        colL = L[:, sl, 0].mean(1)
        prof_o.append(np.interp(v_o + vv, np.arange(S.DEPTH) + 0.5, colL))
        prof_i.append(np.interp(v_i + vv, np.arange(S.DEPTH) + 0.5, colL))
    if len(bo) < 15:
        return None
    bo, it, bg = np.array(bo), np.array(it), np.array(bg)
    texv = float(np.sqrt(np.mean(np.concatenate([t.ravel() ** 2 for t in tex]))))
    # border nonuniformity along the edge (slow changes) vs within-column texture
    b_med = np.median(bo, 0)
    # power spectrum of the border's L along the edge at strip resolution (0.08 mm)
    rows = []
    c0, c1 = cols.min(), cols.max()
    v_lo = int(math.ceil(vo[cols].max() + 4))
    v_hi = int(math.floor(vi[cols].min() - 3))
    if v_hi - v_lo >= 3 and (c1 - c0) * S.COL >= 256:
        band = L[v_lo:v_hi, c0 * S.COL:c1 * S.COL, 0]
        f = np.fft.rfftfreq(band.shape[1], d=S.MM_PER_PX)
        xw = (band - band.mean(1, keepdims=True)) * np.hanning(band.shape[1])
        p = (np.abs(np.fft.rfft(xw, axis=1)) ** 2).mean(0) / (np.hanning(band.shape[1]) ** 2).sum()
        # common frequency grid
        fg = np.linspace(0.05, 6.2, 124)
        rows = np.interp(fg, f, p).tolist()
    d_in = np.linalg.norm(np.median(it, 0) - b_med)
    return {"border_lab": b_med.tolist(), "interior_lab": np.median(it, 0).tolist(), "bg_lab": np.median(bg, 0).tolist(),
            "border_L_sd_along": float(np.std(bo[:, 0])), "border_tex_L": texv,
            "dE_inner": float(d_in), "dL_inner": float(np.median(it[:, 0]) - b_med[0]),
            "dL_outer": float(b_med[0] - np.median(bg[:, 0])),
            "width_mm": float(np.median(width[cols])), "psd_strip": rows,
            "prof_outer": np.median(np.array(prof_o), 0).tolist(), "prof_inner": np.median(np.array(prof_i), 0).tolist(),
            "interior_tex_L": float(np.median([np.std(L[int(vi[c] + 4):min(128, int(vi[c] + 25)), c * 8:(c + 1) * 8, 0]) for c in cols]))}


def collect() -> list[dict]:
    rows = []
    for kind in ("real", "synthetic"):
        metas = json.loads((OUT / f"meta_{kind}.json").read_text())
        X = np.load(OUT / f"strips_{kind}.npy", mmap_mode="r")
        for m in metas:
            if m.get("row") is None:
                continue
            xs = np.asarray(X[m["row"]], np.float32)
            valid = np.array(m["valid"], bool)
            for k, sd in enumerate(SIDES):
                e = m["edges"][sd]
                if kind == "synthetic":
                    st = np.array(m["st_in"][k])
                    if (st == 1).mean() < 0.4:
                        continue                          # occluded, absent or clipped edges
                st_ = strip_stats(xs[k], e["outer"], e["inner"], valid[k])
                if st_ is None:
                    continue
                cls = real_class(m["side"], st_["border_lab"], st_["border_tex_L"]) if kind == "real" else m["family"]
                nat = {kk: e.get(kk) for kk in ("outer_esf_m", "inner_esf_m", "border_noise_L", "border_noise_bgr",
                                                 "bg_noise_bgr", "bg_level_bgr", "border_psd_native")}
                rows.append({"kind": kind, "cls": cls, "side": m["side"], "edge": sd, "name": m.get("name"), "set": m.get("set"),
                             "id": m.get("id") or m.get("index"), **st_, **nat})
    return rows


def q(x, p):
    x = [v for v in x if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return float(np.percentile(x, p)) if x else None


def summarise(rows: list[dict]) -> dict:
    g = defaultdict(list)
    for r in rows:
        g[r["cls"]].append(r)
        g["ALL " + r["kind"]].append(r)
    out = {}
    for cls, rs in sorted(g.items()):
        Ls = [r["border_lab"][0] for r in rs]
        C = [math.hypot(*r["border_lab"][1:]) for r in rs]
        out[cls] = {
            "n_edges": len(rs),
            "border_L_p10_50_90": [q(Ls, 10), q(Ls, 50), q(Ls, 90)],
            "border_C_p10_50_90": [q(C, 10), q(C, 50), q(C, 90)],
            "border_a_med": q([r["border_lab"][1] for r in rs], 50), "border_b_med": q([r["border_lab"][2] for r in rs], 50),
            "bg_L_med": q([r["bg_lab"][0] for r in rs], 50),
            "dL_outer_med": q([r["dL_outer"] for r in rs], 50),
            "dE_inner_p10_50_90": [q([r["dE_inner"] for r in rs], p) for p in (10, 50, 90)],
            "dL_inner_med": q([r["dL_inner"] for r in rs], 50),
            "frac_inner_lighter": float(np.mean([r["dL_inner"] > 0 for r in rs])),
            "border_tex_L_p50_90": [q([r["border_tex_L"] for r in rs], 50), q([r["border_tex_L"] for r in rs], 90)],
            "border_L_sd_along_med": q([r["border_L_sd_along"] for r in rs], 50),
            "interior_tex_L_med": q([r["interior_tex_L"] for r in rs], 50),
            "width_mm_p10_50_90": [q([r["width_mm"] for r in rs], p) for p in (10, 50, 90)],
            "outer_esf_width_px_med": q([(r["outer_esf_m"] or {}).get("width_px") for r in rs], 50),
            "outer_esf_overshoot_med": q([(r["outer_esf_m"] or {}).get("overshoot") for r in rs], 50),
            "outer_mtf50_med": q([(r["outer_esf_m"] or {}).get("mtf50_cyc_px") for r in rs], 50),
            "outer_mtf_0.25_med": q([(r["outer_esf_m"] or {}).get("mtf_at_0.25") for r in rs], 50),
            "inner_esf_width_px_med": q([(r["inner_esf_m"] or {}).get("width_px") for r in rs], 50),
            "inner_esf_overshoot_med": q([(r["inner_esf_m"] or {}).get("overshoot") for r in rs], 50),
            "inner_mtf_0.25_med": q([(r["inner_esf_m"] or {}).get("mtf_at_0.25") for r in rs], 50),
            "border_noise_L_med": q([r["border_noise_L"] for r in rs], 50),
            "bg_noise_med": q([np.mean(r["bg_noise_bgr"]) if r.get("bg_noise_bgr") else None for r in rs], 50),
            "bg_level_med": q([np.mean(r["bg_level_bgr"]) if r.get("bg_level_bgr") else None for r in rs], 50),
        }
    return out


def psd_bands(rows: list[dict]) -> dict:
    """Native-resolution border spectrum: share of power above 3 cycles/mm and the peak-to-median
    ratio in the halftone band 4 to 10 cycles/mm."""
    out = defaultdict(list)
    for r in rows:
        p = r.get("border_psd_native")
        if not p:
            continue
        f, pw = np.array(p[0]), np.array(p[1])
        tot = pw[f > 0.2].sum()
        hi = pw[f > 3].sum()
        band = pw[(f >= 4) & (f <= 10)]
        out[r["cls"]].append((hi / max(tot, 1e-12), float(band.max() / max(np.median(band), 1e-12)) if len(band) else None))
    return {k: {"hf_share_med": q([a for a, _ in v], 50), "halftone_peak_ratio_med": q([b for _, b in v], 50), "n": len(v)}
            for k, v in sorted(out.items())}


def plots(rows: list[dict]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    real = [r for r in rows if r["kind"] == "real"]
    syn = [r for r in rows if r["kind"] == "synthetic"]
    fig, ax = plt.subplots(1, 3, figsize=(17, 5.2))
    fams = sorted({r["cls"] for r in syn})
    cmap = plt.get_cmap("tab10")
    for i, f in enumerate(fams):
        rs = [r for r in syn if r["cls"] == f]
        ax[0].scatter([r["border_lab"][1] for r in rs], [r["border_lab"][2] for r in rs], s=8, alpha=0.5, color=cmap(i % 10), label=f"syn {f}")
        ax[1].scatter([r["border_lab"][0] for r in rs], [r["interior_lab"][0] for r in rs], s=8, alpha=0.4, color=cmap(i % 10))
    for cls, mk in (("real back", "s"), ("real front silver/white", "^"), ("real front textured", "D"), ("real front yellow", "v"),
                    ("real front dark", "X"), ("real front other", "P")):
        rs = [r for r in real if r["cls"] == cls]
        if not rs:
            continue
        ax[0].scatter([r["border_lab"][1] for r in rs], [r["border_lab"][2] for r in rs], s=40, marker=mk, color="black",
                      facecolors="none" if mk != "X" else "black", label=cls)
        ax[1].scatter([r["border_lab"][0] for r in rs], [r["interior_lab"][0] for r in rs], s=40, marker=mk, color="black",
                      facecolors="none" if mk != "X" else "black")
    ax[0].set_xlabel("border a*"); ax[0].set_ylabel("border b*"); ax[0].set_title("Border colour (CIELAB a*, b*)")
    ax[0].legend(fontsize=6, ncol=2)
    ax[1].plot([0, 100], [0, 100], color="grey", lw=0.5)
    ax[1].set_xlabel("border L*"); ax[1].set_ylabel("interior L* (0.3 to 2 mm past inner edge)"); ax[1].set_title("Lightness across the inner edge")
    # texture
    for i, f in enumerate(fams):
        rs = [r for r in syn if r["cls"] == f]
        ax[2].scatter([r["border_tex_L"] for r in rs], [r["interior_tex_L"] for r in rs], s=8, alpha=0.4, color=cmap(i % 10))
    ax[2].scatter([r["border_tex_L"] for r in real], [r["interior_tex_L"] for r in real], s=30, marker="o", facecolors="none", color="black", label="real")
    ax[2].set_xscale("log"); ax[2].set_yscale("log")
    ax[2].set_xlabel("border texture (L* sd within columns)"); ax[2].set_ylabel("interior texture (L* sd)"); ax[2].set_title("Texture at strip resolution")
    ax[2].legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / "fig_colour_texture.png", dpi=110)
    plt.close(fig)
    # spectra and profiles
    fig, ax = plt.subplots(1, 3, figsize=(17, 4.8))
    fg = np.linspace(0.05, 6.2, 124)
    for kind, col in (("real", "black"), ("synthetic", "tab:orange")):
        ps = [np.array(r["psd_strip"]) for r in rows if r["kind"] == kind and r["psd_strip"]]
        if ps:
            ax[0].loglog(fg, np.median(ps, 0), color=col, label=f"{kind} (n={len(ps)})")
        nat = [r["border_psd_native"] for r in rows if r["kind"] == kind and r.get("border_psd_native")]
        if nat:
            fgn = np.linspace(0.2, 11.8, 233)
            P = np.median([np.interp(fgn, n[0], n[1]) for n in nat], 0)
            ax[1].loglog(fgn, P, color=col, label=kind)
    ax[0].set_xlabel("cycles/mm"); ax[0].set_title("Border L* power along the edge (strip, 0.08 mm)"); ax[0].legend()
    ax[1].set_xlabel("cycles/mm"); ax[1].set_title("Border L* power along the edge (native 600 DPI)"); ax[1].legend()
    vv = np.arange(-10, 10.01, 0.25) * 0.08
    for kind, col in (("real", "black"), ("synthetic", "tab:orange")):
        for r in [r for r in rows if r["kind"] == kind][:400]:
            p = np.array(r["prof_outer"])
            lo, hi = p[:20].mean(), p[-20:].mean()
            if abs(hi - lo) > 5:
                ax[2].plot(vv, (p - lo) / (hi - lo), color=col, alpha=0.05)
    ax[2].set_xlim(-0.5, 0.5); ax[2].set_ylim(-0.3, 1.5)
    ax[2].set_xlabel("mm from the outer line"); ax[2].set_title("Outer edge profiles, strip resolution (black real, orange synthetic)")
    fig.tight_layout()
    fig.savefig(OUT / "fig_spectra_profiles.png", dpi=110)
    plt.close(fig)


def main():
    rows = collect()
    summ = summarise(rows)
    bands = psd_bands(rows)
    (OUT / "stats_rows.json").write_text(json.dumps(rows))
    (OUT / "stats_summary.json").write_text(json.dumps({"by_class": summ, "native_spectrum": bands}, indent=1))
    plots(rows)
    keys = ["n_edges", "border_L_p10_50_90", "border_C_p10_50_90", "border_a_med", "border_b_med", "dE_inner_p10_50_90",
            "dL_inner_med", "frac_inner_lighter", "border_tex_L_p50_90", "interior_tex_L_med", "outer_esf_width_px_med",
            "outer_esf_overshoot_med", "outer_mtf_0.25_med", "inner_esf_width_px_med", "inner_mtf_0.25_med",
            "border_noise_L_med", "bg_noise_med", "bg_level_med", "width_mm_p10_50_90"]
    for cls, s in summ.items():
        print(f"== {cls}")
        print("   " + "; ".join(f"{k}={_fmt(s[k])}" for k in keys))
    print("native spectrum:", json.dumps(bands))


def _fmt(v):
    if isinstance(v, list):
        return "[" + ",".join(_fmt(x) for x in v) + "]"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)
