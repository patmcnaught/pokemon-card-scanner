"""
ONNX export and OpenCV DNN parity (M12 brief section 8.8; CARDEDGE_DESIGN section 9).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.export --ckpt CKPT --out MODEL.onnx [--check]

The check runs the ONNX file in OpenCV DNN (the same OpenCV version as the application venv,
5.1.0) on random inputs and on real synthetic strips from the shared extraction code, and
compares every output with PyTorch in eval mode. Target: max absolute difference 1e-4 on logits.
"""

from __future__ import annotations

import argparse
import hashlib
import json

import cv2
import numpy as np
import torch

from training.cardedge import model as M

NAMES = ["outer", "inner", "vis"]


def export(m: torch.nn.Module, path: str) -> None:
    m = m.eval().cpu()
    x = torch.zeros(1, getattr(m, "in_ch", 3), 128, 1120)
    torch.onnx.export(m, x, path, input_names=["strips"], output_names=NAMES, opset_version=17,
                      do_constant_folding=True, dynamic_axes={"strips": {0: "n"}, "outer": {0: "n"}, "inner": {0: "n"},
                                                             "vis": {0: "n"}}, dynamo=False)


def opencv_forward(path: str, x: np.ndarray) -> list[np.ndarray]:
    net = cv2.dnn.readNetFromONNX(path)
    net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
    net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
    net.setInput(x.astype(np.float32))
    return [np.asarray(o) for o in net.forward(NAMES)]


def parity(m: torch.nn.Module, path: str, inputs: dict) -> dict:
    m = m.eval().cpu()
    res = {}
    for name, x in inputs.items():
        with torch.no_grad():
            ref = [t.numpy() for t in m(torch.from_numpy(x))]
        got = opencv_forward(path, x)
        d = {n: float(np.abs(a.reshape(b.shape) - b).max()) for n, a, b in zip(NAMES, got, ref)}
        res[name] = {"max_abs_diff": d, "shapes": [list(g.shape) for g in got]}
    return res


def sha256(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=None, help="checkpoint (.pt); omitted: untrained weights, seed 0")
    ap.add_argument("--out", required=True)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    torch.manual_seed(0)
    m = M.CardEdgeM0()
    if a.ckpt:
        m.load_state_dict(torch.load(a.ckpt, map_location="cpu")["model"])
    export(m, a.out)
    info = {"onnx": a.out, "sha256": sha256(a.out), "opencv": cv2.__version__, "torch": torch.__version__}
    if a.check:
        from training.cardedge import sample
        rng = np.random.default_rng(0)
        r = sample.build("val", 3)
        info["parity"] = parity(m, a.out, {"random_batch4": rng.normal(0, 1, (4, 3, 128, 1120)).astype(np.float32),
                                           "synthetic_strips": r["x"].astype(np.float32)})
        import time
        net = cv2.dnn.readNetFromONNX(a.out)
        x8 = np.concatenate([r["x"], r["x"]]).astype(np.float32)
        net.setInput(x8)
        net.forward(NAMES)
        t = time.time()
        for _ in range(5):
            net.setInput(x8)
            net.forward(NAMES)
        info["opencv_per_card_s"] = round((time.time() - t) / 5, 4)
        info["opencv_threads"] = cv2.getNumThreads()
    print(json.dumps(info, indent=1))


if __name__ == "__main__":
    main()
