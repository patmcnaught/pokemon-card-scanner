"""
CardEdge-M0 training (M12 Experiment 1; CARDEDGE_DESIGN sections 8 and 10).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.train --name exp1 [--resume]
  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.train --name overfit --fixed ~/pcs-private/cardedge/datasets/overfit \
      --steps 800 --val-every-strips 0

Approved configuration (defaults): AdamW, lr 1e-3, 500 warm-up steps then cosine decay to zero,
weight decay 1e-4, batch 32 strips, 25,000 steps (800,000 strips), validation every 100,000
strips. Writes to ~/pcs-private/cardedge/: experiments/NAME (config, history.jsonl, log.txt,
validation results) and checkpoints/NAME (last.pt, best.pt, final.pt, periodic step files).

Cancellation: Ctrl-C, SIGTERM or a file named STOP in the experiment folder saves last.pt and
exits; --resume continues from last.pt (optimizer, schedule and step restored; the data stream
continues on side indexes never used before). Steps with a non-finite loss are skipped and
counted; 20 in a row stop the run. Memory pressure (kern.memorystatus_level below 20% free)
pauses training until it recovers.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "0")

import numpy as np  # noqa: E402
import torch  # noqa: E402

from training.cardedge import data as D, metrics as MT, model as M  # noqa: E402

PRIV = Path("~/pcs-private/cardedge").expanduser()
DEFAULTS = {"lr": 1e-3, "warmup": 500, "weight_decay": 1e-4, "batch": 32, "steps": 25000,
            "val_every_strips": 100_000, "ckpt_every": 1000, "workers": 28, "seed": 0, "ramp_frac": 0.10,
            "val_set": str(PRIV / "datasets" / "val"), "val_sides": 2000}


def lr_at(step: int, cfg: dict) -> float:
    if step < cfg["warmup"]:
        return cfg["lr"] * (step + 1) / cfg["warmup"]
    t = (step - cfg["warmup"]) / max(1, cfg["steps"] - cfg["warmup"])
    return cfg["lr"] * 0.5 * (1 + math.cos(math.pi * min(1.0, t)))


def mem_free_pct() -> int:
    try:
        return int(subprocess.run(["sysctl", "-n", "kern.memorystatus_level"], capture_output=True, text=True,
                                  timeout=5).stdout.strip())
    except Exception:  # noqa: BLE001
        return 100


def thermal() -> str:
    try:
        out = subprocess.run(["pmset", "-g", "therm"], capture_output=True, text=True, timeout=5).stdout
        return " ".join(l.strip() for l in out.splitlines() if "=" in l) or "no thermal warning"
    except Exception as e:  # noqa: BLE001
        return f"unavailable: {e}"


# ------------------------------------------------------------------ validation

def batch_from_store(x, metas, idx: list[int], u: np.ndarray) -> dict:
    recs = []
    for i in idx:
        m = metas[i]
        for k in range(4):
            r = {"x": np.asarray(x[i, k]), "lines": np.nan_to_num(m["lines"][k]).astype(np.float32)}
            for key in D.KEYS:
                r[key] = m[key][k]
            r["family"], r["edge"] = np.int64(0), np.int64(k)
            recs.append(r)
    b = D.collate(recs)
    return b


@torch.no_grad()
def outputs_for(model, x, idx: list[int], dev) -> list[dict]:
    """Network outputs (numpy, per side) for stored sides."""
    res = []
    for j in range(0, len(idx), 16):
        ch = idx[j:j + 16]
        xb = torch.from_numpy(np.stack([np.asarray(x[i]) for i in ch]).reshape(-1, 3, 128, 1120)).to(dev).float()
        o, n_, v = model(xb)
        o, n_, v = o.cpu().numpy(), n_.cpu().numpy(), v.cpu().numpy()
        for q in range(len(ch)):
            res.append({"outer": o[4 * q:4 * q + 4], "inner": n_[4 * q:4 * q + 4], "vis": v[4 * q:4 * q + 4]})
    return res


def axis_records(meta: dict, m: dict | None) -> list[dict]:
    """Axis records of one side against its truth (m: lines.measure result, None when the
    geometry abstained)."""
    recs = []
    t = meta["measure"]
    for ax, exp in meta["expected"].items():
        r = {"expected": exp, "family": meta["spec"]["family"], "side": meta["spec"]["side"], "axis": ax,
             "status": "abstained", "err": None, "unc": None}
        if m is not None and m["axes"][ax]["status"] == "measured":
            p = m["axes"][ax]
            r["status"] = "measured"
            r["unc"] = p["uncertainty_pts"]
            ta = t["axes"][ax]
            r["err"] = p["first_pct"] - ta["first_pct"] if ta.get("status") == "ok" else float("nan")
            if m.get("tilt") and t["tilt"]["print_deg"] is not None and m["tilt"].get("print_deg") is not None:
                r["tilt_err"] = m["tilt"]["print_deg"] - t["tilt"]["print_deg"]
        elif m is not None:
            r["why"] = m["axes"][ax].get("why")
        else:
            r["why"] = "geometry abstained"
        recs.append(r)
    return recs


def validate(model, store, dev, n_sides: int, temperature: float = 1.0) -> dict:
    from app.services.cardedge import lines as LN
    from training.cardedge.dataset import frames_of
    x, metas = store
    model.eval()
    idx_ok = [i for i in range(min(n_sides, len(metas))) if metas[i]["geometry"] == "ok"]
    u = np.arange(140) * 8 + 4.0
    # loss on stored strips
    tot, parts, nb = 0.0, {}, 0
    with torch.no_grad():
        for j in range(0, len(idx_ok), 8):
            b = D.to_device(batch_from_store(x, metas, idx_ok[j:j + 8], u), dev)
            b["u"] = torch.from_numpy(u.astype(np.float32)).to(dev)
            loss, p = M.losses(model(b["x"]), b, 1.0)
            tot += float(loss)
            for k, v in p.items():
                parts[k] = parts.get(k, 0.0) + float(v)
            nb += 1
    outs = outputs_for(model, x, idx_ok, dev)
    recs = []
    oi = {i: o for i, o in zip(idx_ok, outs)}
    for i in range(min(n_sides, len(metas))):
        meta = metas[i]
        if i not in oi:
            recs += axis_records(meta, None)
            continue
        fr = frames_of(meta)
        el = LN.edge_lines(oi[i], fr)
        recs += axis_records(meta, LN.measure(el, fr, meta["ppm"], temperature, strips=np.asarray(x[i])))
    model.train()
    s = MT.summarise(recs)
    s["loss"] = tot / max(1, nb)
    s["loss_parts"] = {k: v / max(1, nb) for k, v in parts.items()}
    s["temperature_fit"] = MT.temperature_for(recs)
    return s


# ------------------------------------------------------------------ training

class FixedSet(torch.utils.data.IterableDataset):
    """Repeats a fixed stored set forever (the overfitting sanity check)."""

    def __init__(self, path: str):
        from training.cardedge.dataset import load
        self.x, self.metas = load(path)
        self.idx = [i for i, m in enumerate(self.metas) if m["geometry"] == "ok"]

    def __iter__(self):
        rng = np.random.default_rng(0)
        u = np.arange(140) * 8 + 4.0
        while True:
            for i in rng.permutation(self.idx):
                b = batch_from_store(self.x, self.metas, [int(i)], u)
                for k in range(4):
                    yield {kk: vv[k] for kk, vv in b.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--fixed", default=None, help="train on a fixed stored set (overfit check)")
    for k, v in DEFAULTS.items():
        ap.add_argument("--" + k.replace("_", "-"), type=type(v), default=None)
    a = ap.parse_args()
    exp_dir, ck_dir = PRIV / "experiments" / a.name, PRIV / "checkpoints" / a.name
    exp_dir.mkdir(parents=True, exist_ok=True)
    ck_dir.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULTS)
    if a.resume and (exp_dir / "config.json").exists():
        cfg.update(json.loads((exp_dir / "config.json").read_text())["config"])
    for k in DEFAULTS:
        v = getattr(a, k)
        if v is not None:
            cfg[k] = v
    cfg["fixed"] = a.fixed
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    torch.manual_seed(cfg["seed"])
    np.random.seed(cfg["seed"])
    model = M.CardEdgeM0().to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=cfg["lr"], weight_decay=cfg["weight_decay"])
    step, best, resumes, skipped = 0, float("inf"), 0, 0
    if a.resume and (ck_dir / "last.pt").exists():
        ck = torch.load(ck_dir / "last.pt", map_location="cpu")
        model.load_state_dict(ck["model"])
        opt.load_state_dict(ck["opt"])
        step, best, resumes, skipped = ck["step"], ck["best"], ck["resumes"] + 1, ck.get("skipped", 0)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "app", "training"], capture_output=True, text=True).stdout.strip())
    from training.cardedge import synth
    meta = {"config": cfg, "commit": commit, "dirty": dirty, "generator": synth.GEN_VERSION, "torch": torch.__version__,
            "device": dev, "params": M.n_params(model), "resumes": resumes, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            "data_base_index": resumes * D.RESUME_STRIDE}
    (exp_dir / "config.json").write_text(json.dumps(meta, indent=1))
    log = open(exp_dir / "log.txt", "a")
    hist = open(exp_dir / "history.jsonl", "a")

    def say(msg: str):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    stop = {"flag": False}
    def handler(sig, frm):
        stop["flag"] = True
    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)

    def save(path: Path, extra: dict | None = None):
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "step": step, "best": best,
                    "resumes": resumes, "skipped": skipped, "config": cfg, "commit": commit, **(extra or {})}, path)

    if a.fixed:
        from torch.utils.data import DataLoader
        dl = DataLoader(FixedSet(a.fixed), batch_size=cfg["batch"], collate_fn=D.collate, num_workers=0)
        stats_dir = None
    else:
        stats_dir = str(exp_dir / "workers")
        Path(stats_dir).mkdir(exist_ok=True)
        dl = D.loader(resumes * D.RESUME_STRIDE, cfg["workers"], cfg["batch"], stats_dir)
    store = None
    if cfg["val_every_strips"]:
        from training.cardedge.dataset import load
        store = load(cfg["val_set"])
    val_every = max(1, cfg["val_every_strips"] // cfg["batch"]) if cfg["val_every_strips"] else 0
    u_t = torch.from_numpy((np.arange(140) * 8 + 4.0).astype(np.float32)).to(dev)
    say(f"start {a.name} step {step}/{cfg['steps']} device {dev} params {M.n_params(model)} workers {cfg['workers']} "
        f"batch {cfg['batch']} resumes {resumes} commit {commit[:8]}{' dirty' if dirty else ''}")
    model.train()
    it = iter(dl)
    t_win, n_win, wait_win = time.time(), 0, 0.0
    bad_run = 0
    agg = {}
    while step < cfg["steps"]:
        if stop["flag"] or (exp_dir / "STOP").exists():
            save(ck_dir / "last.pt")
            say(f"stopped at step {step}: last.pt saved")
            break
        t0 = time.time()
        b = next(it)
        wait_win += time.time() - t0
        b = D.to_device(b, dev)
        b["u"] = u_t
        lr = lr_at(step, cfg)
        for g in opt.param_groups:
            g["lr"] = lr
        ramp = min(1.0, step / max(1, cfg["ramp_frac"] * cfg["steps"]))
        loss, parts = M.losses(model(b["x"]), b, ramp)
        if not torch.isfinite(loss):
            skipped += 1
            bad_run += 1
            say(f"non-finite loss at step {step} (skipped {skipped})")
            if bad_run >= 20:
                save(ck_dir / "last.pt")
                say("20 non-finite losses in a row: stopping")
                import multiprocessing as mp
                for ch in mp.active_children():
                    ch.terminate()
                sys.exit(2)
            continue
        bad_run = 0
        opt.zero_grad(set_to_none=True)
        loss.backward()
        gn = torch.nn.utils.clip_grad_norm_(model.parameters(), 10.0)
        opt.step()
        step += 1
        n_win += 1
        for k, v in parts.items():
            agg[k] = agg.get(k, 0.0) + float(v)
        agg["loss"] = agg.get("loss", 0.0) + float(loss)
        agg["gn"] = agg.get("gn", 0.0) + float(gn)
        if step % 100 == 0 or step == cfg["steps"]:
            dt = time.time() - t_win
            rec = {"step": step, "strips": step * cfg["batch"], "lr": lr, "ramp": ramp,
                   **{k: v / n_win for k, v in agg.items()}, "strips_per_s": n_win * cfg["batch"] / dt,
                   "data_wait_frac": wait_win / dt, "mem_free_pct": mem_free_pct(), "t": time.time()}
            if dev == "mps":
                rec["mps_driver_gb"] = torch.mps.driver_allocated_memory() / 1e9
            if stats_dir:
                rec["stream"] = D.geometry_abstained(stats_dir)
            hist.write(json.dumps({"type": "train", **rec}) + "\n")
            hist.flush()
            say(f"step {step} loss {rec['loss']:.4f} cls {rec['cls']:.3f} reg {rec['reg']:.4f} line {rec['line']:.4f} "
                f"vis {rec['vis']:.3f} lr {lr:.2e} {rec['strips_per_s']:.0f} strips/s wait {rec['data_wait_frac']:.0%} "
                f"mem free {rec['mem_free_pct']}%")
            t_win, n_win, wait_win, agg = time.time(), 0, 0.0, {}
            while rec["mem_free_pct"] < 20 and not stop["flag"]:
                say(f"memory pressure: {rec['mem_free_pct']}% free, pausing 30 s")
                time.sleep(30)
                rec["mem_free_pct"] = mem_free_pct()
        if step % cfg["ckpt_every"] == 0:
            save(ck_dir / "last.pt")
            if step % (5 * cfg["ckpt_every"]) == 0:
                save(ck_dir / f"step_{step:06d}.pt")
        if store is not None and val_every and (step % val_every == 0 or step == cfg["steps"]):
            tv = time.time()
            v = validate(model, store, dev, cfg["val_sides"])
            v.update(step=step, strips=step * cfg["batch"], seconds=time.time() - tv, thermal=thermal())
            hist.write(json.dumps({"type": "val", **v}) + "\n")
            hist.flush()
            say(f"VAL step {step}: loss {v['loss']:.4f} coverage {v['coverage']:.1%} MAE {v['error'].get('mae', float('nan')):.3f} "
                f"p95 {v['error'].get('p95', float('nan')):.3f} max {v['error'].get('max', float('nan')):.2f} "
                f"conf-wrong {v['confidently_wrong']} false-meas {v['false_measurements']} "
                f"calib {v['calibration_inside_95']} T {v['temperature_fit']:.2f} ({v['seconds']:.0f} s) {v['thermal']}")
            if v["loss"] < best:
                best = v["loss"]
                save(ck_dir / "best.pt", {"val": v})
                say(f"best checkpoint at step {step}")
    else:
        save(ck_dir / "final.pt")
        save(ck_dir / "last.pt")
        say(f"finished {step} steps: final.pt saved")
    log.close()
    hist.close()
    # stop the persistent data workers explicitly, then exit without waiting on their queues
    import multiprocessing as mp
    for ch in mp.active_children():
        ch.terminate()
    for ch in mp.active_children():
        ch.join(timeout=10)
    os._exit(0)


if __name__ == "__main__":
    main()
