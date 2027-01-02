"""
Synthetic example figures for the Experiment 2 report (procedural images only, so safe to share):
representative successes and failures of a model, and an energy-banner comparison between models.
Each example is one edge strip (0.08 mm per pixel, 10 mm deep) with the truth in green and each
model's inner and outer lines.

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.figures2 --eval DIR --models M0,F4 --best F4 --out DIR
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from training.cardedge import analysis2 as AN

COLS = [(255, 255, 0), (0, 0, 255), (255, 0, 255), (0, 165, 255)]
EDGES = ("left", "right", "top", "bottom")


def side_strips(set_name: str, i: int):
    from training.cardedge import dataset as DS, dataset2, sample, sample2
    from app.services.cardedge import strips as S
    if set_name in dataset2.SETS2:
        split, idx, stress = dataset2.entry(set_name, i)
        r = sample2.build(split, idx, stress=stress)
        return r, (r["x"] if "x" in r else None)
    split, idx, fam, force = DS.entry_args(set_name, i)
    r = sample.build(split, idx, fam, **force)
    if "x" not in r:
        return r, None
    bgr, valid = S.extract_bgr(r["page"], r["frames"])
    return r, S.represent(bgr, valid)


def draw_example(r, rep, models: list[dict], edge_k: int, label: str) -> np.ndarray:
    from app.services.cardedge import lines as LN, strips as S
    from training.cardedge.evaluate2 import run_model
    x = rep[edge_k, :3]
    lab = np.stack([x[0] * 30 + 50, x[1] * 30, x[2] * 30], -1).astype(np.float32)
    img = (np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), 0, 1) * 255).astype(np.uint8)
    img = cv2.resize(img, None, fx=1, fy=2, interpolation=cv2.INTER_NEAREST)
    u = np.arange(S.ALONG)
    for part in (0, 1):
        a, b = r["lines"][edge_k, part]
        if not np.isnan(a):
            v = (a + b * u) * 2
            for k in range(0, S.ALONG, 6):
                cv2.circle(img, (int(u[k]), int(v[k])), 1, (0, 220, 0), -1)
    for j, m in enumerate(models):
        el = LN.edge_lines(run_model(m, rep), r["frames"])[EDGES[edge_k]]
        for part in ("outer", "inner"):
            f = el.get(part)
            if f is None:
                continue
            v = LN.at(f, u) * 2
            cv2.polylines(img, [np.stack([u, v], 1).astype(np.int32)], False, COLS[j % len(COLS)], 1, cv2.LINE_AA)
    img = img[:, 80:1040]
    pad = np.full((18, img.shape[1], 3), 255, np.uint8)
    cv2.putText(pad, label, (3, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1, cv2.LINE_AA)
    return np.vstack([pad, img])


def legend(models, width):
    pad = np.full((22, width, 3), 255, np.uint8)
    txt = "green dots: truth | " + " | ".join(f"{m['name']}: {'cyan red magenta orange'.split()[j % 4]}" for j, m in enumerate(models))
    cv2.putText(pad, txt, (4, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    return pad


def worst_edge(row, method) -> int:
    best, k = -1, 0
    for l in row["lines"]:
        if l["method"] == method and l["part"] == "inner":
            e = abs(l["err10"]) + abs(l["err90"])
            if e > best:
                best, k = e, EDGES.index(l["edge"])
    return k


def examples(eval_dir: Path, set_name: str, models: list[dict], best: str, kind: str, n: int) -> list[np.ndarray]:
    rows = AN.load_rows(eval_dir / f"{set_name}.jsonl")
    scored = []
    for r in rows:
        for ax, a in r["axes"].items():
            p = a["methods"].get(best, {})
            if p.get("status") == "measured" and p.get("err") is not None and np.isfinite(p["err"]):
                scored.append((abs(p["err"]), r, ax))
    scored.sort(key=lambda t: -t[0] if kind == "failures" else t[0])
    seen, tiles = set(), []
    rng = np.random.default_rng(0)
    pool = scored[:n * 3] if kind == "failures" else [scored[i] for i in rng.choice(len(scored) // 2, min(n * 3, len(scored) // 2), replace=False)]
    for err, r, ax in pool:
        if r["i"] in seen:
            continue
        seen.add(r["i"])
        rr, rep = side_strips(set_name, r["i"])
        if rep is None:
            continue
        k = worst_edge(r, best)
        if ax == "top_bottom" and k < 2:
            k = 2
        if ax == "left_right" and k > 1:
            k = 0
        tiles.append(draw_example(rr, rep, models, k, f"{set_name} #{r['i']} {r.get('border_kind') or r.get('family')} "
                                                     f"{r.get('border_mat') or ''} {ax}: {best} error {err:.2f} pts"))
        if len(tiles) >= n:
            break
    return tiles


def energy(eval_dir: Path, models: list[dict], n: int = 6) -> list[np.ndarray]:
    tiles = []
    for set_name in ("stress_energy", "stress2_energy"):
        p = eval_dir / f"{set_name}.jsonl"
        if not p.exists():
            continue
        rows = AN.load_rows(p)
        # sides where M0 measured the top/bottom axis badly (the banner), plus ordinary ones
        bad = [r for r in rows if (r["axes"]["top_bottom"]["methods"].get("M0", {}).get("err") or 0) and
               abs(r["axes"]["top_bottom"]["methods"]["M0"]["err"]) > 1.0][:n // 2]
        ok = [r for r in rows if r not in bad][: n - len(bad)]
        for r in bad + ok:
            rr, rep = side_strips(set_name, r["i"])
            if rep is None:
                continue
            e = {m["name"]: r["axes"]["top_bottom"]["methods"].get(m["name"], {}) for m in models}
            lab = ", ".join(f"{k} {v['err']:+.1f}" if v.get("status") == "measured" and v.get("err") is not None else f"{k} abst."
                            for k, v in e.items())
            tiles.append(draw_example(rr, rep, models, 2, f"{set_name} #{r['i']} top edge: errors {lab}"))
    return tiles


def save(tiles, models, path: Path):
    if not tiles:
        return None
    w = max(t.shape[1] for t in tiles)
    tiles = [np.pad(t, ((0, 4), (0, w - t.shape[1]), (0, 0)), constant_values=255) for t in tiles]
    cv2.imwrite(str(path), np.vstack([legend(models, w)] + tiles), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return path.name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval", required=True)
    ap.add_argument("--models", required=True)
    ap.add_argument("--best", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    reg = json.loads((Path("~/pcs-private/cardedge/exp2/models.json").expanduser()).read_text())
    models = [{"name": n, **reg[n]} for n in a.models.split(",")]
    ev, out = Path(a.eval).expanduser(), Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    test = "test2" if (ev / "test2.jsonl").exists() else "sel2"
    print(save(examples(ev, test, models, a.best, "failures", 8), models, out / "fig_synthetic_failures.jpg"))
    print(save(examples(ev, test, models, a.best, "successes", 6), models, out / "fig_synthetic_successes.jpg"))
    print(save(energy(ev, models), models, out / "fig_energy.jpg"))


if __name__ == "__main__":
    main()
