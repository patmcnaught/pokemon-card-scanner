"""
Fixed CardEdge datasets, manifests and the isolation audit (M12 brief sections 8.2, 8.3).

  # pre-render fixed strip sets (validation for training, overfit set)
  python -m training.cardedge.dataset build --split val --n 2000 --out ~/pcs-private/cardedge/datasets/val
  python -m training.cardedge.dataset build --split overfit --n 64 --out ~/pcs-private/cardedge/datasets/overfit
  # manifests of every evaluation set, and the isolation audit
  python -m training.cardedge.dataset manifests --out ~/pcs-private/cardedge/manifests
  python -m training.cardedge.dataset audit --manifests ~/pcs-private/cardedge/manifests --out AUDIT.json

A stored set is x.npy (float16 memmap, sides x 4 x 3 x 128 x 1120) plus meta.pkl (per side: spec,
frames, column truth, truth measurement, geometry status). Images are never stored; they are
regenerated from (split, index, overrides), which the manifests record with an image hash.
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

# evaluation sets: name -> (split, count, family or None, overrides); stress and OOD use test assets
STRESS_FAMILIES = ("modern_silver", "modern_yellow", "vintage_yellow", "energy", "textured", "back",
                   "white_border", "gold_metallic", "full_art", "dark_border")
SETS = {"val": ("val", 2000, None, {}), "test": ("test", 2000, None, {})}
for k, fam in enumerate(STRESS_FAMILIES):
    SETS[f"stress_{fam}"] = ("stress", 500, fam, {"_offset": k * 1_000_000})
SETS["stress_tilt"] = ("stress", 500, None, {"_offset": 20_000_000, "_tilt": True})
SETS["stress_negatives"] = ("stress", 500, None, {"_offset": 21_000_000, "_negatives": True})
SETS["ood"] = ("ood", 1000, "ood_colour_halftone", {})


def entry_args(name: str, i: int) -> tuple[str, int, str | None, dict]:
    """(split, index, family, overrides) of item i of a named set."""
    split, n, fam, ov = SETS[name]
    off = ov.get("_offset", 0)
    force = {}
    if ov.get("_tilt"):
        r = np.random.default_rng([31, i])
        force["tilt_deg"] = float(r.choice([-1, 1]) * r.uniform(0.5, 1.0))
        force["negative"] = None
    if ov.get("_negatives"):
        kind = ["full_art", "miscut", "image_clip", "occluded"][i % 4]
        if kind == "full_art":
            fam = "full_art"
        elif kind == "occluded":
            force.update(negative=None, copyright=True, copyright_pos="full", text_scale=0.65)
        else:
            force["negative"] = kind
    return split, off + i, fam, force


def _build_one(args):
    import cv2
    cv2.setNumThreads(1)
    from training.cardedge import sample
    split, idx, fam, force = args
    r = sample.build(split, idx, fam, **force)
    img_sha = hashlib.sha256(r["page"].tobytes()).hexdigest()[:16] if "page" in r else None
    meta = {"spec": r["spec"], "geometry": r["geometry"], "geometry_stage": r["geometry_stage"], "image_sha": img_sha,
            "measure": r["truth"]["measure"], "expected": r["truth"]["expected"]}
    if "x" not in r:
        return meta, None
    meta["frames"] = {s: dict(C=f.C, d=f.d, n=f.n, s=f.s, length_px=f.length_px) for s, f in r["frames"].items()}
    meta["ppm"] = r["g"]["ppm"]
    for k in ("t_out", "t_in", "m_out", "st_in", "vis", "valid", "span", "lines"):
        meta[k] = r[k]
    return meta, r["x"].astype(np.float16)


def build(split: str, n: int, out: str, workers: int = 28, family=None, name: str | None = None) -> dict:
    out_p = Path(out).expanduser()
    out_p.mkdir(parents=True, exist_ok=True)
    x = np.lib.format.open_memmap(out_p / "x.npy", mode="w+", dtype=np.float16, shape=(n, 4, 3, 128, 1120))
    metas = []
    args = [entry_args(name, i) if name else (split, i, family, {}) for i in range(n)]
    t = time.time()
    with ProcessPoolExecutor(workers) as ex:
        for i, (meta, xs) in enumerate(ex.map(_build_one, args, chunksize=4)):
            if xs is not None:
                x[i] = xs
            metas.append(meta)
    x.flush()
    pickle.dump(metas, open(out_p / "meta.pkl", "wb"))
    info = {"split": split, "n": n, "seconds": round(time.time() - t, 1),
            "geometry_abstained": sum(m["geometry"] != "ok" for m in metas),
            "families": dict(Counter(m["spec"]["family"] for m in metas))}
    (out_p / "info.json").write_text(json.dumps(info, indent=1))
    return info


def load(path: str):
    p = Path(path).expanduser()
    return np.load(p / "x.npy", mmap_mode="r"), pickle.load(open(p / "meta.pkl", "rb"))


def frames_of(meta: dict):
    from app.services.cardedge import strips as S
    return {s: S.Frame(s, f["C"], f["d"], f["n"], f["s"], f["length_px"]) for s, f in meta["frames"].items()}


# ------------------------------------------------------------------ manifests and audit

def _manifest_one(args):
    from training.cardedge import synth
    name, i = args
    split, idx, fam, force = entry_args(name, i)
    s = synth.resolve(synth.spec(split, idx, fam, **force))
    return {"i": i, "split": split, "index": idx, "family": s["family"], "force": force, "negative": s["negative"],
            "palette": s["palette"], "font": s["font"], "tex_seed": s["tex_seed"], "words": s["words"],
            "edge_states": s["edge_states"], "rejected": s["rejected"], "expected": synth.expected(s),
            "seed": synth.SPLIT_BASE[split] + idx}


def manifests(out: str, workers: int = 28) -> dict:
    from training.cardedge import synth
    out_p = Path(out).expanduser()
    out_p.mkdir(parents=True, exist_ok=True)
    summary = {}
    with ProcessPoolExecutor(workers) as ex:
        for name, (split, n, fam, ov) in SETS.items():
            rows = list(ex.map(_manifest_one, [(name, i) for i in range(n)], chunksize=32))
            doc = {"name": name, "generator": synth.GEN_VERSION, "split": split, "asset_pool": synth.ASSET_POOL[split],
                   "n": n, "items": rows}
            (out_p / f"{name}.json").write_text(json.dumps(doc))
            rej = Counter()
            for r in rows:
                rej.update(r["rejected"])
            summary[name] = {"n": n, "families": dict(Counter(r["family"] for r in rows)),
                             "negatives": dict(Counter(str(r["negative"]) for r in rows)),
                             "expected_abstain_axes": sum(v != "measure" for r in rows for v in r["expected"].values()),
                             "rejected_geometry_draws": dict(rej)}
    (out_p / "summary.json").write_text(json.dumps(summary, indent=1))
    return summary


def audit(mdir: str, train_sample: int = 20000) -> dict:
    """Leakage checks between the training stream and every fixed set: seed ranges, asset pools
    per family (palettes, fonts, texture seeds, word lists), and exact duplicate specs."""
    from training.cardedge import synth
    mp = Path(mdir).expanduser()
    sets = {p.stem: json.loads(p.read_text()) for p in mp.glob("*.json") if p.stem != "summary"}
    res = {"seed_ranges": {}, "asset_overlap": {}, "duplicate_keys": {}}
    # training stream: a sample of specs
    tr = [synth.spec("train", i) for i in range(train_sample)]
    tr_keys = {(s["family"], s["palette"], s["font"], s["tex_seed"], tuple(s["words"])) for s in tr}
    pools = {}
    for fam in list(synth.FAMILIES) + list(synth.OOD_FAMILIES):
        pools[fam] = {kind: {p: set(synth.asset_pool(fam, kind, n, p)) for p in ("train", "val", "test")}
                      for kind, n in (("palette", synth.N_PALETTES), ("font", synth.N_FONTS),
                                      ("texture", synth.N_TEXTURE_SEEDS), ("word", synth.N_WORDS))}
    for fam, kinds in pools.items():
        for kind, p in kinds.items():
            res["asset_overlap"][f"{fam}/{kind}"] = {"train&val": len(p["train"] & p["val"]), "train&test": len(p["train"] & p["test"]),
                                                     "val&test": len(p["val"] & p["test"]),
                                                     "sizes": [len(p["train"]), len(p["val"]), len(p["test"])]}
    seeds = {}
    for name, d in sets.items():
        ss = [r["seed"] for r in d["items"]]
        seeds[name] = set(ss)
        res["seed_ranges"][name] = [min(ss), max(ss)]
        keys = {(r["family"], r["palette"], r["font"], r["tex_seed"], tuple(r["words"])) for r in d["items"]}
        res["duplicate_keys"][name] = {"with_train_sample": len(keys & tr_keys)}
        # every item's assets are in its pool
        bad = 0
        for r in d["items"]:
            pool = d["asset_pool"]
            P = pools[r["family"]]
            bad += (r["palette"] not in P["palette"][pool]) + (r["font"] not in P["font"][pool]) + \
                (r["tex_seed"] not in P["texture"][pool]) + any(w not in P["word"][pool] for w in r["words"])
        res["duplicate_keys"][name]["assets_outside_pool"] = bad
    names = sorted(seeds)
    res["seed_overlap_between_sets"] = {f"{a}&{b}": len(seeds[a] & seeds[b]) for i, a in enumerate(names)
                                        for b in names[i + 1:] if seeds[a] & seeds[b]}
    res["train_seed_range"] = [0, synth.SPLIT_BASE["val"] - 1]
    res["ok"] = (all(v["train&val"] == 0 and v["train&test"] == 0 and v["val&test"] == 0
                     for v in res["asset_overlap"].values())
                 and not res["seed_overlap_between_sets"]
                 and all(v["assets_outside_pool"] == 0 for v in res["duplicate_keys"].values())
                 and all(v["with_train_sample"] == 0 for k, v in res["duplicate_keys"].items() if k != "overfit"))
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--split"); b.add_argument("--set", default=None); b.add_argument("--n", type=int)
    b.add_argument("--out", required=True); b.add_argument("--workers", type=int, default=28)
    m = sub.add_parser("manifests"); m.add_argument("--out", required=True)
    au = sub.add_parser("audit"); au.add_argument("--manifests", required=True); au.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "build":
        split, n = (SETS[a.set][0], a.n or SETS[a.set][1]) if a.set else (a.split, a.n)
        print(json.dumps(build(split, n, a.out, a.workers, name=a.set), indent=1))
    elif a.cmd == "manifests":
        print(json.dumps(manifests(a.out), indent=1))
    else:
        r = audit(a.manifests)
        Path(a.out).expanduser().write_text(json.dumps(r, indent=1))
        print("ok:", r["ok"], "| seed overlaps:", r["seed_overlap_between_sets"],
              "| dup with train:", {k: v["with_train_sample"] for k, v in r["duplicate_keys"].items()})


if __name__ == "__main__":
    main()
