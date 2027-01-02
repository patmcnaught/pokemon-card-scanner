"""
Synthetic-only contact sheets for Experiment 2 (safe for the public repository: every image is
procedural; no real scan, card art or catalog image is used).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.contact_sheet2 --out docs/cardedge

synthetic_v2_cards.jpg: generator v2 sides for each stress condition, true outer lines in green and
inner lines in magenta. synthetic_v1_vs_v2_strips.jpg: left edge strips, v1 families (top rows)
against v2 conditions (bottom rows), same crop.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np

from training.cardedge import sample, sample2, synth, synth2

V2_PICKS = ["modern_silver", "modern_yellow", "vintage_yellow", "energy", "textured", "back", "white_border", "gold_metallic",
            "dark_border", "full_art", "decoys", "low_contrast", "isoluminant", "print_texture", "unseen_colour", "ood"]
V1_PICKS = ["modern_silver", "modern_yellow", "vintage_yellow", "energy", "textured", "back", "white_border", "gold_metallic"]


def _card(page, truth, label, h=420):
    sc = h / page.shape[0]
    th = cv2.resize(page, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    o, i = synth2.lines_scan(truth)
    for lines, c in ((o, (0, 200, 0)), (i, (255, 0, 255))):
        for ln in lines.values():
            if ln is None:
                continue
            p, d = np.array(ln[0]), np.array(ln[1])
            a, b = (p - 3000 * d) * sc, (p + 3000 * d) * sc
            cv2.line(th, tuple(a.astype(int)), tuple(b.astype(int)), c, 1, cv2.LINE_AA)
    pad = np.full((22, th.shape[1], 3), 255, np.uint8)
    cv2.putText(pad, label, (3, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1, cv2.LINE_AA)
    return np.vstack([th, pad])


def _strip(x_lab, label):
    lab = np.stack([x_lab[0] * 30 + 50, x_lab[1] * 30, x_lab[2] * 30], -1).astype(np.float32)
    bgr = (np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), 0, 1) * 255).astype(np.uint8)[:, 300:620]
    t = cv2.resize(bgr, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_NEAREST)
    cv2.putText(t, label, (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 255), 1, cv2.LINE_AA)
    return t


def grid(tiles, cols):
    w = max(t.shape[1] for t in tiles)
    h = max(t.shape[0] for t in tiles)
    tiles = [np.pad(t, ((0, h - t.shape[0]), (0, w - t.shape[1]), (0, 0)), constant_values=255) for t in tiles]
    tiles += [np.full_like(tiles[0], 255)] * (-len(tiles) % cols)
    return np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cards = []
    for k, st in enumerate(V2_PICKS):
        split = "ood" if st == "ood" else "stress"
        s, page, truth = synth2.make(split, 900_000 + k, stress=st)
        cards.append(_card(page, truth, f"v2 {st} ({s['border_mat']})"))
    cv2.imwrite(str(out / "synthetic_v2_cards.jpg"), grid(cards, 8), [cv2.IMWRITE_JPEG_QUALITY, 85])
    strips = []
    for k, fam in enumerate(V1_PICKS):
        for j in range(20):
            r = sample.build("stress", 900_000 + 10 * k + j, fam, negative=None)
            if "x" in r:
                strips.append(_strip(r["x"][0], f"v1 {fam}"))
                break
    for k, st in enumerate(V2_PICKS[:12]):
        for j in range(20):
            r = sample2.build("stress", 950_000 + 10 * k + j, stress=st)
            if "x" in r:
                strips.append(_strip(r["x"][0, :3], f"v2 {st}"))
                break
    cv2.imwrite(str(out / "synthetic_v1_vs_v2_strips.jpg"), grid(strips, 4), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print("written", out)


if __name__ == "__main__":
    main()
