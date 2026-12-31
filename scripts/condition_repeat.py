#!/usr/bin/env python3
"""
Repeatability of the deterministic condition measurements (no model) between two scans of the
same physical cards, position by position (two centering_bench sets of the same cards). Scans
are only read; output is private.

  python scripts/condition_repeat.py --a SETS/dev-141349.json --b SETS/dev-165012.json --out DIR

Reports, per corner and edge, the difference between the scans (missing card, whitening, edge
whitening, nicks), cards whose measured suggestion differs, and which measurements cross the
provisional thresholds on one scan only (the false-positive candidates to look at by eye).
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _assess(card):
    from app.services import condition
    try:
        r = condition.assess(card["front"], card.get("back"), 600, None)
    except Exception as e:                     # report, do not stop the run
        return {"error": f"{type(e).__name__}: {e}"}
    return {"suggested": r.get("suggested"), "confidence": r.get("confidence"), "reasons": r.get("reasons"),
            "measured": r.get("measured"), "version": r.get("version")}


def _num(v):
    return v if isinstance(v, (int, float)) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out).expanduser().resolve()
    if ROOT in out.parents:
        raise SystemExit("--out must be outside the Git checkout")
    out.mkdir(parents=True, exist_ok=True)
    A, B = (json.loads(Path(p).expanduser().read_text())["cards"] for p in (a.a, a.b))
    with ProcessPoolExecutor(8) as ex:
        ra = list(ex.map(_assess, A))
        rb = list(ex.map(_assess, B))
    from app.services import condition as C
    minor = getattr(C, "CORNER_MINOR", 0.10)
    rows, diffs, one_sided, sugg = [], {"missing": [], "whitening": [], "edge_whitening": [], "nicks": []}, [], []
    for ca, x, y in zip(A, ra, rb):
        if x.get("error") or y.get("error"):
            rows.append({"position": ca["position"], "error": x.get("error") or y.get("error")})
            continue
        if x["suggested"] != y["suggested"]:
            sugg.append({"position": ca["position"], "name": ca.get("name"), "a": x["suggested"], "b": y["suggested"],
                         "reasons_a": x["reasons"], "reasons_b": y["reasons"]})
        for side in ("front", "back"):
            mx, my = (x["measured"] or {}).get(side) or {}, (y["measured"] or {}).get(side) or {}
            for c in ("tl", "tr", "bl", "br"):
                cx, cy = (mx.get("corners") or {}).get(c) or {}, (my.get("corners") or {}).get(c) or {}
                for k in ("missing", "whitening"):
                    vx, vy = _num(cx.get(k)), _num(cy.get(k))
                    if vx is not None and vy is not None:
                        diffs[k].append(abs(vx - vy))
                        if (vx > minor) != (vy > minor):
                            one_sided.append({"position": ca["position"], "name": ca.get("name"), "side": side, "region": c,
                                              "measure": k, "a": vx, "b": vy})
            for e in ("left", "right", "top", "bottom"):
                ex_, ey = (mx.get("edges") or {}).get(e) or {}, (my.get("edges") or {}).get(e) or {}
                for k, dk in (("whitening", "edge_whitening"), ("nicks", "nicks")):
                    vx, vy = _num(ex_.get(k)), _num(ey.get(k))
                    if vx is not None and vy is not None:
                        diffs[dk].append(abs(vx - vy))
    def stat(v):
        v = sorted(v)
        return {"n": len(v), "mean": round(sum(v) / len(v), 4) if v else None,
                "p95": v[int(0.95 * (len(v) - 1))] if v else None, "max": v[-1] if v else None}
    res = {"version": (ra[0] or {}).get("version"), "minor_limit": minor, "abs_diff": {k: stat(v) for k, v in diffs.items()},
           "suggestion_differs": sugg, "crosses_limit_on_one_scan_only": one_sided, "errors": rows,
           "suggestions_a": [x.get("suggested") for x in ra], "suggestions_b": [y.get("suggested") for y in rb],
           "raw_a": ra, "raw_b": rb}
    (out / "condition_repeat.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: res[k] for k in ("version", "minor_limit", "abs_diff")}, indent=1))
    print(f"suggestion differs between scans: {len(sugg)}; corner measure crosses the minor limit on one scan only: {len(one_sided)}")
    for s in sugg:
        print(f"  #{s['position']} {s['name']}: {s['a']} vs {s['b']}  | {s['reasons_a'][:2]} | {s['reasons_b'][:2]}")
    for o in one_sided:
        print(f"  #{o['position']} {o['name']} {o['side']} {o['region']} {o['measure']}: {o['a']} vs {o['b']}")


if __name__ == "__main__":
    main()
