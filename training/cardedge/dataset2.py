"""
Experiment 2 fixed benchmark sets (generator v2), defined before any candidate was trained
(CARDEDGE_EXPERIMENT_2.md section 4). Each item is regenerated deterministically from
(split, index, layout, stress); only the validation set is stored.

  val2        1,000 sides, validation asset pools: in-training validation, best checkpoint, temperature
  sel2        1,000 sides, validation asset pools, fresh seeds: synthetic part of candidate selection
  test2       2,000 sides, test asset pools: final synthetic test, not inspected before selection
  stress2_*   200 sides per condition (24 conditions), test asset pools
  ood2        500 sides: held-out materials and border hues, scanner parameters outside training

Seed ranges: generator v2 SPLIT_BASE (train 0, val 1e9, sel 2e9, test 3e9, stress 4e9, ood 5e9) plus
a per-set offset; generator v2 seeds also mix in the generator version hash, so no v2 item equals a
v1 item. Stress sets share the test asset pool (all are final evaluation sets).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset2 build --set val2 --out ~/pcs-private/cardedge/exp2/datasets/val2
  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset2 audit --out ~/pcs-private/cardedge/exp2/datasets/audit.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

STRESS2 = ("modern_silver", "modern_yellow", "vintage_yellow", "energy", "textured", "back", "white_border",
           "gold_metallic", "dark_border", "full_art", "thin", "thick", "tilt", "rotation", "print_texture", "blur",
           "sharpen", "low_contrast", "isoluminant", "unseen_colour", "multi_nuisance", "decoys", "negatives")
SETS2 = {"val2": ("val", 1000, None), "sel2": ("sel", 1000, None), "test2": ("test", 2000, None),
         "ood2": ("ood", 500, "ood")}
for k, name in enumerate(STRESS2):
    SETS2[f"stress2_{name}"] = ("stress", 200, name)
OFFSETS = {f"stress2_{name}": k * 1_000_000 for k, name in enumerate(STRESS2)}


def entry(name: str, i: int) -> tuple[str, int, str | None]:
    split, n, stress = SETS2[name]
    if not 0 <= i < n:
        raise IndexError(i)
    return split, OFFSETS.get(name, 0) + i, stress


def _build_one(args):
    import cv2
    cv2.setNumThreads(1)
    from training.cardedge import sample2
    name, i = args
    split, idx, stress = entry(name, i)
    r = sample2.build(split, idx, stress=stress)
    meta = {"spec": r["spec"], "geometry": r["geometry"], "geometry_stage": r["geometry_stage"],
            "measure": r["truth"]["measure"], "expected": r["truth"]["expected"],
            "image_sha": hashlib.sha256(r["page"].tobytes()).hexdigest()[:16] if "page" in r else None}
    if "x" not in r:
        return meta, None
    meta["frames"] = {s: dict(C=f.C, d=f.d, n=f.n, s=f.s, length_px=f.length_px) for s, f in r["frames"].items()}
    meta["ppm"] = r["g"]["ppm"]
    for k in ("t_out", "t_in", "m_out", "st_in", "vis", "valid", "span", "lines"):
        meta[k] = r[k]
    return meta, r["x"].astype(np.float16)


def build(name: str, out: str, workers: int = 30, n: int | None = None) -> dict:
    from app.services.cardedge import strips as S
    out_p = Path(out).expanduser()
    out_p.mkdir(parents=True, exist_ok=True)
    n = n or SETS2[name][1]
    x = np.lib.format.open_memmap(out_p / "x.npy", mode="w+", dtype=np.float16, shape=(n, 4, S.N_REPR, S.DEPTH, S.ALONG))
    metas = []
    t = time.time()
    with ProcessPoolExecutor(workers) as ex:
        for i, (meta, xs) in enumerate(ex.map(_build_one, [(name, i) for i in range(n)], chunksize=2)):
            if xs is not None:
                x[i] = xs
            metas.append(meta)
    x.flush()
    pickle.dump(metas, open(out_p / "meta.pkl", "wb"))
    info = {"set": name, "n": n, "seconds": round(time.time() - t, 1), "geometry_abstained": sum(m["geometry"] != "ok" for m in metas),
            "layouts": dict(Counter(m["spec"]["family"] for m in metas)), "materials": dict(Counter(m["spec"]["border_mat"] for m in metas)),
            "expected_abstain_axes": sum(v != "measure" for m in metas for v in m["expected"].values())}
    (out_p / "info.json").write_text(json.dumps(info, indent=1))
    return info


def load(path: str):
    p = Path(path).expanduser()
    return np.load(p / "x.npy", mmap_mode="r"), pickle.load(open(p / "meta.pkl", "rb"))


def audit(out: str, train_sample: int = 5000) -> dict:
    """Seed ranges disjoint between every pair of sets and from the training stream; asset pools
    disjoint; held-out hue and materials absent from training specs."""
    from training.cardedge import synth2
    seeds = {}
    for name, (split, n, _) in SETS2.items():
        base = synth2.SPLIT_BASE[split] + OFFSETS.get(name, 0)
        seeds[name] = (base, base + n)
    names = list(seeds)
    overlaps = [(a, b) for i, a in enumerate(names) for b in names[i + 1:] if seeds[a][0] < seeds[b][1] and seeds[b][0] < seeds[a][1]]
    train_range = (0, 10**9)
    train_overlap = [a for a in names if seeds[a][0] < train_range[1] and train_range[0] < seeds[a][1]]
    from training.cardedge import synth as S1
    pools = {p: (set(S1.asset_pool("v2", "font", S1.N_FONTS, p)), set(S1.asset_pool("v2", "word", S1.N_WORDS, p)))
             for p in ("train", "val", "test")}
    pool_overlap = [(a, b) for a in pools for b in pools if a < b and (pools[a][0] & pools[b][0] or pools[a][1] & pools[b][1])]
    held, oodmat = 0, 0
    for i in range(train_sample):
        s = synth2.spec("train", 800_000_000 + i)
        held += synth2.held_out(s["border_bgr"])
        oodmat += s["border_mat"] in synth2.OOD_MATERIALS or any(m in synth2.OOD_MATERIALS for m in s["art_mats"])
    res = {"set_seed_ranges": seeds, "set_overlaps": overlaps, "sets_overlapping_training": train_overlap,
           "asset_pool_overlaps": pool_overlap, "train_sample": train_sample, "train_held_out_hue_borders": held,
           "train_ood_materials": oodmat,
           "pass": not overlaps and not train_overlap and not pool_overlap and held == 0 and oodmat == 0}
    Path(out).expanduser().parent.mkdir(parents=True, exist_ok=True)
    Path(out).expanduser().write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "audit"])
    ap.add_argument("--set")
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=None)
    ap.add_argument("--workers", type=int, default=30)
    a = ap.parse_args()
    print(json.dumps(build(a.set, a.out, a.workers, a.n) if a.cmd == "build" else audit(a.out), indent=1)[:3000])
