"""
Prepare Experiment 2 candidates for evaluation: ONNX export, OpenCV DNN parity, temperature.

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.prepare2 --out ~/pcs-private/cardedge/exp2/models.json \
      NAME=CHECKPOINT[:REPR[:ARCH]] ...

M0 is prepared from Experiment 1's checkpoint with its own (unchanged) CIELAB input. The temperature
is fitted on the odd val2 sides and checked on the even ones (Experiment 1's procedure), for network
lines only. Exports go to ~/pcs-private/cardedge/exp2/exports/NAME.onnx with their SHA-256.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from training.cardedge import export as EX, metrics as MT, model as M
from training.cardedge.calibrate import rescale
from training.cardedge.train import axis_records

EXP2 = Path("~/pcs-private/cardedge/exp2").expanduser()


def load_ckpt(path: str, repr_name: str | None, arch: str | None):
    from app.services.cardedge import strips as S
    ck = torch.load(path, map_location="cpu")
    spec = ck.get("spec") or {"repr": repr_name or "lab3", "arch": arch or "m0"}
    rep = repr_name or spec["repr"]
    ar = arch or spec.get("arch", "m0")
    ch = list(S.REPR_CHANNELS[rep])
    m = M.CardEdgeM0(in_ch=len(ch), ctx=ar)
    m.load_state_dict(ck["model"])
    return m.eval(), {"repr": rep, "arch": ar, "channels": ch, "step": ck.get("step"), "commit": ck.get("commit")}


def calibrate(m, channels, n_sides: int = 1000) -> dict:
    from app.services.cardedge import lines as LN
    from training.cardedge import dataset2
    from training.cardedge.dataset import frames_of
    from training.cardedge.train2 import forward_sides
    x, metas = dataset2.load(str(EXP2 / "datasets" / "val2"))
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    m = m.to(dev)
    idx = [i for i in range(min(n_sides, len(metas))) if metas[i]["geometry"] == "ok"]
    outs = dict(zip(idx, forward_sides(m, [x[i] for i in idx], channels, dev)))
    odd, even = [], []
    for i in range(min(n_sides, len(metas))):
        if i in outs:
            fr = frames_of(metas[i])
            el = LN.edge_lines(outs[i], fr)
            recs = axis_records(metas[i], LN.measure(el, fr, metas[i]["ppm"], 1.0, max_unc=1e9, strips=np.asarray(x[i][:, :3], np.float32)))
        else:
            recs = axis_records(metas[i], None)
        (odd if i % 2 else even).extend(recs)
    T = MT.temperature_for(odd)
    m.cpu()
    return {"T": T, "fit_odd": MT.summarise(rescale(odd, T)), "check_even": MT.summarise(rescale(even, T))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--fixed-t", action="append", default=[], help="NAME=T: keep a frozen temperature, no calibration")
    ap.add_argument("items", nargs="+")
    a = ap.parse_args()
    out_p = Path(a.out).expanduser()
    reg = json.loads(out_p.read_text()) if out_p.exists() else {}
    (EXP2 / "exports").mkdir(parents=True, exist_ok=True)
    for item in a.items:
        name, rest = item.split("=", 1)
        bits = rest.split(":")
        m, info = load_ckpt(bits[0], bits[1] if len(bits) > 1 else None, bits[2] if len(bits) > 2 else None)
        onnx = str(EXP2 / "exports" / f"{name}.onnx")
        EX.export(m, onnx)
        rng = np.random.default_rng(0)
        par = EX.parity(m, onnx, {"random": rng.normal(0, 1, (4, len(info["channels"]), 128, 1120)).astype(np.float32)})
        fixed = dict(x.split("=") for x in a.fixed_t)
        cal = ({"T": float(fixed[name]), "fit_odd": None, "check_even": None} if name in fixed else calibrate(m, info["channels"]))
        reg[name] = {"checkpoint": bits[0], "onnx": onnx, "sha256": EX.sha256(onnx), **info, "T": cal["T"],
                     "parity_max_abs_diff": max(par["random"]["max_abs_diff"].values()), "params": M.n_params(m),
                     "calibration": None if cal["fit_odd"] is None else
                     {k: {kk: cal[k][kk] for kk in ("coverage", "calibration_inside_95", "confidently_wrong", "false_measurements", "error")}
                      for k in ("fit_odd", "check_even")}}
        print(name, json.dumps({k: reg[name][k] for k in ("T", "parity_max_abs_diff", "params", "step")}),
              "even-side inside 95%:", (reg[name]["calibration"] or {}).get("check_even", {}).get("calibration_inside_95"), flush=True)
        out_p.write_text(json.dumps(reg, indent=1, default=float))


if __name__ == "__main__":
    main()
