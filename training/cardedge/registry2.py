"""
Experiment 2 registry: one entry per trained model, compiled from the run folders, checkpoints,
exports and evaluation summaries (private: ~/pcs-private/cardedge/exp2/registry/registry.json).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.registry2 --notes NOTES.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

EXP2 = Path("~/pcs-private/cardedge/exp2").expanduser()


def sha256(p: Path) -> str | None:
    if not p.exists():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def run_entries(run: str) -> list[dict]:
    d = EXP2 / "experiments" / run
    cfg = json.loads((d / "config.json").read_text())
    rows = [json.loads(l) for l in (d / "history.jsonl").read_text().splitlines()]
    out = []
    for ms in cfg["models"]:
        m = ms["name"]
        tr = [r for r in rows if r["type"] == "train" and r["model"] == m]
        va = [r for r in rows if r["type"] == "val" and r["model"] == m]
        t0, t1 = (tr[0]["t"], tr[-1]["t"]) if tr else (None, None)
        best = min(va, key=lambda r: r["loss"]) if va else None
        ck = EXP2 / "checkpoints" / run / m
        out.append({
            "id": f"{run}/{m}", "run": run, "model": m, "commit": cfg["commit"], "dirty": cfg["dirty"], "generator": cfg["generator"],
            "architecture": f"CardEdge-M0 layout, context {ms['arch']}", "input": ms["repr"], "channels": ms["channels"],
            "params": cfg["params"][m], "seed": cfg["config"]["seed"], "data_seed": cfg["config"].get("data_seed", 0),
            "distinct_init": cfg.get("distinct_init", False), "models_sharing_stream": [x["name"] for x in cfg["models"]],
            "training": {k: cfg["config"][k] for k in ("lr", "warmup", "weight_decay", "batch", "steps", "ramp_frac")},
            "steps_done": tr[-1]["step"] if tr else 0, "strips": tr[-1]["strips"] if tr else 0,
            "wall_time_h": (t1 - t0) / 3600 + 100 / max(1e-9, tr[0]["strips_per_s"]) * cfg["config"]["batch"] / 3600 if tr else None,
            "hardware": {"strips_per_s_median": float(np.median([r["strips_per_s"] for r in tr])) if tr else None,
                         "data_wait_median": float(np.median([r["data_wait_frac"] for r in tr])) if tr else None,
                         "mps_driver_gb_max": max((r.get("mps_driver_gb") or 0) for r in tr) if tr else None,
                         "mem_free_pct_min": min(r["mem_free_pct"] for r in tr) if tr else None,
                         "thermal": sorted({r.get("thermal") for r in va})},
            "curves": str(d / "history.jsonl"),
            "validation": [{"step": r["step"], "loss": r["loss"], "coverage": r["coverage"], "p95": r["error"].get("p95"),
                            "conf_wrong": r["confidently_wrong"], "T": r["temperature_fit"],
                            "real_axes": (r.get("real") or {}).get("axes_total")} for r in va],
            "best_step": best["step"] if best else None,
            "checkpoints": {p.name: sha256(p) for p in sorted(ck.glob("*.pt")) if p.name in ("best.pt", "final.pt")},
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="")
    ap.add_argument("--notes", default=None, help="JSON {id: {evaluation, limitations, decision}}")
    a = ap.parse_args()
    runs = [r for r in a.runs.split(",") if r] or sorted(p.name for p in (EXP2 / "experiments").iterdir() if (p / "config.json").exists())
    models = json.loads((EXP2 / "models.json").read_text()) if (EXP2 / "models.json").exists() else {}
    notes = json.loads(Path(a.notes).expanduser().read_text()) if a.notes else {}
    reg = []
    for run in runs:
        for e in run_entries(run):
            for name, m in models.items():
                if Path(m["checkpoint"]).parent == EXP2 / "checkpoints" / run / e["model"]:
                    e.setdefault("exports", {})[name] = {"onnx": m["onnx"], "sha256": m["sha256"], "T": m["T"],
                                                         "from": Path(m["checkpoint"]).name, "parity": m["parity_max_abs_diff"]}
            e.update(notes.get(e["id"], {}))
            reg.append(e)
    reg.append({"id": "exp1/M0", "run": "exp1", "model": "M0", "generator": "cardedge-synth-1", "input": "lab3", "params": 1380579,
                "steps_done": 25000, "strips": 800000, "wall_time_h": 1.87, "exports": {"M0": models.get("M0")}, **notes.get("exp1/M0", {})})
    (EXP2 / "registry").mkdir(exist_ok=True)
    (EXP2 / "registry" / "registry.json").write_text(json.dumps(reg, indent=1, default=float))
    print(f"{len(reg)} entries -> {EXP2 / 'registry' / 'registry.json'}")


if __name__ == "__main__":
    main()
