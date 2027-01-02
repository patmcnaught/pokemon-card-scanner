"""
From a rendered synthetic side to network inputs and per-column truth (M12 Experiment 0).

The geometry comes from the production path (card_geometry -> lines_in_original -> strips), so
training sees the same strip frames, including geometry errors, as evaluation and inference.
A side whose geometry abstains yields no strips; the count is reported, never hidden.

Per edge and column (140 columns of 0.64 mm):
  t_out, t_in   true depth (strip v, 0.08 mm units) of the outer and inner line at the column centre
  m_out         outer truth usable: inside the edge, away from the rounded corners
  st_in         inner state: 0 ignore (padding, corner zones), 1 present and visible,
                2 present but occluded (text or art within 0.3 mm), 3 absent (borderless side,
                or clipped by the cut on a miscut)
  vis           visibility target: 1 for state 1, 0 for states 2 and 3
  lines         exact truth lines in strip coordinates, v = alpha + beta u, for the line loss
  span          the columns between 10% and 90% of the edge (the measured span)
"""

from __future__ import annotations

import numpy as np

from app.services import card_geometry as CG
from app.services.cardedge import geom, strips as S
from training.cardedge import synth

IGNORE, VISIBLE, OCCLUDED, ABSENT = 0, 1, 2, 3


def geometry(page: np.ndarray) -> tuple[dict, dict | None]:
    g = CG.card_geometry(page, synth.DPI)
    if g["status"] != "ok":
        return g, None
    return g, S.frames(CG.lines_in_original(g), g["ppm"])


def column_truth(s: dict, truth: dict, frames: dict) -> dict:
    o_scan, i_scan = synth.lines_scan(truth)
    A, t = truth["A"], truth["t"]
    Ai = np.linalg.inv(A)
    occ = truth["occlusion"]
    R, ri = s["radius"], s["inner_radius"]
    n = S.NCOL
    out = {k: np.zeros((4, n), np.float32) for k in ("t_out", "t_in", "vis")}
    out["m_out"] = np.zeros((4, n), bool)
    out["st_in"] = np.zeros((4, n), np.int8)
    out["lines"] = np.full((4, 2, 2), np.nan, np.float32)       # side, outer/inner, (alpha, beta)
    out["span"] = np.zeros((4, n), bool)
    out["valid"] = np.zeros((4, n), bool)
    c_in = geom.corners(i_scan) if i_scan["left"] is not None else None
    for k, side in enumerate(geom.SIDES):
        fr = frames[side]
        along = fr.column_along_mm()
        L = fr.length_mm
        valid = fr.column_valid()
        out["valid"][k] = valid
        out["span"][k] = valid & (along >= 0.1 * L) & (along <= 0.9 * L)
        a, b = fr.line_in_strip(o_scan[side])
        out["lines"][k, 0] = (a, b)
        u = fr.column_u()
        out["t_out"][k] = a + b * u
        out["m_out"][k] = valid & (along >= R + 0.3) & (along <= L - R - 0.3)
        if i_scan[side] is None:
            out["st_in"][k][valid & (along >= R + 0.3) & (along <= L - R - 0.3)] = ABSENT
            continue
        ai, bi = fr.line_in_strip(i_scan[side])
        out["lines"][k, 1] = (ai, bi)
        tin = ai + bi * u
        out["t_in"][k] = tin
        # the inner line's own extent: between its corners with the adjacent inner lines
        c0, c1 = c_in[side]
        a0 = (fr.to_strip(c0)[0] - S.U0) * S.MM_PER_PX
        a1 = (fr.to_strip(c1)[0] - S.U0) * S.MM_PER_PX
        ok = valid & (along >= a0 + ri + 0.3) & (along <= a1 - ri - 0.3) & (along >= R + 0.3) & (along <= L - R - 0.3)
        width = (tin - out["t_out"][k]) * S.MM_PER_PX
        clipped = width < synth.CLIP_WIDTH_MM
        st = np.where(ok, VISIBLE, IGNORE).astype(np.int8)
        st[ok & clipped] = ABSENT
        # occlusion: 5 points per column along the inner line, into the texture mask
        uu = (u[:, None] + np.linspace(-S.COL / 2 + 0.5, S.COL / 2 - 0.5, 5)[None, :])
        P = fr.to_scan(uu, ai + bi * uu)                              # (n, 5, 2) scan pixels
        mm = (P - t) @ Ai.T
        tx = np.clip(((mm - synth.ORIGIN) * synth.PPM).astype(int), 0, [occ.shape[1] - 1, occ.shape[0] - 1])
        hit = occ[tx[..., 1], tx[..., 0]].any(axis=1)
        st[(st == VISIBLE) & hit] = OCCLUDED
        out["st_in"][k] = st
    out["vis"] = (out["st_in"] == VISIBLE).astype(np.float32)
    return out


def build(split: str, index: int, family: str | None = None, **force) -> dict:
    """One synthetic side through the production geometry and strip extraction. Returns the
    spec, the geometry status and (when the geometry succeeded) inputs and truth."""
    s, page, truth = synth.make(split, index, family, **force)
    g, frames = geometry(page)
    res = {"spec": s, "geometry": g["status"], "geometry_stage": g.get("stage"), "truth": truth}
    if frames is None:
        return res
    x, valid = S.extract(page, frames)
    res.update(x=x, frames=frames, **column_truth(s, truth, frames))
    res["page"] = page
    res["g"] = {k: g[k] for k in ("angle_deg", "crop", "card_mm", "edge_noise_mm", "ppm")}
    return res
