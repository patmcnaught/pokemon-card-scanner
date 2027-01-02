"""
Line geometry and the measurement mathematics of CardEdge (CARDEDGE_DESIGN.md sections 1, 13).

A line is (p, d): a point and a unit direction, numpy float64 arrays of shape (2,), in any
Cartesian frame with y pointing down (card millimetres or scan pixels; a similarity transform
between frames preserves every angle and, after scaling, every distance used here).

Conventions (the same for truth and predictions, so errors are measured consistently):
- Left and right edges are parametrised from the top, directions pointing down (+y).
- Top and bottom edges are parametrised from the left, directions pointing right (+x).
- The "first" border of an axis is left (left_right) or top (top_bottom), as in centering-v2.
- A border width at along-position s is the distance from the outer (cut) line, measured along
  the outer line's inward normal, to the inner (printed) line.
- Local centering at s is 100 * a(s) / (a(s) + b(s)) for the first border a and the opposite b
  at the same along-position. Widths are linear in s, so this is monotonic in s and its
  extreme over a span is at one end of the span.
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

SIDES = ("left", "right", "top", "bottom")
AXES = {"left_right": ("left", "right"), "top_bottom": ("top", "bottom")}
# the two edges whose intersections bound each edge (start corner, end corner)
BOUNDS = {"left": ("top", "bottom"), "right": ("top", "bottom"), "top": ("left", "right"), "bottom": ("left", "right")}
SPAN = (0.10, 0.90)           # part of each edge measured (as centering-v2's SPAN_INNER)

Line = tuple  # (p: np.ndarray, d: np.ndarray)


def line(p, d) -> Line:
    p = np.asarray(p, float)
    d = np.asarray(d, float)
    return p, d / np.linalg.norm(d)


def orient(ln: Line, side: str) -> Line:
    """The same line with the direction convention of its side (down or right)."""
    p, d = ln
    if (side in ("left", "right") and d[1] < 0) or (side in ("top", "bottom") and d[0] < 0):
        d = -d
    return p, d


def intersect(a: Line, b: Line) -> np.ndarray:
    (p, d), (q, e) = a, b
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-12:
        raise ValueError("parallel lines")
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return p + t * d


def inward_normal(side: str, d: np.ndarray) -> np.ndarray:
    """Unit normal of an oriented edge direction pointing into the card."""
    n = np.array([-d[1], d[0]])          # d rotated +90 degrees (y down: towards +x for d = +y)
    want = {"left": np.array([1.0, 0]), "right": np.array([-1.0, 0]),
            "top": np.array([0, 1.0]), "bottom": np.array([0, -1.0])}[side]
    return n if n @ want > 0 else -n


def rotate(ln: Line, angle_deg: float, centre) -> Line:
    """Rotate a line about a point: the direction (1, 0) becomes (cos a, sin a). With y pointing
    down, a positive angle turns clockwise on screen."""
    a = math.radians(angle_deg)
    R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    c = np.asarray(centre, float)
    p, d = ln
    return c + R @ (p - c), R @ d


def corners(outer: dict) -> dict:
    """{side: (start corner, end corner)} of each outer edge, from the adjacent outer lines."""
    out = {}
    for s in SIDES:
        a, b = BOUNDS[s]
        out[s] = (intersect(outer[s], outer[a]), intersect(outer[s], outer[b]))
    return out


def width_at(outer: Line, inner: Line, start: np.ndarray, s: np.ndarray, side: str) -> np.ndarray:
    """Border width at along-positions s (distance from the start corner along the outer line)."""
    po, do = outer
    n = inward_normal(side, do)
    pi, di = inner
    P = start[None, :] + np.asarray(s, float)[:, None] * do[None, :]
    # P + w n = pi + t di  ->  w = cross(pi - P, di) / cross(n, di)
    den = n[0] * di[1] - n[1] * di[0]
    r = pi[None, :] - P
    return (r[:, 0] * di[1] - r[:, 1] * di[0]) / den


def edge_length(c: tuple) -> float:
    return float(np.linalg.norm(c[1] - c[0]))


def angle_between(ref: np.ndarray, d: np.ndarray) -> float:
    """Signed angle in degrees from ref to d (both oriented the same way)."""
    return math.degrees(math.atan2(ref[0] * d[1] - ref[1] * d[0], ref @ d))


def tilt(outer: dict, inner: dict) -> dict:
    """Print tilt per inner edge: its angle from the mean direction of the two outer edges of
    its axis (the cut card is the reference, so the scanner rotation cancels), the card's print
    tilt (mean of the available edges) and the cut skew (angle between opposite outer edges,
    and between each axis's mean direction and the other's normal: a square cut gives 0)."""
    o = {s: orient(outer[s], s) for s in SIDES}
    ref = {}
    for ax, (a, b) in AXES.items():
        m = o[a][1] + o[b][1]
        ref[a] = ref[b] = m / np.linalg.norm(m)
    per = {}
    for s in SIDES:
        if inner.get(s) is not None:
            per[s] = angle_between(ref[s], orient(inner[s], s)[1])
    vert = ref["left"]
    horiz = ref["top"]
    return {"edges_deg": per, "print_deg": float(np.mean(list(per.values()))) if per else None,
            "cut_parallel_deg": {"left_right": angle_between(o["left"][1], o["right"][1]),
                                 "top_bottom": angle_between(o["top"][1], o["bottom"][1])},
            "cut_square_deg": angle_between(horiz, vert) - 90.0}


def measure_lines(outer: dict, inner: dict, support: Optional[dict] = None, n: int = 81) -> dict:
    """The deterministic measurement from eight lines in millimetres.

    outer: {side: Line}; inner: {side: Line or None}; support: optional {side: (f0, f1)}, the
    supported part of each inner edge as fractions of the edge length (from the columns that
    carried evidence). The average ratio uses the lines over SPAN; the worst local ratio only
    the part of SPAN supported on both inner edges (never extrapolated). Returns per edge the width at 10/50/90% of the edge and its minimum,
    maximum and variation, and per axis the average ratio (from the mean widths over the span),
    the worst supported local ratio and where it is, all unrounded."""
    c = corners(outer)
    res = {"edges": {}, "axes": {}}
    for s in SIDES:
        L = edge_length(c[s])
        if inner.get(s) is None:
            res["edges"][s] = {"length_mm": L, "present": False}
            continue
        w = width_at(orient(outer[s], s), inner[s], c[s][0], np.array([0.1, 0.5, 0.9]) * L, s)
        res["edges"][s] = {"length_mm": L, "present": True, "w10": float(w[0]), "w50": float(w[1]),
                           "w90": float(w[2]), "min": float(w.min()), "max": float(w.max()),
                           "variation": float(w.max() - w.min())}
    for ax, (a, b) in AXES.items():
        if inner.get(a) is None or inner.get(b) is None:
            res["axes"][ax] = {"status": "absent"}
            continue
        La, Lb = edge_length(c[a]), edge_length(c[b])
        # average: the fitted lines over the standard span (a line may be evaluated anywhere
        # along its edge); worst local: only inside the supported span, never extrapolated
        fr = np.linspace(SPAN[0], SPAN[1], n)
        wa = width_at(orient(outer[a], a), inner[a], c[a][0], fr * La, a)
        wb = width_at(orient(outer[b], b), inner[b], c[b][0], fr * Lb, b)
        if (wa <= 0).any() or (wb <= 0).any():
            res["axes"][ax] = {"status": "clipped", "span": list(SPAN)}
            continue
        ma, mb = float(wa.mean()), float(wb.mean())
        f0, f1 = SPAN
        for s in (a, b):
            if support and support.get(s):
                f0, f1 = max(f0, support[s][0]), min(f1, support[s][1])
        if f1 - f0 < 0.2:
            res["axes"][ax] = {"status": "unsupported", "span": [f0, f1]}
            continue
        fs = np.linspace(f0, f1, n)
        sa = width_at(orient(outer[a], a), inner[a], c[a][0], fs * La, a)
        sb = width_at(orient(outer[b], b), inner[b], c[b][0], fs * Lb, b)
        loc = 100 * sa / (sa + sb)
        worst = np.maximum(loc, 100 - loc)
        k = int(np.argmax(worst))
        res["axes"][ax] = {"status": "ok", "span": [f0, f1], "first_pct": 100 * ma / (ma + mb),
                           "widths_mm": [ma, mb], "local_first_pct": [float(loc[0]), float(loc[-1])],
                           "worst_local_pct": float(worst[k]), "worst_at": float(fs[k]),
                           "worst_end": 0 if k < n // 2 else 1}
    res["tilt"] = tilt(outer, inner)
    return res


# ---------------------------------------------------------------- uncertainty propagation

def ratio_sigma(a: float, b: float, sa: float, sb: float, rho: float = 0.0) -> float:
    """Standard deviation (points) of 100 a / (a + b) for border widths a, b with standard
    deviations sa, sb and correlation rho (first-order propagation). With rho = 0 this is
    centering.ratio's formula. d/da = 100 b / T^2, d/db = -100 a / T^2."""
    T = a + b
    ga, gb = 100 * b / T ** 2, -100 * a / T ** 2
    v = (ga * sa) ** 2 + (gb * sb) ** 2 + 2 * rho * ga * gb * sa * sb
    return math.sqrt(max(0.0, v))


def width_sigma(var_outer: float, var_inner: float, cov: float = 0.0) -> float:
    """Standard deviation of a width = inner - outer (the two line positions at the same
    along-position, with their covariance)."""
    return math.sqrt(max(0.0, var_outer + var_inner - 2 * cov))


def line_position_var(cov_ab: np.ndarray, u: float) -> float:
    """Variance of a fitted line v = a + b (u - u0) at offset u from its reference u0, from the
    covariance of (a, b)."""
    x = np.array([1.0, u])
    return float(x @ cov_ab @ x)
