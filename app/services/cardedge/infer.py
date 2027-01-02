"""
CardEdge inference for one scan side (future integration interface; CARDEDGE_INTEGRATION.md).

Not called by the application. Disabled unless CARDEDGE_ENABLED is "1", and a model is used only
when its SHA-256 matches the pinned value, so a swapped file cannot be picked up silently.

    from app.services.cardedge import infer
    model = infer.load(path, sha256)                 # raises on a hash mismatch
    result = infer.measure_side(img_bgr, 600, model, temperature=T)

The result is a separate, versioned measurement ("cardedge-m0"), never a replacement for
centering-v2's: callers store it beside v2's, keep human corrections first, and show conflicts.
"""

from __future__ import annotations

import hashlib
import os
import time

import numpy as np

VERSION = "cardedge-m0"
OUTPUTS = ["outer", "inner", "vis"]


def enabled() -> bool:
    return os.environ.get("CARDEDGE_ENABLED", "0") == "1"


class Model:
    def __init__(self, path: str, sha256: str, net):
        self.path, self.sha256, self.net = path, sha256, net


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def load(path: str, sha256: str) -> Model:
    import cv2
    got = file_sha256(path)
    if got != sha256:
        raise ValueError(f"CardEdge model hash mismatch: {got} != pinned {sha256}")
    net = cv2.dnn.readNetFromONNX(path)
    net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
    return Model(path, sha256, net)


def run_network(model: Model, strips: np.ndarray) -> dict:
    model.net.setInput(strips.astype(np.float32))
    o, i, v = model.net.forward(OUTPUTS)
    return {"outer": np.asarray(o), "inner": np.asarray(i), "vis": np.asarray(v)}


def measure_side(img: np.ndarray, dpi, model: Model, temperature: float = 1.0, refine: bool = True) -> dict:
    """Geometry (shared with centering-v2), strips, network, lines, optional refinement and the
    measurement. Always returns status "measured" or "abstained" with reasons."""
    from app.services import card_geometry as CG
    from app.services.cardedge import lines as LN, strips as S
    t0 = time.time()
    base = {"version": VERSION, "model_sha256": model.sha256, "temperature": temperature, "refined": refine}
    g = CG.card_geometry(img, dpi)
    if g["status"] != "ok":
        return {**base, "status": "abstained", "why": f"geometry: {g['why']}", "stage": g.get("stage")}
    frames = S.frames(CG.lines_in_original(g), g["ppm"])
    x, _ = S.extract(img, frames)
    el = LN.edge_lines(run_network(model, x), frames)
    if refine:
        el = LN.refine(img, frames, el)
    m = LN.measure(el, frames, g["ppm"], temperature, strips=x)
    axes = {}
    for ax, a in m["axes"].items():
        axes[ax] = {k: (float(v) if isinstance(v, (float, np.floating)) else v) for k, v in a.items() if k != "sigma_mm"}
    lines_scan = {part: {s: [list(map(float, ln[0])), list(map(float, ln[1]))] for s, ln in d.items()}
                  for part, d in m["lines_scan"].items()}
    status = "measured" if any(a["status"] == "measured" for a in axes.values()) else "abstained"
    out = {**base, "status": status, "axes": axes, "lines_scan": lines_scan, "angle_deg": g["angle_deg"],
           "tilt": m.get("tilt"), "seconds": round(time.time() - t0, 3)}
    if refine:
        out["refine"] = {s: e.get("refine") for s, e in el.items()}
    if status == "abstained":
        out["why"] = "; ".join(f"{k}: {v.get('why')}" for k, v in axes.items())
    return out
