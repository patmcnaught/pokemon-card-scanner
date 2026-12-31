#!/usr/bin/env python3
"""
Synthetic centering benchmark: cards drawn with known border widths (tests/synthetic_cards.py),
600 DPI, five border styles, random off-centering up to about 30/70, rotation up to 2.5 degrees,
light falloff up to 30%, scanner blur and noise; plus fixed sets for the known failure modes
(text in the bottom border, full art).

  python scripts/centering_synth.py --cards 150 --seed 1 [--code PATH_TO_OTHER_CHECKOUT] [--json OUT]

--code measures with another checkout's app/ (for example a git worktree of the baseline), with
the same synthetic cards.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STYLES = ("yellow", "silver", "blue_back", "textured", "white_vintage")


def _card(i: int, seed: int):
    import numpy as np
    rng = np.random.default_rng(seed * 100003 + i)
    base_lr, base_tb = rng.uniform(1.8, 3.6), rng.uniform(1.8, 3.6)
    off_lr, off_tb = rng.uniform(-0.4, 0.4), rng.uniform(-0.4, 0.4)    # first share 30% to 70%
    w = {"left": base_lr * 2 * (0.5 + off_lr), "right": base_lr * 2 * (0.5 - off_lr),
         "top": base_tb * 2 * (0.5 + off_tb), "bottom": base_tb * 2 * (0.5 - off_tb)}
    w = {k: max(0.7, v) for k, v in w.items()}
    return {"widths": w, "style": STYLES[i % len(STYLES)], "angle": float(rng.uniform(-2.5, 2.5)),
            "light": float(rng.uniform(0, 0.3)), "seed": int(seed * 1000 + i)}


def _measure(args):
    spec, code, kind = args
    sys.path.insert(0, str(ROOT / "tests"))
    sys.path.insert(0, code)
    from synthetic_cards import make_card
    from app.services import centering as C
    kw = {}
    if kind == "text":
        kw = {"text_in_bottom": True, "art": False}
    elif kind == "full_art":
        kw = {"full_art": True}
    img = make_card(spec["widths"], style=spec["style"], angle_deg=spec["angle"], light=spec["light"], seed=spec["seed"], **kw)
    t = time.perf_counter()
    m = C.measure(img, 600, "front")
    sec = time.perf_counter() - t
    out = {"spec": spec, "kind": kind, "seconds": round(sec, 3), "axes": {}}
    w = spec["widths"]
    truth = {"left_right": 100 * w["left"] / (w["left"] + w["right"]),
             "top_bottom": 100 * w["top"] / (w["top"] + w["bottom"])}
    for k, v in (m.get("axes") or {}).items():
        out["axes"][k] = {"status": v["status"], "truth": round(truth[k], 3),
                          "first_pct": v.get("first_pct"), "unc": v.get("uncertainty_pts")}
    if not m.get("axes"):
        out["axes"] = {k: {"status": "abstained", "truth": round(truth[k], 3)} for k in truth}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", type=int, default=150)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--code", default=str(ROOT))
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--json")
    a = ap.parse_args()
    jobs = [(_card(i, a.seed), a.code, "random") for i in range(a.cards)]
    jobs += [(_card(10_000 + i, a.seed), a.code, "text") for i in range(20)]
    jobs += [(_card(20_000 + i, a.seed), a.code, "full_art") for i in range(10)]
    with ProcessPoolExecutor(a.workers) as ex:
        rows = list(ex.map(_measure, jobs))
    rnd = [r for r in rows if r["kind"] == "random"]
    errs, wrong, n, meas = [], [], 0, 0
    per_style = {}
    for r in rnd:
        st = per_style.setdefault(r["spec"]["style"], [0, 0])
        for k, v in r["axes"].items():
            n += 1
            st[1] += 1
            if v["status"] == "measured":
                meas += 1
                st[0] += 1
                e = abs(v["first_pct"] - v["truth"])
                errs.append(e)
                if e > v["unc"]:
                    wrong.append((r["spec"]["seed"], k, round(e, 2), v["unc"]))
    errs.sort()
    txt = [f"random cards: {meas}/{n} axes measured; |error| mean {sum(errs) / max(1, len(errs)):.2f}, "
           f"p95 {errs[int(0.95 * (len(errs) - 1))] if errs else 0:.2f}, max {errs[-1] if errs else 0:.2f} points; "
           f"outside the stated uncertainty {len(wrong)} {wrong[:5]}",
           "by style: " + ", ".join(f"{s} {m}/{t}" for s, (m, t) in per_style.items())]
    for kind, axis in (("text", "top_bottom"), ("full_art", None)):
        rs = [r for r in rows if r["kind"] == kind]
        ks = [axis] if axis else ["left_right", "top_bottom"]
        ab = sum(1 for r in rs for k in ks if r["axes"].get(k, {}).get("status") != "measured")
        bad = [(r["spec"]["seed"], k, round(abs(r["axes"][k]["first_pct"] - r["axes"][k]["truth"]), 2), r["axes"][k]["unc"])
               for r in rs for k in ks if r["axes"].get(k, {}).get("status") == "measured"
               and abs(r["axes"][k]["first_pct"] - r["axes"][k]["truth"]) > r["axes"][k]["unc"]]
        txt.append(f"{kind}: abstained {ab}/{len(rs) * len(ks)} axes; measured outside uncertainty {len(bad)} {bad[:5]}")
    t = sorted(r["seconds"] for r in rows)
    txt.append(f"seconds per side: median {t[len(t) // 2]:.2f}, max {t[-1]:.2f}")
    print("\n".join(txt))
    if a.json:
        Path(a.json).write_text(json.dumps({"summary": txt, "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
