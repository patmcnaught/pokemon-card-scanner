"""
Contact sheets of synthetic CardEdge examples for human review (M12 brief section 8.5).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.contact_sheet --out docs/cardedge

Writes synthetic_cards.png (cards with the true outer lines in green, inner lines in magenta and
the family, negatives and key parameters) and synthetic_strips.png (enlarged edge strips with the
per-column truth: outer in green, inner in magenta where visible, orange where occluded, red
ticks where absent). Only independently generated synthetic examples are drawn.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np

from app.services.cardedge import geom, strips as S
from training.cardedge import sample, synth

# (label, family, overrides): chosen to show every requirement of section 8.5
PICKS = [
    ("silver, copyright", "modern_silver", dict(copyright=True, copyright_pos="middle", negative=None)),
    ("silver, rule line", "modern_silver", dict(rule_line=True, negative=None)),
    ("silver, thin border", "modern_silver", dict(border_class="thin", totals=[3.0, 3.2], negative=None)),
    ("silver, full copyright", "modern_silver", dict(copyright=True, copyright_pos="full", negative=None)),
    ("modern yellow", "modern_yellow", dict(negative=None)),
    ("modern yellow, intruding art", "modern_yellow", dict(intrude=True, negative=None)),
    ("vintage yellow, thick", "vintage_yellow", dict(negative=None)),
    ("vintage yellow, holo", "vintage_yellow", dict(holo=True, negative=None)),
    ("energy banner", "energy", dict(negative=None)),
    ("energy banner, tilt 0.9", "energy", dict(tilt_deg=0.9, negative=None)),
    ("textured glitter", "textured", dict(negative=None)),
    ("textured holo", "textured", dict(holo=True, negative=None)),
    ("gold metallic", "gold_metallic", dict(negative=None)),
    ("gold, deco frame", "gold_metallic", dict(deco_frame=True, negative=None)),
    ("white border", "white_border", dict(negative=None)),
    ("dark border", "dark_border", dict(negative=None)),
    ("blue back", "back", dict(negative=None)),
    ("blue back, rotated", "back", dict(scan_rot_deg=2.4, negative=None)),
    ("blue back, off-centre", "back", dict(shares=[0.25, 0.72], negative=None)),
    ("print tilt -1.0", "modern_yellow", dict(tilt_deg=-1.0, negative=None)),
    ("tilt 0.8 + edge skew", "modern_silver", dict(tilt_deg=0.8, edge_skew_deg=[0.1, -0.1, 0.1, -0.1], negative=None)),
    ("miscut (clipped)", "modern_yellow", dict(negative="miscut")),
    ("miscut (clipped)", "modern_silver", dict(negative="miscut")),
    ("full art (borderless)", "full_art", dict()),
    ("full art, holo", "full_art", dict(holo=True)),
    ("image clipped (negative)", "modern_yellow", dict(negative="image_clip")),
    ("OOD: colour + halftone", "ood_colour_halftone", dict(negative=None)),
    ("dust, streaks, jpeg", "modern_yellow", dict(dust=60, streaks=3, jpeg=75, negative=None)),
]


def _overlay(page: np.ndarray, truth: dict, scale: float) -> np.ndarray:
    img = cv2.resize(page, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    o, i = synth.lines_scan(truth)
    for lines, col in ((o, (60, 220, 60)), (i, (230, 60, 230))):
        for side, ln in lines.items():
            if ln is None:
                continue
            p, d = ln
            a, b = (p - 3000 * d) * scale, (p + 3000 * d) * scale
            cv2.line(img, tuple(int(v) for v in a), tuple(int(v) for v in b), col, 1, cv2.LINE_AA)
    return img


def cards_sheet(picks, out: Path, seed0: int = 0) -> list[dict]:
    tiles, recs = [], []
    tw, th = 300, 410
    for k, (label, fam, force) in enumerate(picks):
        s = synth.spec("test", 900000 + seed0 + k, family=fam)
        if "negative" in force and force["negative"] == "miscut" and s.get("miscut_axis") is None:
            s["miscut_axis"] = 0
        s.update(force)
        if s["negative"] == "miscut":
            s["totals"][s["miscut_axis"]] = 5.0
            s["shares"][s["miscut_axis"]] = -0.1 / 5.0
        s = synth.resolve(s)
        page, truth = synth.render(s)
        sc = min(tw / page.shape[1], th / page.shape[0])
        img = _overlay(page, truth, sc)
        tile = np.full((th + 46, tw, 3), 255, np.uint8)
        tile[:img.shape[0], :img.shape[1]] = img
        m = truth["measure"]
        lr, tb = m["axes"]["left_right"], m["axes"]["top_bottom"]
        txt2 = (f"LR {lr.get('first_pct', float('nan')):.1f} TB {tb.get('first_pct', float('nan')):.1f} "
                f"tilt {s['tilt_deg']:+.2f} rot {s['scan_rot_deg']:+.1f}") if lr.get("status") == "ok" else \
            " / ".join(f"{k2}: {v.get('status')}" for k2, v in m["axes"].items())
        cv2.putText(tile, label, (4, th + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
        cv2.putText(tile, txt2, (4, th + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (60, 60, 60), 1, cv2.LINE_AA)
        tiles.append(tile)
        recs.append({"label": label, "spec_index": s["index"], "family": fam, "negative": s["negative"],
                     "edge_states": s["edge_states"], "expected": synth.expected(s)})
    cols = 7
    rows = [np.hstack(tiles[i:i + cols] + [np.full_like(tiles[0], 255)] * (cols - len(tiles[i:i + cols])))
            for i in range(0, len(tiles), cols)]
    cv2.imwrite(str(out), np.vstack(rows))
    return recs


def strips_sheet(out: Path) -> None:
    rows = []
    cases = [("silver bottom, copyright", "modern_silver", dict(copyright=True, copyright_pos="middle", negative=None), "bottom"),
             ("energy top, banner", "energy", dict(negative=None), "top"),
             ("blue back left (soft inner edge)", "back", dict(negative=None), "left"),
             ("textured left", "textured", dict(negative=None), "left"),
             ("tilt 0.9 top", "modern_yellow", dict(tilt_deg=0.9, negative=None), "top"),
             ("dark border right", "dark_border", dict(negative=None), "right"),
             ("full art bottom (absent)", "full_art", dict(), "bottom"),
             ("gold, deco frame left", "gold_metallic", dict(deco_frame=True, negative=None), "left")]
    for k, (label, fam, force, side) in enumerate(cases):
        r = sample.build("test", 910000 + k, family=fam, **force)
        if "x" not in r:
            continue
        j = geom.SIDES.index(side)
        lab = r["x"][j]
        L = lab[0] * S.NORM[1] + S.NORM[0]
        a, b = lab[1] * S.NORM[1], lab[2] * S.NORM[1]
        bgr = cv2.cvtColor(np.stack([L, a, b], -1).astype(np.float32), cv2.COLOR_LAB2BGR)
        img = (np.clip(bgr, 0, 1) * 255).astype(np.uint8)
        img = cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)[:, :1800]
        u = r["frames"][side].column_u()
        for c in range(S.NCOL):
            x = int(2 * u[c])
            if x >= img.shape[1]:
                break
            if r["m_out"][j, c]:
                cv2.circle(img, (x, int(2 * r["t_out"][j, c])), 2, (60, 220, 60), -1)
            st = r["st_in"][j, c]
            if st == sample.VISIBLE:
                cv2.circle(img, (x, int(2 * r["t_in"][j, c])), 2, (230, 60, 230), -1)
            elif st == sample.OCCLUDED:
                cv2.circle(img, (x, int(2 * r["t_in"][j, c])), 2, (0, 140, 255), -1)
            elif st == sample.ABSENT:
                cv2.line(img, (x, 2), (x, 12), (0, 0, 255), 1)
        bar = np.full((22, img.shape[1], 3), 255, np.uint8)
        cv2.putText(bar, f"{label} (strip 0.08 mm/px shown at 2x; first 900 px of 1120)", (4, 16),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
        rows += [bar, img]
    cv2.imwrite(str(out), np.vstack(rows))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    import json
    recs = cards_sheet(PICKS, out / "synthetic_cards.png")
    (out / "synthetic_cards.json").write_text(json.dumps(recs, indent=1))
    strips_sheet(out / "synthetic_strips.png")
    print("wrote", out)


if __name__ == "__main__":
    main()
