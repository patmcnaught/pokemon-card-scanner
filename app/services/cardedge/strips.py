"""
Edge strips for CardEdge (CARDEDGE_DESIGN.md section 3, step 2). The same code runs for training,
evaluation and (later) inference, so preprocessing cannot drift between them.

For each outer edge found by the shared geometry, a rectified strip at 0.08 mm per pixel:
  - depth (rows, v): 128 px = 10.24 mm, from 1.0 mm outside the outer edge (v = 12.5) inward;
  - along (columns, u): 1120 px = 89.6 mm, starting 0.8 mm before the edge's start corner
    (u = 10); 63 mm edges are padded with zeros and their padded columns masked.
Colour is CIELAB, normalised ((L - 50) / 30, a / 30, b / 30). Each strip pixel is the mean of a
2 x 2 grid of bilinear samples of the original scan (a 0.08 mm box filter), so there is one
interpolation only.

Coordinates: original-scan pixels use the pixel-edge convention (pixel k covers [k, k + 1)), as in
card_geometry; strip pixel (r, k) covers v in [r, r + 1) and u in [k, k + 1). The map between a
strip and the scan is affine:  P(u, v) = C + (u - U0) s d + (v - V0) s n,  with C the start corner,
d the edge direction (down or right), n the inward normal and s = 0.08 mm in scan pixels.
"""

from __future__ import annotations

import cv2
import numpy as np

from app.services.cardedge import geom

MM_PER_PX = 0.08
DEPTH, ALONG = 128, 1120
COL = 8                        # strip pixels per output column (the network's along stride)
NCOL = ALONG // COL            # 140 columns of 0.64 mm
U0 = 0.8 / MM_PER_PX           # the start corner sits at u = 10
V0 = 1.0 / MM_PER_PX           # the outer edge sits at v = 12.5
NORM = (50.0, 30.0)            # L offset and scale; a and b are divided by the scale


class Frame:
    """The affine frame of one strip: scan point of strip coordinates and back."""

    def __init__(self, side: str, corner: np.ndarray, d: np.ndarray, n: np.ndarray, s: float, length_px: float):
        self.side, self.C, self.d, self.n, self.s, self.length_px = side, corner, d, n, s, length_px

    @property
    def length_mm(self) -> float:
        return self.length_px / self.s * MM_PER_PX

    def to_scan(self, u, v) -> np.ndarray:
        u, v = np.asarray(u, float)[..., None], np.asarray(v, float)[..., None]
        return self.C + (u - U0) * self.s * self.d + (v - V0) * self.s * self.n

    def to_strip(self, P) -> tuple:
        P = np.asarray(P, float)
        r = P - self.C
        return r @ self.d / self.s + U0, r @ self.n / self.s + V0

    def line_in_strip(self, ln: geom.Line) -> tuple[float, float]:
        """A scan-pixel line as v = alpha + beta * u in this strip's coordinates (exact: the map
        is affine). Raises for a line parallel to the depth axis."""
        p, e = ln
        u0, v0 = self.to_strip(p)
        du, dv = e @ self.d, e @ self.n
        if abs(du) < 1e-9:
            raise ValueError("line runs across the strip")
        beta = dv / du
        return v0 - beta * u0, beta

    def line_to_scan(self, alpha: float, beta: float) -> geom.Line:
        """The strip line v = alpha + beta u as a scan-pixel line."""
        p = self.to_scan(0.0, alpha)
        q = self.to_scan(1000.0, alpha + 1000.0 * beta)
        return geom.line(p, q - p)

    def column_u(self) -> np.ndarray:
        return COL * np.arange(NCOL) + COL / 2

    def column_along_mm(self) -> np.ndarray:
        """Along-position of each column centre from the start corner, in mm."""
        return (self.column_u() - U0) * MM_PER_PX

    def column_valid(self) -> np.ndarray:
        a = self.column_along_mm()
        return (a >= -0.8) & (a <= self.length_mm + 0.8)


def frames(outer_scan: dict, ppm: float) -> dict:
    """Strip frames for the four outer lines (scan pixels, any direction sense)."""
    o = {s: geom.orient(outer_scan[s], s) for s in geom.SIDES}
    c = geom.corners(o)
    s_px = MM_PER_PX * ppm
    out = {}
    for s in geom.SIDES:
        d = o[s][1]
        out[s] = Frame(s, c[s][0], d, geom.inward_normal(s, d), s_px, geom.edge_length(c[s]))
    return out


