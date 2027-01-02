#!/usr/bin/env python3
"""
Golden outputs of centering.measure for the shared-geometry regression test (CardEdge M12).

  # synthetic cards (committed fixture, generated once from the code before the refactor)
  python scripts/centering_golden.py synth --out tests/fixtures/centering_v2_golden.json
  # real development scans (private; a set file from centering_bench.py make-set)
  python scripts/centering_golden.py set --set ~/pcs-private/m10-centering/sets/dev-141349.json --out PRIVATE.json
  # compare two golden files exactly
  python scripts/centering_golden.py compare A.json B.json

Outputs are compared exactly (JSON floats round-trip), so "identical" means bit-identical.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

# fixed synthetic cases: (name, make_card kwargs, side, print_layout)
SYNTH_CASES = [
    ("yellow_centred", dict(widths_mm={"left": 3, "right": 3, "top": 3, "bottom": 3}, style="yellow"), "front", None),
    ("yellow_offset_rot", dict(widths_mm={"left": 2.0, "right": 3.6, "top": 3.9, "bottom": 2.2}, style="yellow",
                               angle_deg=1.7, light=0.2, seed=3), "front", None),
    ("silver_rule", dict(widths_mm={"left": 2.4, "right": 3.1, "top": 2.9, "bottom": 2.6}, style="silver",
                         rule_line_mm=0.2, seed=4), "front", None),
    ("silver_sheen", dict(widths_mm={"left": 2.8, "right": 2.5, "top": 3.0, "bottom": 2.7}, style="silver",
                          sheen=0.15, angle_deg=-1.1, seed=5), "front", None),
    ("blue_back", dict(widths_mm={"left": 3.1, "right": 2.6, "top": 3.4, "bottom": 2.9}, style="blue_back",
                       angle_deg=0.8, seed=6), "back", None),
    ("textured", dict(widths_mm={"left": 2.2, "right": 3.5, "top": 2.6, "bottom": 3.2}, style="textured", seed=7),
     "front", None),
    ("white_vintage", dict(widths_mm={"left": 3.5, "right": 4.1, "top": 3.9, "bottom": 3.6}, style="white_vintage",
                           angle_deg=-2.2, seed=8), "front", None),
    ("copyright_middle", dict(widths_mm={"left": 2.6, "right": 2.9, "top": 3.1, "bottom": 3.3}, style="yellow",
                              text_in_bottom=True, copyright="middle", seed=9), "front", None),
    ("copyright_full", dict(widths_mm={"left": 2.6, "right": 2.9, "top": 3.1, "bottom": 3.3}, style="yellow",
                            text_in_bottom=True, copyright="full", seed=10), "front", None),
    ("dark_blue", dict(widths_mm={"left": 3.0, "right": 3.2, "top": 3.1, "bottom": 2.8}, style="dark_blue",
                       background=0, seed=11), "back", None),
    ("dark_grey", dict(widths_mm={"left": 3.0, "right": 3.2, "top": 3.1, "bottom": 2.8}, style="dark_grey",
                       background=0, seed=12), "front", None),
    ("diamond", dict(widths_mm={"left": 2.7, "right": 3.0, "top": 2.9, "bottom": 3.2}, style="diamond", seed=13),
     "front", None),
    ("full_art_catalog", dict(widths_mm={"left": 3, "right": 3, "top": 3, "bottom": 3}, full_art=True, seed=14),
     "front", {"layout": "full_art"}),
    ("full_art_unknown", dict(widths_mm={"left": 3, "right": 3, "top": 3, "bottom": 3}, full_art=True, seed=15),
     "front", None),
    ("extreme_offset", dict(widths_mm={"left": 1.1, "right": 4.4, "top": 4.6, "bottom": 1.0}, style="yellow",
                            angle_deg=2.4, light=0.3, seed=16), "front", None),
    ("ereader_layout", dict(widths_mm={"left": 2.0, "right": 3.0, "top": 2.5, "bottom": 3.5}, style="yellow",
                            seed=17), "front", "ereader"),
]


def _measure_synth() -> dict:
    from app.services import centering as C
    from synthetic_cards import make_card
    out = {}
    for name, kw, side, extra in SYNTH_CASES:
        img = make_card(**kw)
        if extra == "ereader":
            out[name] = C.measure(img, 600, side, "ereader")
        else:
            out[name] = C.measure(img, 600, side, print_layout=extra)
    return out


def _measure_set(path: str) -> dict:
    import cv2
    from app.services import centering as C
    s = json.loads(Path(path).expanduser().read_text())
    out = {}
    for c in s["cards"]:
        for side in ("front", "back"):
            img = cv2.imread(c[side])
            out[f"{c['id']}/{side}"] = C.measure(img, s.get("dpi", 600), side, c.get("layout", "standard"))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("synth"); a.add_argument("--out", required=True)
    b = sub.add_parser("set"); b.add_argument("--set", required=True); b.add_argument("--out", required=True)
    c = sub.add_parser("compare"); c.add_argument("a"); c.add_argument("b")
    args = ap.parse_args()
    if args.cmd == "compare":
        A, B = json.loads(Path(args.a).read_text()), json.loads(Path(args.b).read_text())
        diff = sorted(k for k in set(A) | set(B) if A.get(k) != B.get(k))
        print(f"{len(A)} vs {len(B)} entries, {len(diff)} differ" + (": " + ", ".join(diff[:20]) if diff else ""))
        sys.exit(1 if diff else 0)
    res = _measure_synth() if args.cmd == "synth" else _measure_set(args.set)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, indent=1, sort_keys=True))
    st = [v.get("status") for v in res.values()]
    print(f"{len(res)} sides: {st.count('measured')} measured, {st.count('abstained')} abstained -> {args.out}")


if __name__ == "__main__":
    main()
