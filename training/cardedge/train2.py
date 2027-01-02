"""
Experiment 2 training: several candidates trained side by side on ONE shared data stream
(CARDEDGE_EXPERIMENT_2.md section 5).

Every candidate sees exactly the same batches in the same order (the same rendered generator-v2
sides), differing only in the input channels it takes from the shared representation and, where
named, its architecture. Procedural generation is the bottleneck (Experiment 1: the GPU waited 71%
of the time), so sharing the stream makes a controlled comparison nearly free.

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.train2 --name exp2-screen \
      --models M1:lab3,M2:lum1,M3:geo3,M4:labgeo5 --steps 6250 --workers 31

Model spec NAME:REPR[:ARCH] with REPR in strips.REPR_CHANNELS and ARCH "m0" (default) or "wide".
Configuration as Experiment 1 (AdamW 1e-3, 500 warm-up, cosine to 0, wd 1e-4, batch 32, loss weights
and 10% ramp, gradient clip 10), each model initialised with torch seed `seed` (+ model offset if
--distinct-init). Validation on the stored val2 set (loss, synthetic coverage and errors with a
temperature fitted on val2) and on the real development strips (coverage, repeatability and
agreement with centering-v2 at that temperature; monitoring and candidate selection only).
Best checkpoint per model by val2 loss. Cancellation and resume as train.py.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "0")

import numpy as np  # noqa: E402
import torch  # noqa: E402
from torch.utils.data import DataLoader, IterableDataset, get_worker_info  # noqa: E402

from training.cardedge import data as D, metrics as MT, model as M  # noqa: E402
from training.cardedge.train import lr_at, mem_free_pct, thermal, axis_records  # noqa: E402

PRIV = Path("~/pcs-private/cardedge").expanduser()
EXP2 = PRIV / "exp2"
DEFAULTS = {"lr": 1e-3, "warmup": 500, "weight_decay": 1e-4, "batch": 32, "steps": 6250, "val_every_strips": 40_000,
            "ckpt_every": 500, "workers": 31, "seed": 0, "data_seed": 0, "ramp_frac": 0.10,
            "val_set": str(EXP2 / "datasets" / "val2"), "val_sides": 1000}
KEYS = D.KEYS


class Stream2(IterableDataset):
    """Generator-v2 training sides rendered on the fly: worker w of n renders indexes
    base + w, base + w + n, ... (base = data_seed offset + resume stride), 4 strips per side, a per-
    worker shuffle buffer. x is the 5-channel representation in float16."""

    def __init__(self, base: int, stats_dir: str | None, buffer: int = 64):
        self.base, self.stats_dir, self.buffer = base, stats_dir, buffer

    def __iter__(self):
        import cv2
        cv2.setNumThreads(1)
        torch.set_num_threads(1)
        from training.cardedge import sample2
        wi = get_worker_info()
        w, n = (wi.id, wi.num_workers) if wi else (0, 1)
        rng = random.Random(self.base + w)
        buf, stats = [], {"sides": 0, "geometry_abstained": 0, "low_contrast_cols": 0, "first_index": self.base + w}
        i = self.base + w
        while True:
            r = sample2.build("train", i)
            i += n
            stats["sides"] += 1
            if "x" not in r:
                stats["geometry_abstained"] += 1
            else:
                stats["low_contrast_cols"] += r["low_contrast_cols"]
                for k in range(4):
                    rec = {"x": r["x"][k].astype(np.float16), "lines": np.nan_to_num(r["lines"][k]).astype(np.float32),
                           "family": np.int64(0), "edge": np.int64(k)}
                    for key in KEYS:
                        rec[key] = r[key][k]
                    buf.append(rec)
            if self.stats_dir and stats["sides"] % 100 == 0:
                stats["last_index"] = i - n
                Path(self.stats_dir, f"worker{w}.json").write_text(json.dumps(stats))
            while len(buf) >= self.buffer:
                yield buf.pop(rng.randrange(len(buf)))


def parse_models(spec: str) -> list[dict]:
    from app.services.cardedge import strips as S
    out = []
    for part in spec.split(","):
        bits = part.split(":")
        name, rep = bits[0], bits[1]
        arch = bits[2] if len(bits) > 2 else "m0"
        if rep not in S.REPR_CHANNELS or arch not in ("m0", "wide"):
            raise SystemExit(f"bad model spec {part}")
        out.append({"name": name, "repr": rep, "arch": arch, "channels": list(S.REPR_CHANNELS[rep])})
    return out


def build_model(ms: dict, seed: int):
    torch.manual_seed(seed)
    return M.CardEdgeM0(in_ch=len(ms["channels"]), ctx=ms["arch"])


@torch.no_grad()
def forward_sides(model, x_sides, channels, dev, bs: int = 16) -> list[dict]:
    """x_sides: array-like (N, 4, 5, D, A). Returns per-side numpy outputs."""
    res = []
    ch = torch.tensor(channels, device=dev)
    for j in range(0, len(x_sides), bs):
        xb = torch.from_numpy(np.ascontiguousarray(np.stack([np.asarray(x_sides[i]) for i in range(j, min(j + bs, len(x_sides)))])))
        n = xb.shape[0]
        xb = xb.reshape((-1,) + tuple(xb.shape[2:])).to(dev).float().index_select(1, ch)
        o, i_, v = model(xb)
        o, i_, v = o.cpu().numpy(), i_.cpu().numpy(), v.cpu().numpy()
        for q in range(n):
            res.append({"outer": o[4 * q:4 * q + 4], "inner": i_[4 * q:4 * q + 4], "vis": v[4 * q:4 * q + 4]})
    return res


def validate(model, ms, store, real, dev, n_sides: int) -> dict:
    from app.services.cardedge import lines as LN
    from training.cardedge import realdev
    from training.cardedge.dataset import frames_of
    from training.cardedge.train import batch_from_store
    x, metas = store
    model.eval()
    idx_ok = [i for i in range(min(n_sides, len(metas))) if metas[i]["geometry"] == "ok"]
    u = np.arange(140) * 8 + 4.0
    ch = torch.tensor(ms["channels"], device=dev)
    tot, parts, nb = 0.0, {}, 0
    with torch.no_grad():
        for j in range(0, len(idx_ok), 8):
            b = D.to_device(batch_from_store(x, metas, idx_ok[j:j + 8], u), dev)
            b["u"] = torch.from_numpy(u.astype(np.float32)).to(dev)
            loss, p = M.losses(model(b["x"].index_select(1, ch)), b, 1.0)
            tot += float(loss)
            for k, v in p.items():
                parts[k] = parts.get(k, 0.0) + float(v)
            nb += 1
    outs = forward_sides(model, [x[i] for i in idx_ok], ms["channels"], dev)
    oi = dict(zip(idx_ok, outs))
    meas = {}
    for i in range(min(n_sides, len(metas))):
        if i in oi:
            fr = frames_of(metas[i])
            el = LN.edge_lines(oi[i], fr)
            meas[i] = (el, fr)
    # temperature on val2 (network lines), then the measurement at that temperature
    recs1 = []
    for i in range(min(n_sides, len(metas))):
        if i in meas:
            el, fr = meas[i]
            recs1 += axis_records(metas[i], LN.measure(el, fr, metas[i]["ppm"], 1.0, max_unc=1e9, strips=np.asarray(x[i][:, :3], np.float32)))
        else:
            recs1 += axis_records(metas[i], None)
    # T enters measure() only through the stated uncertainty and the 4-point rule, so rescaling the
    # T = 1 records is exact (calibrate.rescale)
    from training.cardedge.calibrate import rescale
    T = MT.temperature_for(recs1)
    recs = rescale(recs1, T)
    s = MT.summarise(recs)
    s["loss"] = tot / max(1, nb)
    s["loss_parts"] = {k: v / max(1, nb) for k, v in parts.items()}
    s["temperature_fit"] = T
    s["by_family"] = {k: {"coverage": v["coverage"], "confidently_wrong": v["confidently_wrong"], "p95": v["error"].get("p95")}
                      for k, v in MT.by(recs, "family").items()}
    if real is not None:
        routs = forward_sides(model, real["reps"], ms["channels"], dev)
        s["real"] = realdev.metrics(realdev.decode_all(routs, real, T), real)
    model.train()
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--models", required=True)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--no-real", action="store_true")
    ap.add_argument("--distinct-init", action="store_true")
    for k, v in DEFAULTS.items():
        ap.add_argument("--" + k.replace("_", "-"), type=type(v), default=None)
    a = ap.parse_args()
    exp_dir, ck_root = EXP2 / "experiments" / a.name, EXP2 / "checkpoints" / a.name
    exp_dir.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULTS)
    if a.resume and (exp_dir / "config.json").exists():
        cfg.update(json.loads((exp_dir / "config.json").read_text())["config"])
    for k in DEFAULTS:
        v = getattr(a, k)
        if v is not None:
            cfg[k] = v
    mspecs = parse_models(a.models)
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    np.random.seed(cfg["seed"])
    models, opts = [], []
    for j, ms in enumerate(mspecs):
        m = build_model(ms, cfg["seed"] + (j if a.distinct_init else 0)).to(dev)
        models.append(m)
        opts.append(torch.optim.AdamW(m.parameters(), lr=cfg["lr"], weight_decay=cfg["weight_decay"]))
        (ck_root / ms["name"]).mkdir(parents=True, exist_ok=True)
    step, resumes = 0, 0
    best = {ms["name"]: float("inf") for ms in mspecs}
    if a.resume:
        for ms, m, o in zip(mspecs, models, opts):
            ck = torch.load(ck_root / ms["name"] / "last.pt", map_location="cpu")
            m.load_state_dict(ck["model"])
            o.load_state_dict(ck["opt"])
            step, resumes, best[ms["name"]] = ck["step"], ck["resumes"] + 1, ck["best"]
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "app", "training"], capture_output=True, text=True).stdout.strip())
    from training.cardedge import synth2
    base = cfg["data_seed"] * 100_000_000 + resumes * D.RESUME_STRIDE
    meta = {"config": cfg, "models": mspecs, "commit": commit, "dirty": dirty, "generator": synth2.GEN_VERSION,
            "torch": torch.__version__, "device": dev, "params": {ms["name"]: M.n_params(m) for ms, m in zip(mspecs, models)},
            "resumes": resumes, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "data_base_index": base,
            "distinct_init": a.distinct_init}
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

    def save(j: int, fname: str, extra: dict | None = None):
        ms = mspecs[j]
        torch.save({"model": models[j].state_dict(), "opt": opts[j].state_dict(), "step": step, "best": best[ms["name"]],
                    "resumes": resumes, "config": cfg, "spec": ms, "commit": commit, **(extra or {})},
                   ck_root / ms["name"] / fname)

    stats_dir = str(exp_dir / "workers")
    Path(stats_dir).mkdir(exist_ok=True)
    dl = DataLoader(Stream2(base, stats_dir), batch_size=cfg["batch"], num_workers=cfg["workers"], collate_fn=D.collate,
                    prefetch_factor=4, persistent_workers=True, multiprocessing_context="spawn")
    from training.cardedge import dataset2, realdev
    store = dataset2.load(cfg["val_set"])
    real = None if a.no_real else realdev.load()
    val_every = max(1, cfg["val_every_strips"] // cfg["batch"])
    u_t = torch.from_numpy((np.arange(140) * 8 + 4.0).astype(np.float32)).to(dev)
    chans = [torch.tensor(ms["channels"], device=dev) for ms in mspecs]
    say(f"start {a.name} step {step}/{cfg['steps']} models {[ms['name'] + ':' + ms['repr'] + ':' + ms['arch'] for ms in mspecs]} "
        f"params {meta['params']} workers {cfg['workers']} batch {cfg['batch']} base {base} commit {commit[:8]}{' dirty' if dirty else ''}")
    for m in models:
        m.train()
    it = iter(dl)
    t_win, n_win, wait_win = time.time(), 0, 0.0
    agg = [dict() for _ in models]
    while step < cfg["steps"]:
        if stop["flag"] or (exp_dir / "STOP").exists():
            for j in range(len(models)):
                save(j, "last.pt")
            say(f"stopped at step {step}: last.pt saved")
            break
        t0 = time.time()
        b = next(it)
        wait_win += time.time() - t0
        b = D.to_device(b, dev)
        b["u"] = u_t
        lr = lr_at(step, cfg)
        ramp = min(1.0, step / max(1, cfg["ramp_frac"] * cfg["steps"]))
        for j, (m, o) in enumerate(zip(models, opts)):
            for g in o.param_groups:
                g["lr"] = lr
            loss, parts = M.losses(m(b["x"].index_select(1, chans[j])), b, ramp)
            if not torch.isfinite(loss):
                say(f"non-finite loss for {mspecs[j]['name']} at step {step}: skipped")
                continue
            o.zero_grad(set_to_none=True)
            loss.backward()
            gn = torch.nn.utils.clip_grad_norm_(m.parameters(), 10.0)
            o.step()
            for k, v in parts.items():
                agg[j][k] = agg[j].get(k, 0.0) + float(v)
            agg[j]["loss"] = agg[j].get("loss", 0.0) + float(loss.detach())
            agg[j]["gn"] = agg[j].get("gn", 0.0) + float(gn)
        step += 1
        n_win += 1
        if step % 100 == 0 or step == cfg["steps"]:
            dt = time.time() - t_win
            common = {"step": step, "strips": step * cfg["batch"], "lr": lr, "ramp": ramp, "strips_per_s": n_win * cfg["batch"] / dt,
                      "data_wait_frac": wait_win / dt, "mem_free_pct": mem_free_pct(), "t": time.time(),
                      "mps_driver_gb": torch.mps.driver_allocated_memory() / 1e9 if dev == "mps" else None,
                      "stream": D.geometry_abstained(stats_dir)}
            msg = []
            for j, ms in enumerate(mspecs):
                rec = {"type": "train", "model": ms["name"], **common, **{k: v / n_win for k, v in agg[j].items()}}
                hist.write(json.dumps(rec) + "\n")
                msg.append(f"{ms['name']} {rec.get('loss', float('nan')):.3f}")
            hist.flush()
            say(f"step {step} loss [{' '.join(msg)}] lr {lr:.2e} {common['strips_per_s']:.0f} strips/s wait {common['data_wait_frac']:.0%} "
                f"mem free {common['mem_free_pct']}% mps {common['mps_driver_gb'] or 0:.1f} GB")
            t_win, n_win, wait_win, agg = time.time(), 0, 0.0, [dict() for _ in models]
            while common["mem_free_pct"] < 20 and not stop["flag"]:
                say(f"memory pressure: {common['mem_free_pct']}% free, pausing 30 s")
                time.sleep(30)
                common["mem_free_pct"] = mem_free_pct()
        if step % cfg["ckpt_every"] == 0:
            for j in range(len(models)):
                save(j, "last.pt")
        if step % val_every == 0 or step == cfg["steps"]:
            for j, ms in enumerate(mspecs):
                tv = time.time()
                v = validate(models[j], ms, store, real, dev, cfg["val_sides"])
                v.update(step=step, strips=step * cfg["batch"], seconds=time.time() - tv, thermal=thermal(), model=ms["name"])
                hist.write(json.dumps({"type": "val", **v}, default=float) + "\n")
                hist.flush()
                rr = v.get("real") or {}
                say(f"VAL {ms['name']} step {step}: loss {v['loss']:.4f} cov {v['coverage']:.1%} MAE {v['error'].get('mae', float('nan')):.3f} "
                    f"p95 {v['error'].get('p95', float('nan')):.3f} cw {v['confidently_wrong']} fm {v['false_measurements']} "
                    f"T {v['temperature_fit']:.3f} | REAL {rr.get('axes_per_set')} groups {rr.get('groups')} "
                    f"rep {rr.get('repeat_within_unc')}/{rr.get('repeat_pairs')} v2<=1 {rr.get('v2_within_1pt')}/{rr.get('both_with_v2')} "
                    f">2 {rr.get('v2_over_2pt')} only {rr.get('only_cardedge')} ({v['seconds']:.0f} s)")
                save(j, f"step_{step:06d}.pt", {"val": {k: v[k] for k in ("loss", "coverage", "temperature_fit")}})
                if v["loss"] < best[ms["name"]]:
                    best[ms["name"]] = v["loss"]
                    save(j, "best.pt", {"val": v})
    else:
        for j in range(len(models)):
            save(j, "final.pt")
            save(j, "last.pt")
        say(f"finished {step} steps: final.pt saved for every model")
    log.close()
    hist.close()
    import multiprocessing as mp
    for ch in mp.active_children():
        ch.terminate()
    for ch in mp.active_children():
        ch.join(timeout=10)
    os._exit(0)


if __name__ == "__main__":
    main()
