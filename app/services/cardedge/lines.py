"""
From network outputs to eight lines, a measurement and its uncertainty (CARDEDGE_DESIGN.md
section 3, steps 4 to 6; numpy and OpenCV only).

1. Decode each column: probabilities over 128 depth bins plus "absent"; position by soft-argmax in
   a +-8 bin window around the peak; window mass; spread; weight = visibility x (1 - p_absent) x
   window mass (outer edge: no visibility term).
2. Robust weighted line per edge over the columns between 10% and 90% of the edge.
3. Optional deterministic refinement at the full 600 DPI resolution: in each supported column a
   sub-pixel step search within +-0.3 mm of the fitted line (the half-departure from the colour
   on the outer side towards the colour on the inner side, centering-v2's convention), accepted
   only where a step of the expected contrast exists; the line is refitted. A refinement that
   moves the line by more than 0.15 mm is not used; the network line is kept with added
   uncertainty and the event is reported.
4. Uncertainty per line position: the least-squares covariance from the residuals, inflated for
   correlated residuals along the edge (adjacent columns share receptive fields and image
   features, so n columns are not n independent measurements), plus a systematic floor; all
   scaled by a temperature T calibrated on synthetic validation. Ratios propagate widths by
   geom.ratio_sigma. Uncertainty is never reduced because adjacent columns agree: agreement of
   correlated columns is discounted by the measured autocorrelation.
"""

from __future__ import annotations

import math
from typing import Optional

import cv2
import numpy as np

from app.services.cardedge import geom, strips as S

NBINS, ABSENT, WINDOW = 128, 128, 8
MIN_WEIGHT = 0.5              # a column supports a line when its weight is at least this
MIN_COLS = 12                 # supported columns needed in the span (7.7 mm of edge)
MIN_PER_HALF = 3
MIN_SUPPORT_SHARE = 0.20      # ... and at least this share of the span's columns (as v2's agreement share)
MIN_WIDTH_MM = 0.30           # a printed border narrower than this anywhere along the edge: miscut, abstain
ABSENT_SHARE = 0.5            # more than this share of span columns "absent": no printed border
MAX_RESID_MM = 0.15           # robust residual spread above this: no single straight edge
SYS_MM = 0.012                # systematic floor per line position (1 sigma), before temperature
REFINE_WIN_MM = 0.30
REFINE_MAX_MOVE_MM = 0.15
REFINE_MIN_STEP = 8.0         # CIELAB units between the two sides of an accepted step
MAX_UNCERTAINTY_PTS = 4.0     # as centering-v2
MAX_COLOR_MISMATCH = 22.0     # as centering-v2: CIELAB distance between opposite border colours


def softmax(x: np.ndarray, axis: int) -> np.ndarray:
    e = np.exp(x - x.max(axis=axis, keepdims=True))
    return e / e.sum(axis=axis, keepdims=True)


def decode(logits: np.ndarray) -> dict:
    """logits (129, N) -> per column pos (bins), mass, p_abs, spread (bins)."""
    p = softmax(logits.astype(np.float64), 0)
    depth = logits[:NBINS].astype(np.float64)
    k = depth.argmax(0)
    offs = np.arange(-WINDOW, WINDOW + 1)[:, None]
    idx = k[None, :] + offs
    ok = (idx >= 0) & (idx < NBINS)
    idc = idx.clip(0, NBINS - 1)
    lw = np.where(ok, np.take_along_axis(depth, idc, 0), -1e4)
    pw = softmax(lw, 0)
    c = idc + 0.5
    pos = (pw * c).sum(0)
    spread = np.sqrt((pw * (c - pos) ** 2).sum(0))
    mass = (np.take_along_axis(p[:NBINS], idc, 0) * ok).sum(0)
    return {"pos": pos, "mass": mass, "p_abs": p[ABSENT], "spread": spread}


