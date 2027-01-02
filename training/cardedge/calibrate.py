"""
Temperature calibration of the stated uncertainty on the validation set (CARDEDGE_DESIGN section 3,
step 6), split in halves: checkpoint choice already used the whole validation loss, so T is fitted
on the odd-indexed sides and its calibration checked on the even-indexed ones (Qwen4 critique,
finding 1). Both the network lines (B) and the refined lines (C) get their own T; C needs the
rendered pages, which are regenerated.

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.calibrate --ckpt BEST.pt --onnx BEST.onnx --out CAL.json
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from training.cardedge import metrics as MT


def _side(args):
    """Axis records for B and C at T = 1 for one validation side (regenerated)."""
    import cv2
    cv2.setNumThreads(1)
    from app.services.cardedge import lines as LN, strips as S
    from training.cardedge import sample
    from training.cardedge.evaluate import _net
    from training.cardedge.train import axis_records
    i, onnx = args
    r = sample.build("val", i)
    meta = {"measure": r["truth"]["measure"], "expected": r["truth"]["expected"], "spec": r["spec"]}
    if "x" not in r:
        return i, axis_records(meta, None), axis_records(meta, None)
    net = _net(onnx)
    net.setInput(r["x"].astype(np.float32))
    o, n_, v = net.forward(["outer", "inner", "vis"])
    outs = {"outer": np.asarray(o), "inner": np.asarray(n_), "vis": np.asarray(v)}
    el = LN.edge_lines(outs, r["frames"])
    rf = LN.refine(r["page"], r["frames"], el)
    ppm = r["g"]["ppm"]
    return i, axis_records(meta, LN.measure(el, r["frames"], ppm, 1.0, strips=r["x"])), axis_records(meta, LN.measure(rf, r["frames"], ppm, 1.0, strips=r["x"]))


def rescale(recs: list[dict], T: float) -> list[dict]:
    out = []
    for r in recs:
        r = dict(r)
        if r.get("unc") is not None:
            r["unc"] = r["unc"] * T
            if r["unc"] > 4.0:                     # the 4-point abstention rule applies after scaling
                r["status"], r["err"] = "abstained", None
        out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--workers", type=int, default=30)
    a = ap.parse_args()
    with ProcessPoolExecutor(a.workers) as ex:
        rows = list(ex.map(_side, [(i, a.onnx) for i in range(a.n)], chunksize=4))
    res = {}
    for k, tag in ((1, "B_net"), (2, "C_refined")):
        fit = [x for r in rows if r[0] % 2 == 1 for x in r[k]]
        chk = [x for r in rows if r[0] % 2 == 0 for x in r[k]]
        T = MT.temperature_for(fit)
        res[tag] = {"T": T, "fit_half": MT.summarise(rescale(fit, T)), "check_half": MT.summarise(rescale(chk, T)),
                    "check_half_T1": MT.summarise(chk)}
        print(tag, f"T={T:.3f}", "check-half inside 95%:", res[tag]["check_half"]["calibration_inside_95"],
              "coverage", round(res[tag]["check_half"]["coverage"], 4), "MAE", res[tag]["check_half"]["error"].get("mae"))
    Path(a.out).expanduser().write_text(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
