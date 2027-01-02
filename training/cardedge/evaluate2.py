"""
Experiment 2 evaluation on identical inputs (CARDEDGE_EXPERIMENT_2.md sections 4 and 7).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.evaluate2 synth --models ~/pcs-private/cardedge/exp2/models.json \
      --names M0,M1,... --sets sel2 --out ~/pcs-private/cardedge/exp2/evaluations/NAME
  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.evaluate2 real --models ... --names ... --out ...

Per side: render (generator v2 sets via dataset2, Experiment 1 sets via dataset), centering-v2 (A),
the shared geometry and strips once, then every named model through its ONNX export in OpenCV DNN
(the planned production path) with its own input channels and temperature: network lines, decoding
and abstention rules exactly as Experiment 1. Sides whose shared geometry fails count as abstentions
for every CardEdge model. Stored per axis: status, value, stated uncertainty, reason, error against
the truth, worst supported local error, print tilt error; per edge: outer and inner line errors (mm)
at 10% and 90% of the edge; timings and peak memory. Hybrids are computed later from these records
(app/services/cardedge/hybrid.py), so every method sees the same pixels.
"""

from __future__ import annotations

import argparse
import json
import resource
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

_NET = {}


def _net(path: str):
    import cv2
    if path not in _NET:
        cv2.setNumThreads(1)
        n = cv2.dnn.readNetFromONNX(path)
        n.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        n.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        _NET[path] = n
    return _NET[path]


def run_model(mdl: dict, rep: np.ndarray) -> dict:
    net = _net(mdl["onnx"])
    net.setInput(np.ascontiguousarray(rep[:, mdl["channels"]]).astype(np.float32))
    o, i, v = net.forward(["outer", "inner", "vis"])
    return {"outer": np.asarray(o), "inner": np.asarray(i), "vis": np.asarray(v)}


def v2_keys(s: dict) -> dict:
    from training.cardedge import synth2
    L = synth2.bgr2lab(s["border_bgr"])[0] if "border_bgr" in s else None
    return {"family": s["family"], "side": s["side"], "stress": s.get("stress"), "border_kind": s.get("border_kind"),
            "border_mat": s.get("border_mat"), "border_L": L, "banner": bool(s.get("banner")), "negative": str(s["negative"]),
            "border_class": s["border_class"], "tilt_bin": "tilt>0.5" if abs(s["tilt_deg"]) > 0.5 else "tilt<=0.5"}


