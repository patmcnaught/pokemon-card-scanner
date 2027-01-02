"""
Generator v2 sides to network inputs and per-column truth (Experiment 2).

Same production path as sample.py (card_geometry -> strip frames), with two differences:
- inputs are the shared 5-channel representation (strips.represent): CIELAB plus lightness
  derivatives; each model selects its channels (strips.REPR_CHANNELS);
- a visible inner-edge column whose local contrast across the true line is below LOW_CONTRAST_DE
  (median CIELAB 0.12 to 0.40 mm either side, in the final strip after the scanner model) is
  labelled occluded: no position loss and visibility 0. Generator v2 can draw a border and an
  adjacent interior of similar colour; training positions there would teach the network to invent
  an edge it cannot see.
"""

from __future__ import annotations

import numpy as np

from app.services.cardedge import strips as S
from training.cardedge import sample as S0, synth2

LOW_CONTRAST_DE = 6.0


def low_contrast(lab: np.ndarray, col: dict) -> np.ndarray:
    """(4, NCOL) bool: visible inner columns whose contrast across the true line is low. lab is the
    normalised CIELAB part of the representation (4, 3, D, A)."""
    out = np.zeros((4, S.NCOL), bool)
    rows = np.arange(S.DEPTH) + 0.5
    for k in range(4):
        vis = col["st_in"][k] == S0.VISIBLE
        for c in np.where(vis)[0]:
            v = col["t_in"][k, c]
            a = (rows >= v - 5.0) & (rows <= v - 1.5)
            b = (rows >= v + 1.5) & (rows <= v + 5.0)
            if a.sum() < 2 or b.sum() < 2:
                continue
            blk = lab[k][:, :, c * S.COL:(c + 1) * S.COL]
            ma = np.median(blk[:, a].reshape(3, -1), axis=1)
            mb = np.median(blk[:, b].reshape(3, -1), axis=1)
            out[k, c] = float(np.linalg.norm((ma - mb) * S.NORM[1])) < LOW_CONTRAST_DE
    return out


def build(split: str, index: int, layout: str | None = None, stress: str | None = None, **force) -> dict:
    s, page, truth = synth2.make(split, index, layout, stress, **force)
    g, frames = S0.geometry(page)
    res = {"spec": s, "geometry": g["status"], "geometry_stage": g.get("stage"), "truth": truth}
    if frames is None:
        return res
    bgr, valid = S.extract_bgr(page, frames)
    x = S.represent(bgr, valid)
    col = S0.column_truth(s, truth, frames)
    lc = low_contrast(x[:, :3], col)
    col["st_in"][lc] = S0.OCCLUDED
    col["vis"] = (col["st_in"] == S0.VISIBLE).astype(np.float32)
    res.update(x=x, frames=frames, low_contrast_cols=int(lc.sum()), **col)
    res["page"] = page
    res["g"] = {k: g[k] for k in ("angle_deg", "crop", "card_mm", "edge_noise_mm", "ppm")}
    return res
