#!/usr/bin/env python3
"""
Grading evidence on real scans, on an ISOLATED COPY of a database (the source is opened
read-only and backed up into --out; scans are only read). For each card: centering on both
sides, corner and edge measurements (no model) and the grading candidate class with reasons.
Two runs of the same physical cards (a rescan) can be compared position by position.

  python scripts/grading_eval.py run --db SRC/scanner.db --out OUT/orig [--batch ID]
  python scripts/grading_eval.py compare OUT/orig/grading.json OUT/rescan/grading.json [--md OUT/compare.md]

--out must be outside the Git checkout (card-specific results stay private).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def run(a):
    out = Path(a.out).expanduser().resolve()
    if ROOT in out.parents or out == ROOT:
        raise SystemExit("--out must be outside the Git checkout")
    out.mkdir(parents=True, exist_ok=True)
    copy = out / "scanner.db"
    src = sqlite3.connect(f"file:{Path(a.db).expanduser()}?mode=ro", uri=True)
    with sqlite3.connect(str(copy)) as dst:
        src.backup(dst)
    src.close()
    from app.services import grading
    from app.services.database import DatabaseService
    from app.services.jobs import JobQueue
    from app.services.processing import Processing
    from app.services.review import Economics
    db = DatabaseService(copy)
    proc = Processing(db, JobQueue(out / "jobs.db"))
    cards = [c for s in db.list_sessions(1000, 0) for c in (db.get_session_cards(s.id) or [])
             if (not a.batch or c.batch_id == a.batch) and c.path]
    cards.sort(key=lambda c: (c.batch_id or "", c.scan_seq or 0))
    if a.fill_market:
        # replays that never ran the price job: the catalog's TCGplayer market price stands in
        for c in cards:
            d = dict(c.details or {})
            if (d.get("pricing") or {}).get("market") is None and c.catalog_entry and c.catalog_entry.market_price is not None:
                d["pricing"] = {**(d.get("pricing") or {}), "market": c.catalog_entry.market_price,
                                "source": "catalog market (filled by grading_eval)"}
                db.merge_details(c.id, {"pricing": d["pricing"]})
    profiles, settings, thr = grading.load_profiles(db), grading.GradingSettings.load(db), Economics.load(db).grading_usd
    rows = []
    for i, c in enumerate(cards, 1):
        t = time.time()
        proc.grading(c.id)
        sec = time.time() - t
        c = db.get_card(c.id)
        d = c.details or {}
        g = grading.classify(c, profiles, settings, thr)
        cen = {}
        for side in ("front", "back"):
            m = (d.get("centering") or {}).get(side) or {}
            cen[side] = {"status": m.get("status"), "why": m.get("why"), "confidence": m.get("confidence"),
                         "angle_deg": m.get("angle_deg"),
                         "axes": {k: {kk: v.get(kk) for kk in ("status", "ratio", "first_pct", "uncertainty_pts", "why")}
                                  for k, v in (m.get("axes") or {}).items()}}
        rows.append({"position": i, "id": c.id, "sku": c.sku, "name": c.identification.name if c.identification else None,
                     "number": c.identification.number if c.identification else None,
                     "market": (d.get("pricing") or {}).get("market"), "class": g["class"], "reasons": g["reasons"],
                     "checks": g["checks"], "centering": cen, "seconds": round(sec, 2),
                     "condition_measurable": {s: ((d.get("grading_condition") or {}).get("measured") or {}).get(s, {}).get("measurable")
                                              for s in ("front", "back")}})
        print(f"{i:02d} {c.sku} {rows[-1]['name']!s:28.28} {g['class']:12} {sec:4.1f}s", flush=True)
    res = {"source": str(a.db), "copy": str(copy), "batch": a.batch, "threshold_usd": thr, "fill_market": a.fill_market,
           "settings": vars(settings), "cards": rows}
    (out / "grading.json").write_text(json.dumps(res, indent=1, default=float))
    print(summary(res))


def summary(res) -> str:
    rows = res["cards"]
    axes_total = axes_meas = 0
    lines = []
    for side in ("front", "back"):
        for k in ("left_right", "top_bottom"):
            vals = [r["centering"][side]["axes"].get(k) or {} for r in rows]
            m = sum(1 for v in vals if v.get("status") == "measured")
            axes_total += len(vals)
            axes_meas += m
            lines.append(f"{side} {k}: measured {m}/{len(vals)}")
    cls = {k: sum(1 for r in rows if r["class"] == k) for k in ("strong", "borderline", "unlikely", "insufficient")}
    t = [r["seconds"] for r in rows]
    return ("\n".join(lines) + f"\naxes measured {axes_meas}/{axes_total}; classes {cls}; "
            f"time per card mean {sum(t) / max(1, len(t)):.2f} s, max {max(t or [0]):.2f} s")


def compare(a):
    A, B = (json.loads(Path(p).read_text()) for p in (a.a, a.b))
    out = ["| Pos | Card | Side | Axis | Scan A | Scan B | Diff | Within ± |", "|---|---|---|---|---|---|---|---|"]
    both = agree = only_one = neither = 0
    diffs = []
    for ra, rb in zip(A["cards"], B["cards"]):
        for side in ("front", "back"):
            for k in ("left_right", "top_bottom"):
                x, y = ra["centering"][side]["axes"].get(k) or {}, rb["centering"][side]["axes"].get(k) or {}
                mx, my = x.get("status") == "measured", y.get("status") == "measured"
                if mx and my:
                    both += 1
                    d = abs(x["first_pct"] - y["first_pct"])
                    tol = (x["uncertainty_pts"] ** 2 + y["uncertainty_pts"] ** 2) ** 0.5
                    ok = d <= max(tol, 1.0)
                    agree += ok
                    diffs.append(d)
                    out.append(f"| {ra['position']} | {ra['name']} | {side} | {k} | {x['ratio']} ±{x['uncertainty_pts']:.1f} | "
                               f"{y['ratio']} ±{y['uncertainty_pts']:.1f} | {d:.2f} | {'yes' if ok else 'NO'} |")
                elif mx or my:
                    only_one += 1
                    out.append(f"| {ra['position']} | {ra['name']} | {side} | {k} | {x.get('ratio') or 'abstained'} | "
                               f"{y.get('ratio') or 'abstained'} | | |")
                else:
                    neither += 1
    cls_same = sum(1 for ra, rb in zip(A["cards"], B["cards"]) if ra["class"] == rb["class"])
    head = (f"Axes measured on both scans: {both}; agree within combined uncertainty (or 1 point): {agree}/{both}; "
            f"mean |diff| {sum(diffs) / max(1, len(diffs)):.2f} pts, max {max(diffs or [0]):.2f}. "
            f"Measured on one scan only: {only_one}. Abstained on both: {neither}. "
            f"Same class on both scans: {cls_same}/{len(A['cards'])}.")
    md = head + "\n\n" + "\n".join(out) + "\n"
    if a.md:
        Path(a.md).write_text(md)
    print(head)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--db", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--batch")
    r.add_argument("--fill-market", action="store_true", help="use the catalog market price when the copy has none")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--md")
    a = ap.parse_args()
    run(a) if a.cmd == "run" else compare(a)


if __name__ == "__main__":
    main()
