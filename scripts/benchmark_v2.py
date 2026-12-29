#!/usr/bin/env python3
"""
Milestone 3 benchmark runner over data/benchmark2/dataset.json.

  python scripts/benchmark_v2.py run --configs r-ocr,r-vis,r-vis-llm --split dev --variant sim [--limit N]
  python scripts/benchmark_v2.py calibrate --run data/benchmark2/results/<calib run>.json
  python scripts/benchmark_v2.py report data/benchmark2/results/*.json

Outcomes: correct (auto-matched exact product), false_positive (auto-matched
wrong product), review. Reported with Wilson 95% intervals.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import resource
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
B = ROOT / "data" / "benchmark2"
# Collection profile for the run: EXCLUDE_WORLD_CHAMPIONSHIP=0|1 (recorded in provenance).
# Runs before 2026-12-28 M4 used BENCH_STANDARD_BACK=1 instead (same World Championship
# exclusion, justified by a back-design assumption that has since been removed).


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - r) / d), min(1.0, (c + r) / d))


def make(config: str, cat, thresholds=None):
    from app.services import ocr
    from app.services.identify_pipeline import IdentifyPipeline
    from app.services.local_vision import OllamaVisionIdentifier
    from app.services.recognizer import Config, Recognizer, Thresholds
    from app.services.visual_match import VisualMatcher
    d = B / "deriv" / config
    llm = OllamaVisionIdentifier() if "llm" in config else None
    if config == "v1-ocr":
        return IdentifyPipeline(cat, ocr=ocr.read_lines, derivatives_dir=d, high_value_usd=1e9)
    if config == "v1-ocr-llm":
        return IdentifyPipeline(cat, ocr=ocr.read_lines, llm=llm, derivatives_dir=d, high_value_usd=1e9)
    cfg = Config(region_ocr=True, visual="vis" in config, llm_select="llm" in config,
                 always_llm="calib" in config, thresholds=thresholds or Thresholds())
    vis = VisualMatcher(engines=("featureprint", "sift")) if "vis" in config else None
    esc = OllamaVisionIdentifier(model=os.getenv("ESCALATE_MODEL", "qwen3-vl:32b"), timeout=600) if "esc" in config else None
    return Recognizer(cat, ocr=ocr.read_lines, visual=vis, llm=llm, derivatives_dir=d, config=cfg, escalate=esc)


def run(configs, split, variant, limit, thresholds_file=None):
    from app.services import ocr
    from app.services.catalog_index import CatalogIndex
    from app.services.recognizer import Thresholds
    data = json.loads((B / (f"dataset_{split}.json" if split.startswith("test") and split != "test" else "dataset.json")).read_text())
    items = [d for d in data if split == "all" or d["split"] == split][: limit or None]
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    th = Thresholds(**json.loads(Path(thresholds_file).read_text())) if thresholds_file else None
    ocr.read_lines(B / items[0][variant])   # warm-up
    (B / "results").mkdir(parents=True, exist_ok=True)
    for config in configs:
        pipe = make(config, cat, th)
        refs_before = len(list((ROOT / "data" / "catalog_images").glob("*.jpg")))
        cpu0 = time.process_time()
        rows = []
        for it in items:
            r = pipe.identify(B / it[variant], key=f"{variant}-{it['id']}")
            truth = it["product_id"]
            got = r.product.product_id if r.product else None
            options = {o["product_id"] for o in (r.signals or {}).get("printing_options", [])}
            ok = got == truth or ("printing" in r.needs and truth in options)
            outcome = "review" if r.status != "matched" else ("correct" if ok else "false_positive")
            cand_ids = [c.product.product_id for c in r.candidates]
            prod = cat.get(truth)
            rows.append({
                "id": it["id"], "product_id": truth, "name": it["name"], "set": it["set"], "series": it["series"],
                "language": it["language"], "independent": it["independent"], "split": it["split"],
                "outcome": outcome, "got": got, "got_set": r.product.set_name if r.product else None,
                "needs": r.needs, "bulk_review": r.bulk_review, "base_identity": r.base_identity,
                "base_ok": bool(r.base_identity and prod and r.base_identity["number"] == prod.number),
                "top1": cand_ids[:1] == [truth], "top3": truth in cand_ids[:3], "in_candidates": truth in cand_ids,
                "printing_known": bool(r.printing), "single_printing": prod is not None and len(prod.printings) == 1,
                "readers": r.readers, "seconds": r.seconds, "evidence": r.evidence[-3:],
                "signals": {k: (v if k != "scores" else {str(a): b for a, b in v.items()}) for k, v in (r.signals or {}).items()},
            })
        cpu = time.process_time() - cpu0
        refs_after = len(list((ROOT / "data" / "catalog_images").glob("*.jpg")))
        summary = summarise(rows)
        summary.update({"config": config, "split": split, "variant": variant, "cpu_seconds": round(cpu, 1),
                        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1),
                        "references_downloaded": refs_after - refs_before,
                        "pipeline_stats": getattr(pipe, "stats", {})})
        import hashlib, subprocess
        ds_file = B / (f"dataset_{split}.json" if split.startswith("test") and split != "test" else "dataset.json")
        summary["provenance"] = {
            "git_commit": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                                         capture_output=True, text=True).stdout.strip(),
            "dataset_file": ds_file.name, "dataset_sha256": hashlib.sha256(ds_file.read_bytes()).hexdigest()[:16],
            "thresholds": getattr(getattr(pipe, "cfg", None), "thresholds", None).__dict__ if hasattr(pipe, "cfg") else None,
            "escalate_model": getattr(getattr(pipe, "escalate", None), "model", None),
            "collection_profile": pipe.profile.to_dict() if hasattr(pipe, "profile") else None,
            "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
        name = f"{config}_{split}_{variant}_{len(rows)}"
        dest = B / "results" / f"{name}.json"
        if dest.exists():   # never overwrite an earlier result
            dest = B / "results" / f"{name}_{time.strftime('%Y%m%d-%H%M%S')}.json"
        dest.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
        print(line(summary), flush=True)


def summarise(rows):
    n = len(rows)
    c = Counter(r["outcome"] for r in rows)
    k, fp = c["correct"], c["false_positive"]
    secs = sorted(r["seconds"] for r in rows)
    return {
        "n": n, "correct": k, "false_positive": fp, "review": c["review"],
        "auto_rate": round((k + fp) / n, 4) if n else 0,
        "correct_rate": round(k / n, 4) if n else 0, "correct_ci": [round(x, 4) for x in wilson(k, n)],
        "precision": round(k / (k + fp), 4) if k + fp else None,
        "precision_ci": [round(x, 4) for x in wilson(k, k + fp)] if k + fp else None,
        "fp_rate": round(fp / n, 4) if n else 0, "fp_rate_ci": [round(x, 4) for x in wilson(fp, n)],
        "review_rate": round(c["review"] / n, 4) if n else 0,
        "needs_finish": sum("finish" in r["needs"] for r in rows),
        "bulk_review": sum(r["bulk_review"] for r in rows),
        "base_identity_correct": sum(r["base_ok"] for r in rows),
        "top3_recall": round(sum(r["top3"] for r in rows) / n, 4) if n else 0,
        "candidate_recall": round(sum(r["in_candidates"] for r in rows) / n, 4) if n else 0,
        "exact_printing_known": sum(r["outcome"] == "correct" and r["printing_known"] for r in rows),
        "mean_s": round(statistics.mean(secs), 3) if secs else 0,
        "median_s": round(statistics.median(secs), 3) if secs else 0,
        "p95_s": round(secs[int(0.95 * (len(secs) - 1))], 3) if secs else 0,
        "visual_share": round(sum("visual" in r["readers"] for r in rows) / n, 3) if n else 0,
        "by_series": {s: dict(Counter(r["outcome"] for r in rows if r["series"] == s)) for s in sorted({r["series"] for r in rows})},
    }


def line(s):
    p = f"{s['precision']:.4f}" if s["precision"] is not None else "-"
    return (f"{s['config']:12s} {s['split']:5s} {s['variant']:5s} n={s['n']:4d} correct {s['correct']:4d} "
            f"({100*s['correct_rate']:.1f}%) FP {s['false_positive']:2d} review {s['review']:4d} "
            f"({100*s['review_rate']:.1f}%) prec {p} top3 {100*s['top3_recall']:.1f}% "
            f"mean {s['mean_s']}s p95 {s['p95_s']}s")


def calibrate(run_file: str, target_precision: float = 0.995):
    """Replay the pure gate over recorded signals for a grid of thresholds."""
    from app.services.recognizer import Recognizer, Thresholds
    rows = json.loads(Path(run_file).read_text())["rows"]
    best = None
    grid = [(fm, fg, sm, sr, sg, ss, fc) for fm in (0.55, 0.65, 0.75, 0.85, 0.95) for fg in (0.03, 0.05, 0.08, 0.12, 0.18)
            for sm in (15, 25, 40, 60) for sr in (1.2, 1.5, 2.0, 3.0)
            for sg, ss in ((0, 0), (0.2, 3.0), (0.3, 5.0)) for fc in (0.8, 0.9, 1.05)]
    from app.services.catalog_index import CatalogIndex
    from app.services.recognizer import STAMPED
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    name_of = {}
    for r in rows:   # stamped ids for runs recorded before "stamped" was stored
        sig = r["signals"] or {}
        if sig and "stamped" not in sig:
            ids = set(sig.get("numbered", []) + sig.get("corrected", []) + sig.get("named", []))
            sig["stamped"] = [i for i in ids if (p := cat.get(i)) and STAMPED.search(p.set_name + " " + p.name)]
    for fm, fg, sm, sr, sg, ss, fc in grid:
        t = Thresholds(fp_max=fm, fp_margin=fg, sift_min=sm, sift_ratio=sr, fp_contradict=fc,
                       strong_fp_margin=sg, strong_sift_ratio=ss)
        k = fp = 0
        for r in rows:
            sig = r["signals"]
            if not sig:
                continue
            sig = {**sig, "scores": {int(a): tuple(b) for a, b in sig.get("scores", {}).items()},
                   "families": {int(a): b for a, b in sig.get("families", {}).items()}}
            win, how = Recognizer.gate(sig, t)
            if win is not None:
                opts = {o["product_id"] for o in sig.get("printing_options", [])} if how.startswith("family:") else set()
                good = win == r["product_id"] or r["product_id"] in opts or (
                    how.startswith("family:") and sig.get("families", {}).get(r["product_id"]) == win)
                k += good
                fp += not good
        lo = wilson(k, k + fp)[0] if k + fp else 0
        prec = k / (k + fp) if k + fp else 0
        key = (fp == 0, k, -fp)
        if best is None or key > best[0]:
            best = (key, t, k, fp, prec, lo)
    _, t, k, fp, prec, lo = best
    out = {"fp_max": t.fp_max, "fp_margin": t.fp_margin, "sift_min": t.sift_min, "sift_ratio": t.sift_ratio,
           "fp_contradict": t.fp_contradict, "strong_fp_margin": t.strong_fp_margin, "strong_sift_ratio": t.strong_sift_ratio}
    dest = B / "results" / "thresholds.json"
    dest.write_text(json.dumps(out, indent=1))
    print(f"calibrated on {len(rows)}: correct {k}, FP {fp}, precision {prec:.4f} (Wilson low {lo:.4f}) -> {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--configs", default="r-ocr"); r.add_argument("--split", default="dev")
    r.add_argument("--variant", default="sim", choices=("clean", "sim")); r.add_argument("--limit", type=int)
    r.add_argument("--thresholds")
    c = sub.add_parser("calibrate"); c.add_argument("--run", required=True)
    rp = sub.add_parser("report"); rp.add_argument("files", nargs="+")
    a = ap.parse_args()
    if a.cmd == "run":
        run(a.configs.split(","), a.split, a.variant, a.limit, a.thresholds)
    elif a.cmd == "calibrate":
        calibrate(a.run)
    else:
        for f in a.files:
            print(line(json.loads(Path(f).read_text())["summary"]))