def t975(nu: float) -> float:
    """Student-t 97.5% quantile (Cornish-Fisher expansion; within 1% for nu >= 2)."""
    z = 1.959964
    nu = max(nu, 1.0)
    return z + (z ** 3 + z) / (4 * nu) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * nu ** 2) \
        + (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / (384 * nu ** 3)


def autocorr_inflation(r: np.ndarray) -> tuple[float, float]:
    """(variance inflation, effective sample size) of correlated residuals along the edge, from
    an AR(1) model: lag-1 autocorrelation with the small-sample bias correction
    phi ~ phi_hat + (1 + 3 phi_hat) / n, inflation (1 + phi) / (1 - phi). Validated against
    Monte Carlo in training/cardedge/tests/test_lines.py."""
    n = len(r)
    r = r - r.mean()
    v = float(r @ r)
    if n < 8 or v <= 0:
        return 1.0, float(n)
    ph = float(r[:-1] @ r[1:]) / v
    ph = float(np.clip(ph + (1 + 3 * ph) / n, 0.0, 0.95))
    infl = (1 + ph) / (1 - ph)
    return infl, n / infl


def fit_line(u: np.ndarray, v: np.ndarray, w: np.ndarray) -> Optional[dict]:
    """Robust weighted line v = a + b (u - u0) with u0 the weighted mean of u. Returns a, b, u0,
    cov (2x2, residual-based, correlation-inflated), robust residual sigma, inflation, the kept
    mask, or None with fewer than MIN_COLS points."""
    keep = w > 0
    if keep.sum() < MIN_COLS:
        return None
    for _ in range(4):
        uw, vw, ww = u[keep], v[keep], w[keep]
        u0 = float((ww * uw).sum() / ww.sum())
        X = np.stack([np.ones_like(uw), uw - u0], 1)
        XtW = X.T * ww
        beta = np.linalg.solve(XtW @ X, XtW @ vw)
        res_all = v - (beta[0] + beta[1] * (u - u0))
        rs = 1.4826 * np.median(np.abs(res_all[keep] - np.median(res_all[keep]))) + 1e-6
        new = (w > 0) & (np.abs(res_all) <= max(3 * rs, 0.5))          # 0.5 bins = 0.04 mm floor
        if new.sum() < MIN_COLS or (new == keep).all():
            break
        keep = new
    uw, vw, ww = u[keep], v[keep], w[keep]
    u0 = float((ww * uw).sum() / ww.sum())
    X = np.stack([np.ones_like(uw), uw - u0], 1)
    wn = ww / ww.mean()
    XtW = X.T * wn
    A = XtW @ X
    beta = np.linalg.solve(A, XtW @ vw)
    res = vw - X @ beta
    dof = max(1, len(vw) - 2)
    s2 = float((wn * res ** 2).sum() / dof)
    infl, neff = autocorr_inflation(res[np.argsort(uw)])
    # a 95% interval of 1.96 sigma assumes many independent samples; with few effective ones
    # the Student-t quantile is wider: fold the ratio into the covariance
    tq = (t975(max(1.0, neff - 2)) / 1.959964) ** 2
    cov = np.linalg.inv(A) * s2 * infl * tq
    return {"a": float(beta[0]), "b": float(beta[1]), "u0": u0, "cov": cov, "resid_bins": float(rs),
            "inflation": infl * tq, "n_eff": neff, "n": int(keep.sum()), "keep": keep}


def pos_var(f: dict, u: float) -> float:
    """Variance (bins^2) of a fitted line's position at u, with the systematic floor."""
    return geom.line_position_var(f["cov"], u - f["u0"]) + (SYS_MM / S.MM_PER_PX) ** 2


def at(f: dict, u) -> np.ndarray:
    return f["a"] + f["b"] * (np.asarray(u, float) - f["u0"])


# ------------------------------------------------------------------ refinement

def _profiles(img_f: np.ndarray, fr: S.Frame, u_cols: np.ndarray, v_lo: np.ndarray, n: int, step: float) -> np.ndarray:
    """Lab profiles (cols, n, 3) along the depth axis, starting at v_lo per column, spaced by
    step strip pixels, averaged over 4 lines across each column's 0.64 mm."""
    offs = np.array([-3.0, -1.0, 1.0, 3.0])
    v = v_lo[:, None] + step * np.arange(n)[None, :]                        # (C, n)
    uu = u_cols[:, None, None] + offs[None, None, :]                        # (C, 1, 4)
    vv = np.broadcast_to(v[:, :, None], (len(u_cols), n, 4))
    P = fr.to_scan(np.broadcast_to(uu, vv.shape), vv)                       # (C, n, 4, 2)
    X = (P[..., 0] - 0.5).astype(np.float32).reshape(len(u_cols), -1)
    Y = (P[..., 1] - 0.5).astype(np.float32).reshape(len(u_cols), -1)
    smp = cv2.remap(img_f, X, Y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    smp = smp.reshape(len(u_cols), n, 4, 3).mean(2)
    lab = cv2.cvtColor((np.clip(smp, 0, 255) / 255.0).astype(np.float32), cv2.COLOR_BGR2LAB)
    return lab


def refine_line(img_f: np.ndarray, fr: S.Frame, f: dict, u_cols: np.ndarray, v_floor: float) -> dict:
    """Sub-pixel step positions (bins) at the given columns near the fitted line f. v_floor:
    the outer side's sampling must stay deeper than this (strip v), so the colour on the outer
    side of an inner edge is the border and not the background."""
    step = 0.25 * (25.4 / 600) / S.MM_PER_PX          # a quarter of a scan pixel, in strip pixels
    side_mm = (0.30, 0.60)
    win = REFINE_WIN_MM / S.MM_PER_PX
    lo_b, hi_b = side_mm[1] / S.MM_PER_PX, side_mm[0] / S.MM_PER_PX
    vc = at(f, u_cols)
    v_lo = vc - win - lo_b
    n = int(math.ceil(2 * (win + lo_b) / step)) + 1
    prof = _profiles(img_f, fr, u_cols, v_lo, n, step)
    v = v_lo[:, None] + step * np.arange(n)[None, :]
    out = np.full(len(u_cols), np.nan)
    for j in range(len(u_cols)):
        vj, pj = v[j], prof[j]
        ob = (vj >= max(vc[j] - lo_b, v_floor)) & (vj <= vc[j] - hi_b)
        ib = (vj >= vc[j] + hi_b) & (vj <= vc[j] + lo_b)
        if ob.sum() < 3 or ib.sum() < 3:
            continue
        B, I = np.median(pj[ob], 0), np.median(pj[ib], 0)
        D = I - B
        mag = float(np.linalg.norm(D))
        if mag < REFINE_MIN_STEP:
            continue
        proj = (pj - B) @ D / mag ** 2
        w = (vj >= vc[j] - win) & (vj <= vc[j] + win)
        idx = np.where(w)[0]
        cr = [i for i in idx[1:] if proj[i - 1] < 0.5 <= proj[i]]
        if not cr:
            continue
        i = min(cr, key=lambda i: abs(vj[i] - vc[j]))
        t = (0.5 - proj[i - 1]) / max(1e-6, proj[i] - proj[i - 1])
        out[j] = vj[i - 1] + t * step
    return {"pos": out}


# ------------------------------------------------------------------ measurement

def _span_cols(fr: S.Frame) -> np.ndarray:
    a = fr.column_along_mm()
    L = fr.length_mm
    return fr.column_valid() & (a >= geom.SPAN[0] * L) & (a <= geom.SPAN[1] * L)


def edge_lines(outputs: dict, frames: dict) -> dict:
    """Network lines (no refinement) per side: {side: {"outer": fit, "inner": fit or None,
    "why": reason when the inner line is not available, "support": (f0, f1), columns}}."""
    res = {}
    for k, side in enumerate(geom.SIDES):
        fr = frames[side]
        u = fr.column_u()
        span = _span_cols(fr)
        do = decode(outputs["outer"][k])
        di = decode(outputs["inner"][k])
        vis = 1.0 / (1.0 + np.exp(-outputs["vis"][k].astype(np.float64)))
        w_out = np.where(span, (1 - do["p_abs"]) * do["mass"], 0.0)
        w_out[w_out < MIN_WEIGHT] = 0.0
        e = {"decoded_outer": do, "decoded_inner": di, "vis": vis, "span": span}
        e["outer"] = fit_line(u, do["pos"], w_out)
        w_in = np.where(span, vis * (1 - di["p_abs"]) * di["mass"], 0.0)
        w_in[w_in < MIN_WEIGHT] = 0.0
        e["w_in"] = w_in
        absent_share = float((di["p_abs"][span] > 0.5).mean()) if span.any() else 1.0
        e["absent_share"] = absent_share
        if absent_share > ABSENT_SHARE:
            e["inner"], e["why"] = None, f"no printed border ({absent_share:.0%} of columns predict none)"
        else:
            f = fit_line(u, di["pos"], w_in)
            if f is None:
                e["inner"], e["why"] = None, f"too few supported columns ({int((w_in > 0).sum())})"
            else:
                used = f["keep"]
                uu = u[used]
                mid = u[span].mean()
                halves = ((uu < mid).sum(), (uu >= mid).sum())
                share = f["n"] / max(1, int(span.sum()))
                if min(halves) < MIN_PER_HALF:
                    e["inner"], e["why"] = None, "support only in one half of the edge"
                elif share < MIN_SUPPORT_SHARE:
                    e["inner"], e["why"] = None, f"too little of the edge supports one line ({share:.0%} of columns)"
                elif f["resid_bins"] * S.MM_PER_PX > MAX_RESID_MM:
                    e["inner"], e["why"] = None, f"edge varies by {f['resid_bins'] * S.MM_PER_PX:.2f} mm (no single edge)"
                else:
                    e["inner"] = f
                    L = fr.length_mm
                    a = (uu - S.U0) * S.MM_PER_PX / L
                    e["support"] = (float(a.min()), float(a.max()))
        if e["outer"] is None:
            e["why_outer"] = "outer edge not supported"
        res[side] = e
    return res


def refine(img: np.ndarray, frames: dict, el: dict) -> dict:
    """Refined copies of the fitted lines (see module docstring, step 3)."""
    img_f = img.astype(np.float32) if img.dtype != np.float32 else img
    out = {}
    for side, e in el.items():
        fr = frames[side]
        u = fr.column_u()
        r = dict(e)
        r["refine"] = {}
        for part in ("outer", "inner"):
            f = e.get(part)
            if f is None:
                continue
            cols = np.where(f["keep"])[0]
            floor = -1e9 if part == "outer" else (at(e["outer"], u[cols]).max() + 0.2 / S.MM_PER_PX if e.get("outer") else -1e9)
            rp = refine_line(img_f, fr, f, u[cols], floor)["pos"]
            ok = ~np.isnan(rp)
            info = {"accepted": int(ok.sum()), "tried": len(cols)}
            if ok.sum() < MIN_COLS:
                info["used"] = False
                info["why"] = "too few steps found"
                r["refine"][part] = info
                continue
            g = fit_line(u[cols][ok], rp[ok], np.ones(int(ok.sum())))
            if g is None:
                info["used"] = False
                r["refine"][part] = info
                continue
            um = u[e["span"]].mean()
            move = float(abs(at(g, um) - at(f, um))) * S.MM_PER_PX
            info["move_mm"] = move
            if move > REFINE_MAX_MOVE_MM:
                info["used"] = False
                info["why"] = f"refinement moved the line {move:.2f} mm: network line kept"
                f2 = dict(f)
                f2["extra_var"] = (move / 2 / S.MM_PER_PX) ** 2
                r[part] = f2
            else:
                info["used"] = True
                g["keep"] = f["keep"]
                r[part] = g
            r["refine"][part] = info
        out[side] = r
    return out


def border_colours(strips: np.ndarray, el: dict) -> dict:
    """Median CIELAB colour of each printed border, between 0.3 mm inside the outer line and
    0.2 mm outside the inner line, over the columns that support the inner line (None when the
    border is narrower than 0.6 mm or has no line)."""
    out = {}
    for k, side in enumerate(geom.SIDES):
        e = el.get(side) or {}
        fo, fi = e.get("outer"), e.get("inner")
        if fo is None or fi is None:
            out[side] = None
            continue
        cols = np.where(fi["keep"])[0]
        vals = []
        for c in cols:
            u = S.COL * c + S.COL / 2
            v0 = int(math.ceil(at(fo, u) + 0.3 / S.MM_PER_PX))
            v1 = int(math.floor(at(fi, u) - 0.2 / S.MM_PER_PX))
            if v1 - v0 < 2 or v0 < 0 or v1 > S.DEPTH:
                continue
            blk = strips[k][:, v0:v1, S.COL * c:S.COL * (c + 1)].reshape(3, -1).astype(np.float64)
            vals.append(np.median(blk, axis=1))
        if len(vals) < 3:
            out[side] = None
            continue
        m = np.median(np.array(vals), axis=0)
        out[side] = [float(m[0] * S.NORM[1] + S.NORM[0]), float(m[1] * S.NORM[1]), float(m[2] * S.NORM[1])]
    return out


def _var(f: dict, u: float) -> float:
    return pos_var(f, u) + f.get("extra_var", 0.0)


def measure(el: dict, frames: dict, ppm: float, temperature: float = 1.0,
            max_unc: float = MAX_UNCERTAINTY_PTS, strips: Optional[np.ndarray] = None) -> dict:
    """Ratios, local centering, tilt and uncertainties from fitted lines (network or refined).
    With the strips, opposite borders must also match in colour (centering-v2's rule): a miscut
    whose printed border is gone shows the inner frame band as its outermost print."""
    outer, inner, support = {}, {}, {}
    for side, e in el.items():
        fr = frames[side]
        if e.get("outer") is not None:
            f = e["outer"]
            outer[side] = fr.line_to_scan(f["a"] - f["b"] * f["u0"], f["b"])
        if e.get("inner") is not None:
            f = e["inner"]
            inner[side] = fr.line_to_scan(f["a"] - f["b"] * f["u0"], f["b"])
            support[side] = e["support"]
    res = {"axes": {}, "lines_scan": {"outer": outer, "inner": inner}}
    if len(outer) < 4:
        for ax in geom.AXES:
            res["axes"][ax] = {"status": "abstained", "why": "outer edge not supported"}
        return res
    mm = lambda ln: (ln[0] / ppm, ln[1])                           # noqa: E731
    m = geom.measure_lines({k: mm(v) for k, v in outer.items()},
                           {k: (mm(inner[k]) if k in inner else None) for k in geom.SIDES}, support)
    res["geom"] = m
    T = temperature
    cols = border_colours(strips, el) if strips is not None else {}
    res["border_lab"] = cols
    for ax, (a, b) in geom.AXES.items():
        miss = [s for s in (a, b) if s not in inner]
        if miss:
            res["axes"][ax] = {"status": "abstained",
                               "why": "; ".join(f"{s}: {el[s].get('why', 'not measured')}" for s in miss)}
            continue
        g = m["axes"][ax]
        if g["status"] != "ok":
            res["axes"][ax] = {"status": "abstained", "why": f"measured span {g['status']}"}
            continue
        # the synthetic truth's validity rule, applied to the predicted lines: a printed border
        # that comes within MIN_WIDTH_MM of the cut anywhere between the corners is a miscut
        o_mm = {k: mm(v) for k, v in outer.items()}
        cs = geom.corners({k: geom.orient(v, k) for k, v in o_mm.items()})
        narrow = []
        for sd in (a, b):
            L = geom.edge_length(cs[sd])
            w = geom.width_at(geom.orient(o_mm[sd], sd), mm(inner[sd]), cs[sd][0], np.linspace(0, L, 45), sd)
            if w.min() < MIN_WIDTH_MM:
                narrow.append(f"{sd} {w.min():.2f} mm")
        if narrow:
            res["axes"][ax] = {"status": "abstained", "why": "printed border reaches the cut (miscut): " + ", ".join(narrow)}
            continue
        ca, cb = cols.get(a), cols.get(b)
        if ca and cb and float(np.linalg.norm(np.array(ca) - np.array(cb))) > MAX_COLOR_MISMATCH:
            res["axes"][ax] = {"status": "abstained", "why": f"{a} and {b} borders differ in colour "
                                                            f"(dE {np.linalg.norm(np.array(ca) - np.array(cb)):.0f}): probably different printed features"}
            continue
        f0, f1 = g["span"]
        sig = {}
        for key, frac in (("mid", (f0 + f1) / 2), ("end0", f0), ("end1", f1)):
            ss = []
            for s in (a, b):
                fr = frames[s]
                u = S.U0 + frac * fr.length_mm / S.MM_PER_PX
                ss.append(math.sqrt(_var(el[s]["outer"], u) + _var(el[s]["inner"], u)) * S.MM_PER_PX * T)
            sig[key] = ss
        wa, wb = g["widths_mm"]
        u_avg = 2 * geom.ratio_sigma(wa, wb, *sig["mid"])
        end = "end0" if g["worst_end"] == 0 else "end1"
        la = g["local_first_pct"][g["worst_end"]]
        # widths at the worst end (the local ratio there is la): propagate with that end's sigmas
        tot = wa + wb
        wa_e, wb_e = la / 100 * tot, (1 - la / 100) * tot
        u_worst = 2 * geom.ratio_sigma(wa_e, wb_e, *sig[end])
        r = {"first_pct": g["first_pct"], "uncertainty_pts": u_avg, "worst_local_pct": g["worst_local_pct"],
             "worst_uncertainty_pts": u_worst, "widths_mm": g["widths_mm"], "span": g["span"],
             "sigma_mm": sig["mid"]}
        if u_avg > max_unc:
            res["axes"][ax] = {"status": "abstained", "why": f"uncertainty +-{u_avg:.1f} points is too large", **r}
            continue
        res["axes"][ax] = {"status": "measured", **r}
    res["tilt"] = m["tilt"]
    return res
