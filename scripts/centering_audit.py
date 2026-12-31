#!/usr/bin/env python3
"""
Visual audit sheets for centering measurements on real scans (private output only).

For each card side: the deskewed card with the outer (cyan) and inner (green measured, red
abstained) guides, and zoomed insets of every edge at three places along it, with the strip
samples marked (green used, red rejected, yellow text, grey no edge). Cross-scan agreement
cannot catch a detector that consistently picks the wrong feature; these sheets are read by
eye.

  python scripts/centering_audit.py --set SETS/dev-141349.json [--positions 3,8] [--side front] --out DIR
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

COL = {"used": (0, 220, 0), "rejected": (0, 0, 255), "text": (0, 230, 255), "no_edge": (150, 150, 150), "found": (255, 0, 255)}


def _private(p: Path) -> Path:
    p = Path(p).expanduser().resolve()
    if ROOT in p.parents or p == ROOT:
        raise SystemExit(f"{p} is inside the Git checkout: audit sheets are private")
    return p


def inset(v, m, edge: str, at: float, ppm: float, zoom: int = 5) -> np.ndarray:
    """Zoomed piece of one edge (outer edge at the left of the tile for every edge)."""
    H, W = v.shape[:2]
    o = {k: m["outer"][k] * (W if k in ("left", "right") else H) for k in m["outer"]}
    inn = {k: m["inner"][k] * (W if k in ("left", "right") else H) for k in (m.get("inner") or {})}
    depth, half = int(4.6 * ppm), int(0.9 * ppm)
    pad = int(0.4 * ppm)
    if edge in ("left", "right"):
        y = int(o["top"] + at * (o["bottom"] - o["top"]))
        if edge == "left":
            x0 = int(o["left"]) - pad
            t = v[y - half:y + half, x0:x0 + depth]
            pos = lambda x: x - x0
        else:
            x1 = int(o["right"]) + pad
            t = v[y - half:y + half, x1 - depth:x1][:, ::-1]
            pos = lambda x: x1 - x
    else:
        x = int(o["left"] + at * (o["right"] - o["left"]))
        if edge == "top":
            y0 = int(o["top"]) - pad
            t = np.rot90(v[y0:y0 + depth, x - half:x + half], -1)[:, ::-1]
            pos = lambda yy: yy - y0
        else:
            y1 = int(o["bottom"]) + pad
            t = np.rot90(v[y1 - depth:y1, x - half:x + half], -1)
            pos = lambda yy: y1 - yy
    t = np.ascontiguousarray(cv2.resize(t, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST))
    h = t.shape[0]
    xo = int(pos(o[edge]) * zoom)
    cv2.line(t, (xo, 0), (xo, h), (255, 255, 0), 1)
    b = (m.get("borders") or {}).get(edge) or {}
    if edge in inn:
        xi = int(pos(inn[edge]) * zoom)
        cv2.line(t, (xi, 0), (xi, h), (0, 220, 0) if b.get("measured") else (0, 0, 255), 1)
    # the nearest strip sample
    smp = b.get("samples") or []
    if smp:
        s = min(smp, key=lambda q: abs(q["at"] - at))
        cv2.rectangle(t, (2, 2), (16, 16), COL[s["state"]], -1)
        if s.get("mm") is not None:
            xs = int((pos(o[edge]) + (s["mm"] * ppm)) * zoom)
            cv2.drawMarker(t, (xs, 10), COL[s["state"]], cv2.MARKER_TRIANGLE_DOWN, 12, 1)
    cv2.putText(t, f"{edge} {at:.2f}", (22, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
    return t


def sheet(img, m, title: str, zoom: int = 5, overview: bool = True) -> np.ndarray:
    from app.services import centering
    v = centering.deskewed_view(img, m)
    ppm = float(m["dpi"]) / 25.4
    H, W = v.shape[:2]
    small = v.copy()
    for k, f in (m.get("outer") or {}).items():
        if k in ("left", "right"):
            cv2.line(small, (int(f * W), 0), (int(f * W), H), (255, 255, 0), 2)
        else:
            cv2.line(small, (0, int(f * H)), (W, int(f * H)), (255, 255, 0), 2)
    for k, f in (m.get("inner") or {}).items():
        c = (0, 220, 0) if (m["borders"].get(k) or {}).get("measured") else (0, 0, 255)
        if k in ("left", "right"):
            cv2.line(small, (int(f * W), 0), (int(f * W), H), c, 2)
        else:
            cv2.line(small, (0, int(f * H)), (W, int(f * H)), c, 2)
    small = cv2.resize(small, None, fx=0.32, fy=0.32, interpolation=cv2.INTER_AREA)
    rows = []
    for e in ("left", "right", "top", "bottom"):
        rows.append(np.hstack([inset(v, m, e, a, ppm, zoom) for a in (0.2, 0.5, 0.8)]))
    w = max(r.shape[1] for r in rows)
    grid = np.vstack([np.pad(r, ((0, 4), (0, w - r.shape[1]), (0, 0))) for r in rows])
    if overview:
        left = np.zeros((grid.shape[0], small.shape[1] + 8, 3), np.uint8)
        left[:min(small.shape[0], grid.shape[0]), :small.shape[1]] = small[:grid.shape[0]]
        out = np.hstack([left, grid])
    else:
        out = grid
    bar = np.zeros((44, out.shape[1], 3), np.uint8)
    cv2.putText(bar, title[:150], (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    ax = " | ".join(f"{k}: {v['ratio']} +-{v['uncertainty_pts']}" if v["status"] == "measured" else f"{k}: abstained"
                    for k, v in (m.get("axes") or {}).items())
    cv2.putText(bar, ax, (8, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
    return np.vstack([bar, out])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--positions")
    ap.add_argument("--side", choices=("front", "back"))
    ap.add_argument("--measured-only", action="store_true")
    ap.add_argument("--compact", action="store_true", help="insets only, 3x zoom")
    a = ap.parse_args()
    from app.services import centering
    out = _private(a.out)
    out.mkdir(parents=True, exist_ok=True)
    s = json.loads(Path(a.set).expanduser().read_text())
    want = {int(x) for x in a.positions.split(",")} if a.positions else None
    for c in s["cards"]:
        if want and c["position"] not in want:
            continue
        for side in ("front", "back"):
            if a.side and side != a.side or not c.get(side):
                continue
            img = cv2.imread(c[side])
            m = centering.measure(img, s.get("dpi") or 600, side, c.get("layout") or "standard")
            if not m.get("outer"):
                continue
            if a.measured_only and not any(v["status"] == "measured" for v in m["axes"].values()):
                continue
            title = f"{s['name']} #{c['position']} {c.get('name')} {side} ({m.get('version')})"
            cv2.imwrite(str(out / f"{s['name']}-{c['position']:02d}-{side}.jpg"), sheet(img, m, title, 3 if a.compact else 5, not a.compact),
                        [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(f"sheets in {out}")


if __name__ == "__main__":
    main()