def eval_side(args) -> dict:
    import cv2
    cv2.setNumThreads(1)
    from app.services import centering as C
    from app.services.cardedge import geom, lines as LN, strips as S
    from training.cardedge import sample, synth, synth2
    from training.cardedge.evaluate import _line_errors, bins
    gen, name, i, models = args
    t0 = time.time()
    if gen == "v2":
        from training.cardedge import dataset2
        split, idx, stress = dataset2.entry(name, i)
        s, page, truth = synth2.make(split, idx, stress=stress)
        keys = v2_keys(s)
    else:
        from training.cardedge import dataset as DS
        split, idx, fam, force = DS.entry_args(name, i)
        s, page, truth = synth.make(split, idx, fam, **force)
        keys = bins(s, truth["measure"])
    res = {"set": name, "gen": gen, "i": i, **keys, "axes": {}, "timing": {"render": time.time() - t0}, "lines": [], "tilt": {}}
    t1 = time.time()
    v2 = C.measure(page, synth.DPI, s["side"])
    res["timing"]["v2"] = time.time() - t1
    meth = {"A_v2": {}}
    for ax in geom.AXES:
        a = (v2.get("axes") or {}).get(ax, {})
        meth["A_v2"][ax] = ({"status": "measured", "first_pct": a["first_pct"], "unc": a["uncertainty_pts"]}
                            if a.get("status") == "measured" else {"status": "abstained", "why": a.get("why") or v2.get("why")})
    t2 = time.time()
    g, frames = sample.geometry(page)
    res["geometry"] = g["status"]
    if frames is not None:
        bgr, valid = S.extract_bgr(page, frames)
        rep = S.represent(bgr, valid)
        col = sample.column_truth(s, truth, frames)
        res["timing"]["geometry_strips"] = time.time() - t2
        for mdl in models:
            t3 = time.time()
            outs = run_model(mdl, rep)
            t4 = time.time()
            el = LN.edge_lines(outs, frames)
            mm = LN.measure(el, frames, g["ppm"], mdl["T"], strips=rep[:, :3])
            res["timing"][f"net_{mdl['name']}"] = t4 - t3
            res["timing"][f"decode_{mdl['name']}"] = time.time() - t4
            support = {sd: el[sd]["support"] for sd in geom.SIDES if el[sd].get("support")}
            tw = geom.measure_lines(truth["outer_mm"], truth["inner_mm"], support)
            d = {}
            for ax in geom.AXES:
                p = mm["axes"][ax]
                if p["status"] == "measured":
                    d[ax] = {"status": "measured", "first_pct": p["first_pct"], "unc": p["uncertainty_pts"],
                             "worst": p["worst_local_pct"], "worst_unc": p["worst_uncertainty_pts"]}
                    if tw["axes"][ax].get("status") == "ok":
                        d[ax]["worst_true"] = tw["axes"][ax]["worst_local_pct"]
                else:
                    d[ax] = {"status": "abstained", "why": p.get("why")}
            meth[mdl["name"]] = d
            if mm.get("tilt") and mm["tilt"].get("print_deg") is not None and truth["measure"]["tilt"]["print_deg"] is not None:
                res["tilt"][mdl["name"]] = mm["tilt"]["print_deg"] - truth["measure"]["tilt"]["print_deg"]
            res["lines"] += _line_errors(el, frames, col, mdl["name"], keys.get("family"))
    else:
        for mdl in models:
            meth[mdl["name"]] = {ax: {"status": "abstained", "why": f"geometry: {g.get('why')}"} for ax in geom.AXES}
    tm = truth["measure"]
    for ax in geom.AXES:
        ta = tm["axes"][ax]
        res["axes"][ax] = {"expected": truth["expected"][ax], "true_first_pct": ta.get("first_pct"),
                           "methods": {}}
        for tag, d in meth.items():
            p = dict(d[ax])
            if p["status"] == "measured":
                p["err"] = p["first_pct"] - ta["first_pct"] if ta.get("status") == "ok" else float("nan")
                if "worst_true" in p:
                    p["worst_err"] = p["worst"] - p["worst_true"]
            res["axes"][ax]["methods"][tag] = p
    res["maxrss_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6
    return res


def synth_sets(models: list[dict], sets: list[str], out: Path, workers: int) -> None:
    from training.cardedge import dataset as DS, dataset2
    out.mkdir(parents=True, exist_ok=True)
    slim = [{k: m[k] for k in ("name", "onnx", "channels", "T")} for m in models]
    for name in sets:
        if name in dataset2.SETS2:
            gen, n = "v2", dataset2.SETS2[name][1]
        else:
            gen, n = "v1", DS.SETS[name][1]
        t = time.time()
        with ProcessPoolExecutor(workers) as ex, open(out / f"{name}.jsonl", "w") as f:
            for r in ex.map(eval_side, [(gen, name, i, slim) for i in range(n)], chunksize=2):
                f.write(json.dumps(r, default=float) + "\n")
        print(f"{name}: {n} sides in {time.time() - t:.0f} s", flush=True)


def real_sets(models: list[dict], out: Path, which: str = "dev") -> dict:
    """Real development (or M10) sides through every model, decoded with each model's temperature.
    Also stores the network lines for the visual overlays."""
    from training.cardedge import realdev
    out.mkdir(parents=True, exist_ok=True)
    real = realdev.load(repr_dtype=np.float32) if which == "dev" else realdev.load_m10()
    rows = {}
    for mdl in models:
        t = time.time()
        outs = [run_model(mdl, np.asarray(rep, np.float32)) for rep in real["reps"]]
        dt = (time.time() - t) / max(1, len(outs))
        dec = realdev.decode_all(outs, real, mdl["T"])
        rows[mdl["name"]] = {"decoded": dec, "metrics": realdev.metrics(dec, real), "net_seconds_per_side": dt}
        print(mdl["name"], json.dumps(rows[mdl["name"]]["metrics"]), flush=True)
    doc = {"which": which, "sides": [{k: m[k] for k in ("set", "id", "name", "side")} for m in real["metas"]],
           "v2": {f"{k[0]}|{k[1]}|{k[2]}": v for k, v in real["v2"].items()}, "models": rows,
           "v2_baseline": realdev.v2_baseline(real), "n_sides_total": real["n_sides_total"]}
    (out / f"real_{which}.json").write_text(json.dumps(doc, default=float))
    return doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["synth", "real"])
    ap.add_argument("--models", required=True)
    ap.add_argument("--names", required=True)
    ap.add_argument("--sets", default="")
    ap.add_argument("--which", default="dev")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=30)
    a = ap.parse_args()
    reg = json.loads(Path(a.models).expanduser().read_text())
    models = [{"name": n, **reg[n]} for n in a.names.split(",")]
    out = Path(a.out).expanduser()
    if a.cmd == "synth":
        synth_sets(models, [s for s in a.sets.split(",") if s], out, a.workers)
    else:
        real_sets(models, out, a.which)


if __name__ == "__main__":
    main()