def to_lab(bgr: np.ndarray) -> np.ndarray:
    """float32 BGR in [0, 255] -> normalised CIELAB, channels first (3, H, W)."""
    lab = cv2.cvtColor(np.clip(bgr, 0, 255).astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)
    out = np.empty((3,) + lab.shape[:2], np.float32)
    out[0] = (lab[..., 0] - NORM[0]) / NORM[1]
    out[1] = lab[..., 1] / NORM[1]
    out[2] = lab[..., 2] / NORM[1]
    return out


def sample_bgr(img_f: np.ndarray, fr: Frame) -> np.ndarray:
    """The strip's BGR pixels (float32, DEPTH x ALONG x 3), 2 x 2 bilinear samples per pixel."""
    u = (np.arange(2 * ALONG, dtype=np.float64) + 0.5) / 2.0
    v = (np.arange(2 * DEPTH, dtype=np.float64) + 0.5) / 2.0
    # scan pixel-edge coordinates of every sample, then cv2's pixel-centre convention (-0.5)
    X = fr.C[0] + (u[None, :] - U0) * fr.s * fr.d[0] + (v[:, None] - V0) * fr.s * fr.n[0] - 0.5
    Y = fr.C[1] + (u[None, :] - U0) * fr.s * fr.d[1] + (v[:, None] - V0) * fr.s * fr.n[1] - 0.5
    sm = cv2.remap(img_f, X.astype(np.float32), Y.astype(np.float32), cv2.INTER_LINEAR,
                   borderMode=cv2.BORDER_REPLICATE)
    return sm.reshape(DEPTH, 2, ALONG, 2, 3).mean(axis=(1, 3))


def extract(img: np.ndarray, fr_all: dict) -> tuple[np.ndarray, np.ndarray]:
    """(strips float32 (4, 3, DEPTH, ALONG), column validity bool (4, NCOL)) in SIDES order.
    Padded columns are zero in every channel."""
    img_f = img.astype(np.float32) if img.dtype != np.float32 else img
    xs, valid = [], []
    for s in geom.SIDES:
        fr = fr_all[s]
        x = to_lab(sample_bgr(img_f, fr))
        cv = fr.column_valid()
        pix = np.repeat(cv, COL)
        x[:, :, ~pix] = 0.0
        xs.append(x)
        valid.append(cv)
    return np.stack(xs), np.stack(valid)


def column_truth(fr: Frame, ln: geom.Line) -> np.ndarray:
    """Depth (strip v) of a scan-pixel line at each column centre."""
    a, b = fr.line_in_strip(ln)
    return a + b * fr.column_u()


# ------------------------------------------------------------------ Experiment 2 input representations
# One function computes every channel any Experiment 2 model may use, from the same BGR strip, for
# training and inference alike:  0-2 normalised CIELAB (identical to to_lab), 3 dL/du (along the
# edge), 4 dL/dv (depth), the Scharr derivatives of normalised L, scaled by 1/8 (4x the slope per
# strip pixel). Padded columns are filled from the nearest valid column before the derivatives (no
# artificial edge at the padding) and then zeroed in every channel, as extract() does.
REPR_CHANNELS = {"lab3": (0, 1, 2), "lum1": (0,), "geo3": (0, 3, 4), "labgeo5": (0, 1, 2, 3, 4)}
N_REPR = 5


def extract_bgr(img: np.ndarray, fr_all: dict) -> tuple[np.ndarray, np.ndarray]:
    """(BGR strips float32 (4, DEPTH, ALONG, 3), column validity (4, NCOL)) in SIDES order."""
    img_f = img.astype(np.float32) if img.dtype != np.float32 else img
    return (np.stack([sample_bgr(img_f, fr_all[s]) for s in geom.SIDES]),
            np.stack([fr_all[s].column_valid() for s in geom.SIDES]))


def represent(bgr: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """(4, DEPTH, ALONG, 3) BGR strips and (4, NCOL) validity -> (4, N_REPR, DEPTH, ALONG) float32."""
    out = np.zeros((bgr.shape[0], N_REPR, DEPTH, ALONG), np.float32)
    for k in range(bgr.shape[0]):
        lab = to_lab(bgr[k])
        pix = np.repeat(valid[k], COL)
        L = lab[0].copy()
        idx = np.where(pix)[0]
        if len(idx):
            L[:, :idx[0]] = L[:, idx[0]:idx[0] + 1]
            L[:, idx[-1] + 1:] = L[:, idx[-1]:idx[-1] + 1]
        out[k, :3] = lab
        out[k, 3] = cv2.Scharr(L, cv2.CV_32F, 1, 0, borderType=cv2.BORDER_REPLICATE) / 8.0
        out[k, 4] = cv2.Scharr(L, cv2.CV_32F, 0, 1, borderType=cv2.BORDER_REPLICATE) / 8.0
        out[k][:, :, ~pix] = 0.0
    return out
