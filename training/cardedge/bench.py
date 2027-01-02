"""
Hardware validation for CardEdge on sol (M12 brief section 8.7): generation throughput by worker
count, training throughput and memory on MPS and CPU by batch size, inference latency.

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.bench --out ~/pcs-private/cardedge/diagnostics/bench.json

MPS fallback to the CPU is disabled (PYTORCH_ENABLE_MPS_FALLBACK=0), so any unsupported operation
raises instead of silently running on the CPU.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "0")

import numpy as np  # noqa: E402
import torch  # noqa: E402


def _gen(args):
    import cv2
    cv2.setNumThreads(1)
    from training.cardedge import sample
    i0, n = args
    t = time.time()
    ok = 0
    for i in range(i0, i0 + n):
        r = sample.build("train", 900_000_000 + i)
        ok += "x" in r
    return n, ok, time.time() - t


def gen_throughput(workers: int, per_worker: int) -> dict:
    t = time.time()
    with ProcessPoolExecutor(workers) as ex:
        res = list(ex.map(_gen, [(w * per_worker, per_worker) for w in range(workers)]))
    dt = time.time() - t
    n = sum(r[0] for r in res)
    return {"workers": workers, "sides": n, "seconds": round(dt, 1), "sides_per_s": round(n / dt, 1),
            "strips_per_s": round(4 * n / dt, 1), "per_side_s": round(float(np.mean([r[2] / r[0] for r in res])), 3)}


def _batch(B, dev):
    from training.cardedge.tests.test_model import _batch as tb
    b = tb(B)
    return {k: v.to(dev) for k, v in b.items()}


def train_throughput(dev: str, B: int, steps: int = 12) -> dict:
    from training.cardedge import model as M
    torch.manual_seed(0)
    m = M.CardEdgeM0().to(dev).train()
    opt = torch.optim.AdamW(m.parameters(), 1e-3, weight_decay=1e-4)
    x = torch.randn(B, 3, 128, 1120, device=dev)
    b = _batch(B, dev)
    def sync():
        if dev == "mps":
            torch.mps.synchronize()
    for i in range(steps + 3):
        if i == 3:
            sync()
            t = time.time()
        loss, _ = M.losses(m(x), b, 1.0)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
    sync()
    dt = (time.time() - t) / steps
    out = {"device": dev, "batch": B, "step_s": round(dt, 4), "strips_per_s": round(B / dt, 1)}
    if dev == "mps":
        out["mps_allocated_gb"] = round(torch.mps.current_allocated_memory() / 1e9, 2)
        out["mps_driver_gb"] = round(torch.mps.driver_allocated_memory() / 1e9, 2)
        torch.mps.empty_cache()
    return out


def infer_latency(dev: str, reps: int = 10) -> dict:
    from training.cardedge import model as M
    torch.set_num_threads(os.cpu_count() or 8)
    m = M.CardEdgeM0().to(dev).eval()
    x = torch.randn(8, 3, 128, 1120, device=dev)                 # one card: two sides, four strips each
    with torch.no_grad():
        for _ in range(2):
            m(x)
        if dev == "mps":
            torch.mps.synchronize()
        t = time.time()
        for _ in range(reps):
            m(x)
        if dev == "mps":
            torch.mps.synchronize()
    return {"device": dev, "per_card_s": round((time.time() - t) / reps, 4), "threads": torch.get_num_threads()}


def memory_pressure() -> str:
    try:
        return subprocess.run(["memory_pressure"], capture_output=True, text=True, timeout=20).stdout.strip().splitlines()[-1]
    except Exception as e:  # noqa: BLE001
        return f"unavailable: {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", default="8,16,24,30")
    ap.add_argument("--per-worker", type=int, default=12)
    a = ap.parse_args()
    res = {"host": platform.node().split(".")[0], "torch": torch.__version__, "mps": torch.backends.mps.is_available(),
           "cpu_count": os.cpu_count(), "memory_before": memory_pressure()}
    res["generation"] = [gen_throughput(int(w), a.per_worker) for w in a.workers.split(",")]
    print(json.dumps(res["generation"]), flush=True)
    res["train"] = []
    for B in (16, 32, 64, 128):
        res["train"].append(train_throughput("mps", B))
        print(res["train"][-1], flush=True)
    for B in (32,):
        res["train"].append(train_throughput("cpu", B, steps=3))
        print(res["train"][-1], flush=True)
    res["inference"] = [infer_latency("cpu"), infer_latency("mps")]
    print(res["inference"], flush=True)
    res["memory_after"] = memory_pressure()
    res["maxrss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)
    open(os.path.expanduser(a.out), "w").write(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
