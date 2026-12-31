#!/usr/bin/env python3
"""
Centering benchmark on real scans. Scans are only read; nothing is written to any scanner
database. Card lists ("sets") and results stay outside the Git checkout (private).

  # a set from a scanner database (opened read-only) or from a physical truth file
  python scripts/centering_bench.py make-set --db SRC/scanner.db --name dev-141349 --split development --out SETS/
  python scripts/centering_bench.py make-set --truth physical/truth.json --batch B --name val-113415 --split validation --out SETS/

  # measure every card of a set with the current code (parallel, timing and memory per card)
  python scripts/centering_bench.py run --set SETS/dev-141349.json --out RUNS/v2-dev-141349

  # coverage table, before/after, cross-scan agreement, error against reference measurements
  python scripts/centering_bench.py report RUNS/v2-dev-141349 [--before RUNS/v1-dev-141349]
        [--rescan RUNS/v2-dev-165012] [--refs calibration-export.json] [--md OUT.md]

A set's split ("development" or "validation") is recorded in every run and report: tune only on
development sets. Reference measurements come from the calibration workspace export (human
verified guides); they are matched to cards by the SHA-256 of the original scan.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
AXES = ("left_right", "top_bottom")
SIDES = ("front", "back")


def _private(p: Path) -> Path:
    p = Path(p).expanduser().resolve()
    if ROOT in p.parents or p == ROOT:
        raise SystemExit(f"{p} is inside the Git checkout: benchmark files are private")
    return p


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_set(a):
    out = _private(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cards = []
    if a.db:
        db = sqlite3.connect(f"file:{Path(a.db).expanduser()}?mode=ro", uri=True)
        q = ("select id, path, back_path, identification, catalog_entry from cards where path is not null "
             "order by batch_id, scan_seq")
        dirs = [Path(a.db).expanduser().parent / "data" / "catalog_images", ROOT / "data" / "catalog_images"]
        for cid, p, bp, ident, ce in db.execute(q):
            ident = json.loads(ident or "{}") or {}
            pid = (json.loads(ce or "{}") or {}).get("product_id")
            ref = next((str(d / f"{pid}_400w.jpg") for d in dirs if pid and (d / f"{pid}_400w.jpg").exists()), None)
            cards.append({"id": cid, "front": p, "back": bp, "name": ident.get("name"), "number": ident.get("number"),
                          "set": ident.get("set_name"), "layout": "standard", "product_id": pid, "catalog_image": ref})
    else:
        truth = json.loads(Path(a.truth).expanduser().read_text())
        b = truth["batches"][a.batch]
        folder = Path(a.truth).expanduser().parent / a.batch
        sheets = {}
        for page, info in b["pages"].items():
            sheets.setdefault(info.get("sheet"), {})[info["role"]] = (page, info)
        for sheet in sorted(sheets):
            f, bk = sheets[sheet].get("front"), sheets[sheet].get("back")
            if not f:
                continue
            pid = f[1].get("product_id")
            dirs = ([Path(a.catalog_dir).expanduser()] if a.catalog_dir else []) + [ROOT / "data" / "catalog_images"]
            ref = next((str(d / f"{pid}_400w.jpg") for d in dirs if pid and (d / f"{pid}_400w.jpg").exists()), None)
            cards.append({"id": f"{a.batch}-{sheet:02d}", "front": str(folder / f[0]), "back": str(folder / bk[0]) if bk else None,
                          "name": f[1].get("name"), "number": f[1].get("printed_code"), "set": None, "layout": "standard",
                          "product_id": pid, "catalog_image": ref})
    for i, c in enumerate(cards, 1):
        c["position"] = i
        c["front_sha"] = sha256(c["front"]) if c["front"] else None
        c["back_sha"] = sha256(c["back"]) if c.get("back") else None
    res = {"name": a.name, "split": a.split, "source": str(a.db or f"{a.truth}#{a.batch}"), "dpi": a.dpi, "cards": cards}
    (out / f"{a.name}.json").write_text(json.dumps(res, indent=1))
    print(f"{a.name}: {len(cards)} cards ({a.split})")


def _measure_one(args):
    card, dpi = args
    import cv2
    from app.services import centering
    rec = {"id": card["id"], "position": card["position"], "name": card.get("name")}
    try:
        from app.services import print_layout
        pl = print_layout.classify_image(card.get("catalog_image")) if card.get("catalog_image") else None
    except ImportError:         # an older checkout without print_layout
        pl = None
    rec["print_layout"] = (pl or {}).get("layout", "unknown")
    for side in SIDES:
        p = card.get(side)
        if not p:
            rec[side] = {"status": "abstained", "why": "no image"}
            continue
        t = time.perf_counter()
        img = cv2.imread(p)
        t_read = time.perf_counter() - t
        try:
            m = centering.measure(img, dpi, side, card.get("layout") or "standard", pl)
        except TypeError:           # an older algorithm (git worktree) without the catalog layout
            m = centering.measure(img, dpi, side, card.get("layout") or "standard")
        rec[side] = m
        rec[f"{side}_seconds"] = round(time.perf_counter() - t, 3)
        rec[f"{side}_read_seconds"] = round(t_read, 3)
    rec["maxrss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 << 20 if sys.platform == "darwin" else 1 << 10), 1)
    return rec


def _commit() -> str:
    try:
        c = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "app/"], capture_output=True, text=True).stdout.strip()
        return c + ("-dirty" if dirty else "")
    except Exception:
        return "unknown"


def run(a):
    from app.services import centering
    s = json.loads(Path(a.set).expanduser().read_text())
    out = _private(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    jobs = [(c, s.get("dpi") or 600) for c in s["cards"]]
    if a.workers <= 1:
        rows = [_measure_one(j) for j in jobs]
    else:
        with ProcessPoolExecutor(a.workers) as ex:
            rows = list(ex.map(_measure_one, jobs))
    wall = time.perf_counter() - t0
    res = {"set": s["name"], "split": s["split"], "version": centering.VERSION, "commit": _commit(),
           "workers": a.workers, "wall_seconds": round(wall, 2), "cards": rows,
           "shas": {c["id"]: {"front": c.get("front_sha"), "back": c.get("back_sha")} for c in s["cards"]}}
    (out / "results.json").write_text(json.dumps(res, indent=1, default=float))
    print(coverage_text(res))


def coverage(res) -> dict:
    cov = {}
    for side in SIDES:
        for k in AXES:
            vals = [((r.get(side) or {}).get("axes") or {}).get(k) or {} for r in res["cards"]]
            cov[f"{side} {k}"] = (sum(1 for v in vals if v.get("status") == "measured"), len(vals))
    m = sum(v[0] for v in cov.values())
    n = sum(v[1] for v in cov.values())
    cov["all"] = (m, n)
    return cov


def _times(res):
    t = [r.get(f"{s}_seconds") for r in res["cards"] for s in SIDES if r.get(f"{s}_seconds") is not None]
    t.sort()
    rss = max((r.get("maxrss_mb") or 0) for r in res["cards"]) if res["cards"] else 0
    return t, rss


def coverage_text(res) -> str:
    cov = coverage(res)
    t, rss = _times(res)
    lines = [f"{res['set']} ({res['split']}) {res['version']} at {res.get('commit')}"]
    lines += [f"  {k}: {m}/{n}" for k, (m, n) in cov.items()]
    if t:
        lines.append(f"  seconds per side: median {t[len(t) // 2]:.2f}, p95 {t[int(0.95 * (len(t) - 1))]:.2f}, max {t[-1]:.2f}; "
                     f"peak worker memory {rss:.0f} MB; wall {res.get('wall_seconds')} s with {res.get('workers')} workers")
    return "\n".join(lines)


def _axis(r, side, k):
    return (((r.get(side) or {}).get("axes") or {}).get(k)) or {}


def report(a):
    res = json.loads((Path(a.run).expanduser() / "results.json").read_text())
    md = [f"## {res['set']} ({res['split']})", "", f"Algorithm {res['version']} at {res.get('commit')}.", ""]
    before = json.loads((Path(a.before).expanduser() / "results.json").read_text()) if a.before else None
    cov, cb = coverage(res), coverage(before) if before else None
    md += ["| Axis | " + ("Before | " if before else "") + "After |", "|---|" + ("---|" if before else "") + "---|"]
    for k, (m, n) in cov.items():
        md.append(f"| {k} | " + (f"{cb[k][0]}/{cb[k][1]} | " if cb else "") + f"{m}/{n} |")
    t, rss = _times(res)
    if t:
        md += ["", f"Seconds per side (one process): median {t[len(t) // 2]:.2f}, p95 {t[int(0.95 * (len(t) - 1))]:.2f}, "
                   f"max {t[-1]:.2f}. Peak worker memory {rss:.0f} MB."]
    if before:
        # measurements present in both runs that moved, and measurements that disappeared
        changed, lost = [], []
        for ra, rb in zip(before["cards"], res["cards"]):
            for side in SIDES:
                for k in AXES:
                    x, y = _axis(ra, side, k), _axis(rb, side, k)
                    if x.get("status") == "measured" and y.get("status") == "measured":
                        d = abs(x["first_pct"] - y["first_pct"])
                        if d > 0.5:
                            changed.append(f"| {ra['position']} | {ra.get('name')} | {side} | {k} | {x['ratio']} | {y['ratio']} | {d:.2f} |")
                    elif x.get("status") == "measured":
                        lost.append(f"| {ra['position']} | {ra.get('name')} | {side} | {k} | {x['ratio']} | {y.get('why', '')[:90]} |")
        md += ["", f"Measured before and after but moved more than 0.5 points: {len(changed)}."]
        if changed:
            md += ["", "| Pos | Card | Side | Axis | Before | After | Diff |", "|---|---|---|---|---|---|---|", *changed]
        md += ["", f"Measured before, abstained after: {len(lost)}."]
        if lost:
            md += ["", "| Pos | Card | Side | Axis | Before | Why now |", "|---|---|---|---|---|---|", *lost]
    if a.rescan:
        other = json.loads((Path(a.rescan).expanduser() / "results.json").read_text())
        md += ["", cross_scan(res, other)]
    if a.refs:
        md += ["", against_refs(res, json.loads(Path(a.refs).expanduser().read_text()))]
    md += ["", "Abstentions by reason:", ""]
    reasons = {}
    for r in res["cards"]:
        for side in SIDES:
            m = r.get(side) or {}
            if not m.get("axes"):
                reasons.setdefault(f"{side} (whole side): {_short(m.get('why'))}", []).append(r["position"])
                continue
            for k in AXES:
                v = m["axes"].get(k) or {}
                if v.get("status") != "measured":
                    reasons.setdefault(f"{side} {k}: {_short(v.get('why'))}", []).append(r["position"])
    for why, pos in sorted(reasons.items(), key=lambda kv: -len(kv[1])):
        md.append(f"- {len(pos)}x {why} (positions {', '.join(map(str, pos))})")
    text = "\n".join(md) + "\n"
    if a.md:
        Path(_private(a.md)).write_text(text)
    print(text)


def _short(why) -> str:
    import re
    return re.sub(r"\d+(\.\d+)?", "N", (why or "")[:140])


def cross_scan(A, B) -> str:
    rows, diffs = [], []
    both = agree = one = 0
    for ra, rb in zip(A["cards"], B["cards"]):
        for side in SIDES:
            for k in AXES:
                x, y = _axis(ra, side, k), _axis(rb, side, k)
                mx, my = x.get("status") == "measured", y.get("status") == "measured"
                if mx and my:
                    both += 1
                    d = abs(x["first_pct"] - y["first_pct"])
                    tol = (x["uncertainty_pts"] ** 2 + y["uncertainty_pts"] ** 2) ** 0.5
                    ok = d <= max(tol, 1.0)
                    agree += ok
                    diffs.append(d)
                    if not ok or d > 1.0:
                        rows.append(f"| {ra['position']} | {ra.get('name')} | {side} | {k} | {x['ratio']} ±{x['uncertainty_pts']:.1f} | "
                                    f"{y['ratio']} ±{y['uncertainty_pts']:.1f} | {d:.2f} | {'yes' if ok else 'NO'} |")
                elif mx or my:
                    one += 1
    diffs.sort()
    p95 = diffs[int(0.95 * (len(diffs) - 1))] if diffs else 0
    head = (f"Cross-scan ({A['set']} vs {B['set']}): measured on both {both}; agree within combined uncertainty "
            f"(or 1 point) {agree}/{both}; mean |diff| {sum(diffs) / max(1, len(diffs)):.2f}, p95 {p95:.2f}, "
            f"max {max(diffs or [0]):.2f} points; measured on one scan only {one}.")
    if rows:
        head += "\n\n| Pos | Card | Side | Axis | Scan A | Scan B | Diff | Agree |\n|---|---|---|---|---|---|---|---|\n" + "\n".join(rows)
    return head


def against_refs(res, refs) -> str:
    """Error of the automatic measurement against human verified reference ratios."""
    by_sha = {}
    for r in refs.get("references") or []:
        by_sha[(r.get("image_sha256"), r.get("side"))] = r
    errs, conf_wrong, rows = [], [], []
    n_ref = cover = 0
    for r in res["cards"]:
        sh = res["shas"].get(r["id"]) or {}
        for side in SIDES:
            ref = by_sha.get((sh.get(side), side))
            if not ref:
                continue
            for k in AXES:
                rv = ((ref.get("axes") or {}).get(k)) or {}
                if rv.get("status") != "measured":
                    continue
                n_ref += 1
                v = _axis(r, side, k)
                if v.get("status") != "measured":
                    continue
                cover += 1
                e = abs(v["first_pct"] - rv["first_pct"])
                errs.append(e)
                wrong = e > v["uncertainty_pts"] + 0.5      # calibration.REFERENCE_UNC_PTS
                if wrong:
                    conf_wrong.append(f"{r['position']} {side} {k}")
                rows.append(f"| {r['position']} | {r.get('name')} | {side} | {k} | {v['ratio']} ±{v['uncertainty_pts']:.1f} | "
                            f"{rv.get('ratio')} | {e:.2f} | {'NO' if wrong else 'yes'} |")
    errs.sort()
    if not errs:
        return f"Reference measurements matched: {n_ref} axes; none measured automatically."
    p95 = errs[int(0.95 * (len(errs) - 1))]
    return (f"Against references: {n_ref} reference axes, {cover} measured automatically; mean |error| "
            f"{sum(errs) / len(errs):.2f}, p95 {p95:.2f}, max {errs[-1]:.2f} points; outside the stated uncertainty: "
            f"{len(conf_wrong)} ({', '.join(conf_wrong) or 'none'}).\n\n"
            "| Pos | Card | Side | Axis | Automatic | Reference | Error | Within |\n|---|---|---|---|---|---|---|---|\n" + "\n".join(rows))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make-set")
    m.add_argument("--db")
    m.add_argument("--truth")
    m.add_argument("--batch")
    m.add_argument("--name", required=True)
    m.add_argument("--split", choices=("development", "validation"), required=True)
    m.add_argument("--dpi", type=int, default=600)
    m.add_argument("--catalog-dir", help="extra folder of cached catalog images (<product_id>_400w.jpg)")
    m.add_argument("--out", required=True)
    r = sub.add_parser("run")
    r.add_argument("--set", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    p = sub.add_parser("report")
    p.add_argument("run")
    p.add_argument("--before")
    p.add_argument("--rescan")
    p.add_argument("--refs")
    p.add_argument("--md")
    a = ap.parse_args()
    {"make-set": make_set, "run": run, "report": report}[a.cmd](a)


if __name__ == "__main__":
    main()
