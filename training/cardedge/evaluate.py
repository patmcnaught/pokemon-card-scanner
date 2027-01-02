"""
CardEdge Experiment 1 evaluation on synthetic sets (M12 brief section 11).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.evaluate --onnx MODEL.onnx --temperature T \
      --sets test,stress_modern_silver,... --out ~/pcs-private/cardedge/evaluations/exp1

Every side is regenerated from its manifest entry and measured four ways on the same pixels:
  A  centering-v2 (unchanged application code) on the rendered scan
  B  CardEdge network lines (OpenCV DNN on the ONNX file: the planned production path)
  C  B plus full-resolution deterministic refinement
  D  combined: C and A agreeing within max(U) + 0.5 points -> whichever states the lower uncertainty
     (symmetric; changed before any test evaluation after the Qwen4 critique); only C (U <= 2) -> C;
     only A -> A; disagreement -> abstain for review
Sides whose geometry abstains count as abstentions for B, C and D (headline numbers always use
every side of the set; section 7B of the brief). Nothing here tunes anything: the temperature
comes from the validation set.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import resource
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

_NET = {}
METHODS = ("A_v2", "B_net", "C_refined", "D_combined")


def _net(path: str):
    import cv2
    if path not in _NET:
        cv2.setNumThreads(1)
        n = cv2.dnn.readNetFromONNX(path)
        n.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        n.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        _NET[path] = n
    return _NET[path]


def bins(s: dict, m: dict) -> dict:
    """Grouping keys for one side."""
    light = s["light"]
    nuis = (s["blur_px"] > 1.0) + (s["noise"] > 3.5) + (light > 0.2) + bool(s["jpeg"]) + (s["dust"] > 20) + \
        (s["streaks"] > 0) + bool(s["whitening"]) + (abs(s["tilt_deg"]) > 0.5)
    return {"family": s["family"], "side": s["side"], "border_class": s["border_class"],
            "tilt_bin": "tilt>0.5" if abs(s["tilt_deg"]) > 0.5 else "tilt<=0.5",
            "rotation_bin": "rot>1.5" if abs(s["scan_rot_deg"]) > 1.5 else "rot<=1.5",
            "illumination": "falloff>0.2" if light > 0.2 else "falloff<=0.2",
            "difficulty": "hard" if nuis >= 4 else "medium" if nuis >= 2 else "easy",
            "negative": str(s["negative"])}


def _combine(a: dict, c: dict) -> dict:
    am, cm = a.get("status") == "measured", c.get("status") == "measured"
    if am and cm:
        if abs(a["first_pct"] - c["first_pct"]) <= max(a["unc"], c["unc"]) + 0.5:
            pick = c if c["unc"] <= a["unc"] else a
            return {**pick, "source": "both agree: cardedge" if pick is c else "both agree: v2"}
        return {"status": "abstained", "why": "engines disagree (review)", "source": "disagree"}
    if cm and c["unc"] <= 2.0:
        return {**c, "source": "cardedge only"}
    if am:
        return {**a, "source": "v2 only"}
    return {"status": "abstained", "why": "neither measured", "source": "none"}


def _line_errors(el: dict, frames: dict, r: dict, tag: str, family: str) -> list[dict]:
    """Outer and inner line position errors (mm) at 10% and 90% of each edge, in strip frames."""
    from app.services.cardedge import geom, lines as LN, strips as S
    out = []
    for k, side in enumerate(geom.SIDES):
        e = el[side]
        fr = frames[side]
        L = fr.length_mm
        us = [S.U0 + f * L / S.MM_PER_PX for f in geom.SPAN]
        for part, j in (("outer", 0), ("inner", 1)):
            f = e.get(part)
            a, b = r["lines"][k, j]
            if f is None or np.isnan(a):
                continue
            errs = [(LN.at(f, u) - (a + b * u)) * S.MM_PER_PX for u in us]
            out.append({"method": tag, "edge": side, "part": part, "err10": float(errs[0]), "err90": float(errs[1]),
                        "family": family})
    return out


def eval_side(args) -> dict:
    import cv2
    cv2.setNumThreads(1)
    from app.services import centering as C
    from app.services.cardedge import geom, lines as LN
    from training.cardedge import dataset as DS, sample, synth
    name, i, onnx, T = args
    Tb, Tc = T if isinstance(T, (tuple, list)) else (T, T)
    split, idx, fam, force = DS.entry_args(name, i)
    t0 = time.time()
    s, page, truth = synth.make(split, idx, fam, **force)
    t_render = time.time() - t0
    keys = bins(s, truth["measure"])
    exp = truth["expected"]
    tm = truth["measure"]
    res = {"set": name, "i": i, "seed": synth.SPLIT_BASE[split] + idx, "spec_index": idx, **keys, "axes": {},
           "timing": {"render": t_render}, "lines": []}
    # A: centering-v2
    t1 = time.time()
    v2 = C.measure(page, synth.DPI, s["side"])
    res["timing"]["v2"] = time.time() - t1
    meth = {m: {} for m in METHODS}
    for ax in geom.AXES:
        a = (v2.get("axes") or {}).get(ax, {})
        meth["A_v2"][ax] = ({"status": "measured", "first_pct": a["first_pct"], "unc": a["uncertainty_pts"]}
                            if a.get("status") == "measured" else {"status": "abstained",
                                                                   "why": a.get("why") or v2.get("why")})
    # B, C: CardEdge
    t2 = time.time()
    g, frames = sample.geometry(page)
    res["geometry"] = g["status"]
    res["geometry_stage"] = g.get("stage")
    tilt_pred = {}
    if frames is not None:
        from app.services.cardedge import strips as S
        x, _ = S.extract(page, frames)
        res["timing"]["geometry_strips"] = time.time() - t2
        t3 = time.time()
        net = _net(onnx)
        net.setInput(x.astype(np.float32))
        o, n_, v = net.forward(["outer", "inner", "vis"])
        res["timing"]["inference"] = time.time() - t3
        outs = {"outer": np.asarray(o), "inner": np.asarray(n_), "vis": np.asarray(v)}
        col = sample.column_truth(s, truth, frames)
        t4 = time.time()
        el = LN.edge_lines(outs, frames)
        mb = LN.measure(el, frames, g["ppm"], Tb, strips=x)
        res["timing"]["decode"] = time.time() - t4
        t5 = time.time()
        rf = LN.refine(page, frames, el)
        mc = LN.measure(rf, frames, g["ppm"], Tc, strips=x)
        res["timing"]["refine"] = time.time() - t5
        res["lines"] = _line_errors(el, frames, col, "B_net", s["family"]) + _line_errors(rf, frames, col, "C_refined", s["family"])
        res["refine_info"] = {sd: rf[sd].get("refine") for sd in geom.SIDES}
        for tag, mm, elx in (("B_net", mb, el), ("C_refined", mc, rf)):
            support = {sd: elx[sd]["support"] for sd in geom.SIDES if elx[sd].get("support")}
            tw = geom.measure_lines(truth["outer_mm"], truth["inner_mm"], support)
            for ax in geom.AXES:
                p = mm["axes"][ax]
                if p["status"] == "measured":
                    d = {"status": "measured", "first_pct": p["first_pct"], "unc": p["uncertainty_pts"],
                         "worst": p["worst_local_pct"], "worst_unc": p["worst_uncertainty_pts"]}
                    if tw["axes"][ax].get("status") == "ok":
                        d["worst_true"] = tw["axes"][ax]["worst_local_pct"]
                    meth[tag][ax] = d
                else:
                    meth[tag][ax] = {"status": "abstained", "why": p.get("why")}
            if mm.get("tilt") and mm["tilt"].get("print_deg") is not None:
                tilt_pred[tag] = mm["tilt"]["print_deg"]
            # per-edge inner picks for the failure summaries
            res.setdefault("edge_picks", {})[tag] = {sd: (None if elx[sd].get("inner") is None else
                                                          float(LN.at(elx[sd]["inner"], S.U0 + 0.5 * frames[sd].length_mm / S.MM_PER_PX)))
                                                     for sd in geom.SIDES}
        res["edge_truth"] = {sd: (None if np.isnan(col["lines"][k, 1, 0]) else
                                  float(col["lines"][k, 1, 0] + col["lines"][k, 1, 1] * (S.U0 + 0.5 * frames[sd].length_mm / S.MM_PER_PX)))
                             for k, sd in enumerate(geom.SIDES)}
        res["outer_truth_mid"] = {sd: float(col["lines"][k, 0, 0] + col["lines"][k, 0, 1] * (S.U0 + 0.5 * frames[sd].length_mm / S.MM_PER_PX))
                                  for k, sd in enumerate(geom.SIDES)}
        res["text"] = {"copyright": s["copyright"], "copyright_pos": s["copyright_pos"], "deco": s["deco_frame"],
                       "band": s["family"] in ("modern_silver",), "energy": s["energy_banner"]}
    else:
        for tag in ("B_net", "C_refined"):
            for ax in geom.AXES:
                meth[tag][ax] = {"status": "abstained", "why": f"geometry: {g.get('why')}"}
    for ax in geom.AXES:
        meth["D_combined"][ax] = _combine(meth["A_v2"][ax], meth["C_refined"][ax])
    # axis records against the truth
    for ax in geom.AXES:
        ta = tm["axes"][ax]
        for tag in METHODS:
            p = meth[tag][ax]
            rec = {"expected": exp[ax], "status": p["status"], "why": p.get("why"), "source": p.get("source")}
            if p["status"] == "measured":
                rec["unc"] = p["unc"]
                rec["pred"] = p["first_pct"]
                rec["err"] = p["first_pct"] - ta["first_pct"] if ta.get("status") == "ok" else float("nan")
                if "worst_true" in p:
                    rec["worst_err"] = p["worst"] - p["worst_true"]
                tp = tilt_pred.get(tag if tag != "D_combined" else "C_refined")
                if tp is not None and tm["tilt"]["print_deg"] is not None and tag != "A_v2":
                    rec["tilt_err"] = tp - tm["tilt"]["print_deg"]
            res["axes"].setdefault(ax, {})[tag] = rec
        res["axes"][ax]["true_first_pct"] = ta.get("first_pct")
        res["axes"][ax]["true_widths"] = ta.get("widths_mm")
    res["maxrss_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6
    return res


def records(rows: list[dict], method: str, axis_filter=None) -> list[dict]:
    out = []
    for r in rows:
        for ax, d in r["axes"].items():
            if axis_filter and not axis_filter(r, ax):
                continue
            rec = dict(d[method])
            w = d.get("true_widths")
            rec.update({k: r[k] for k in ("family", "side", "border_class", "tilt_bin", "rotation_bin", "illumination",
                                          "difficulty", "negative", "set")})
            rec["axis"] = ax
            rec["text_interference"] = bool(r.get("text", {}).get("copyright")) and ax == "top_bottom"
            rec["thickness"] = ("thin<2mm" if w and min(w) < 2 else "thick>4mm" if w and max(w) > 4 else "2-4mm") if w else "none"
            out.append(rec)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--temperature", type=float, required=True, help="T for C (refined)")
    ap.add_argument("--temperature-b", type=float, default=None, help="T for B (network); default: --temperature")
    ap.add_argument("--sets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    from training.cardedge import dataset as DS
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    for name in a.sets.split(","):
        n = DS.SETS[name][1] if not a.limit else min(a.limit, DS.SETS[name][1])
        t = time.time()
        with ProcessPoolExecutor(a.workers) as ex:
            T = (a.temperature_b if a.temperature_b is not None else a.temperature, a.temperature)
            rows = list(ex.map(eval_side, [(name, i, a.onnx, T) for i in range(n)], chunksize=2))
        with open(out / f"{name}.jsonl", "w") as f:
            for r in rows:
                f.write(json.dumps(r, default=float) + "\n")
        print(f"{name}: {n} sides in {time.time() - t:.0f} s", flush=True)


if __name__ == "__main__":
    main()
