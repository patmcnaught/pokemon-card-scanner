#!/usr/bin/env python3
"""
Physical rescan regression harness (milestone 8).

Replays a real scanner batch through the production processing flow in an isolated folder:
ingest and pairing, first identification pass in the instance's processing mode
(unattended = balanced first pass), then the thorough second pass for every card that is not
matched (what the deferred `reidentify` job does). Nothing touches a live database, inventory,
scanner instance or eBay; the scans are copied, never modified.

The code under test is imported from --code (a checkout or `git worktree` of any commit), so
the same harness replays the frozen baseline commit and the corrected implementation.

  # replay (repeat N times to measure nondeterminism)
  python scripts/physical_regression.py run --code WT --batch SCANS/batch-X --label base \
      --data-seed ~/pcs-private/scanner-link-test/data --out OUT --repeat 2
  # frozen outcomes stored by the scanner instance (read-only database)
  python scripts/physical_regression.py frozen --db FROZEN.db --batch-id batch-X --out OUT/frozen-X.json
  # comparison tables against the private truth set
  python scripts/physical_regression.py report --truth TRUTH.json --col "Original frozen=OUT/frozen-A.json" ... --out OUT/report.md
  # cross-scan agreement, before/after transitions, repeat-run nondeterminism (pairs by position)
  python scripts/physical_regression.py compare --truth TRUTH.json --pair "Cross-scan=A.json,B.json" ... --out OUT/compare.md

All outputs are private (keep them outside Git). Each run records the commit, dirty flag,
models, catalog and thresholds hashes and the scan hashes with the results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PRIVATE = Path(os.getenv("PHYSICAL_PRIVATE_DIR", str(Path.home() / "pcs-private")))


def _sha(p: Path):
    p = Path(p)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() and p.is_file() else None


def _git(code: Path, *a):
    return subprocess.run(["git", "-C", str(code), *a], capture_output=True, text=True).stdout.strip()


def _models():
    try:
        tags = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5))
        return {m["name"]: m["digest"] for m in tags.get("models", [])}
    except Exception:
        return {}


class _NoQueue:
    def __init__(self):
        self.jobs = []

    def enqueue(self, kind, target, **kw):
        self.jobs.append((kind, target))
        return len(self.jobs)


class _Capture:
    def __init__(self, pipe):
        self.pipe, self.results = pipe, {}
        self.dir = pipe.dir
        self.mode = pipe.mode

    def identify(self, path, key="card", mode=None, dpi=None):
        r = self.pipe.identify(path, key=key, mode=mode, dpi=dpi)
        self.results.setdefault(key, []).append((mode or self.pipe.mode, r))
        return r


def _result_row(r, seconds):
    p = r.product
    sig = dict(r.signals or {})
    return {"status": r.status, "product_id": p.product_id if p else None, "name": p.name if p else None,
            "set": p.set_name if p else None, "number": p.number if p else None, "printing": r.printing,
            "needs": r.needs, "confidence": r.confidence, "evidence": r.evidence,
            "candidates": [c.summary() for c in r.candidates[:10]], "readers": r.readers,
            "seconds": round(seconds, 2), "signals": sig}


def run_once(code: Path, batch: Path, out: Path, data_seed: Path, mode: str) -> dict:
    """One replay in its own folder. Must run in a fresh process (module-level paths read env)."""
    out.mkdir(parents=True, exist_ok=True)
    data = out / "data"
    data.mkdir(exist_ok=True)
    # reference images: start from the instance's cache (copied), fetch the rest on demand
    ref = data / "catalog_images"
    if not ref.exists():
        shutil.copytree(data_seed / "catalog_images", ref)
    before_refs = {p.name for p in ref.iterdir()}
    if (data_seed / "back_library.npz").exists():
        shutil.copy2(data_seed / "back_library.npz", data / "back_library.npz")
    os.environ.update({
        "DATA_DIR": str(data), "CATALOG_IMAGES_DIR": str(ref),
        "BACK_TEMPLATES_DIR": os.getenv("BACK_TEMPLATES_DIR", str(PRIVATE / "back_templates")),
        "STAMP_TEMPLATES_DIR": os.getenv("STAMP_TEMPLATES_DIR", str(PRIVATE / "stamp_templates")),
        "OLLAMA_NUM_CTX": os.getenv("OLLAMA_NUM_CTX", "8192"), "EBAY_ENV": "sandbox",
        "PROCESSING_MODE": mode})
    sys.path.insert(0, str(code))
    from app.services import collection_profile, ocr
    from app.services.card_visual import default_library
    from app.services.catalog_index import CatalogIndex
    from app.services.database import DatabaseService
    from app.services.local_vision import OllamaVisionIdentifier
    from app.services.processing import Processing
    from app.services.recognizer import Config, Recognizer, Thresholds
    from app.services.visual_match import VisualMatcher
    import app.services.recognizer as recmod
    assert Path(recmod.__file__).resolve().is_relative_to(code.resolve()), recmod.__file__

    th_file = data_seed / "recognizer_thresholds.json"
    thresholds = Thresholds(**json.loads(th_file.read_text())) if th_file.exists() else Thresholds()
    catalog_db = (data_seed / "catalog.db").resolve()
    cat = CatalogIndex(catalog_db)
    reader = OllamaVisionIdentifier()
    esc = OllamaVisionIdentifier(model=os.getenv("ESCALATE_MODEL", "qwen3-vl:32b"), timeout=600)
    esc = esc if esc.health().get("ok") else None
    dst = out / batch.name
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(batch, dst)
    for f in dst.iterdir():
        f.chmod(0o644)
    db = DatabaseService(out / "scanner.db")
    pipe = Recognizer(cat, ocr=ocr.read_lines if ocr.available() else None, visual=VisualMatcher(), llm=reader,
                      derivatives_dir=out / "rec", config=Config(thresholds=thresholds), escalate=esc,
                      profile=collection_profile.load(db))
    pipe.mode = mode
    cap = _Capture(pipe)
    lib = default_library()
    q = _NoQueue()
    proc = Processing(db, q, cap, cat, None, data, None, lib)
    t0 = time.time()
    ing = proc.ingest(str(dst))
    rep = {"batch": batch.name, "mode": mode, "ingest": ing, "ingest_s": round(time.time() - t0, 2),
           "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "provenance": {"code": str(code), "git_commit": _git(code, "rev-parse", "HEAD"),
                          "git_dirty": bool(_git(code, "status", "--porcelain", "--untracked-files=no")),
                          "models": _models(), "escalation": getattr(esc, "model", None),
                          "thresholds": json.loads(th_file.read_text()) if th_file.exists() else None,
                          "thresholds_sha256": _sha(th_file), "catalog_db_sha256": _sha(catalog_db),
                          "manifest_sha256": _sha(batch / "manifest.json"),
                          "files": {p.name: _sha(p) for p in sorted(batch.iterdir()) if p.is_file()}},
           "cards": []}
    for pos, c in enumerate(sorted(db.get_session(batch.name).cards, key=lambda c: c.scan_seq or 0), 1):
        rec = {"position": pos, "id": c.id, "front": c.filename, "back": c.back_filename,
               "pair_status": c.pair_status, "passes": []}
        if c.pair_status not in ("quarantined", "missing") and c.path:
            t = time.time()
            proc.identify(c.id, mode=mode)
            first_s = time.time() - t
            rec["passes"].append({"mode": mode, **_result_row(cap.results[c.id][-1][1], first_s)})
            if rec["passes"][-1]["status"] != "matched":
                t = time.time()
                proc.identify(c.id, mode="thorough", second_pass=True)
                rec["passes"].append({"mode": "thorough", **_result_row(cap.results[c.id][-1][1], time.time() - t)})
            final = rec["passes"][-1]
            rec.update({k: final[k] for k in ("status", "product_id", "name", "set", "number", "printing",
                                               "needs", "confidence", "candidates", "evidence")})
            rec["seconds_total"] = round(sum(p["seconds"] for p in rec["passes"]), 2)
            det = db.get_card(c.id).details or {}
            rec["route"] = (det.get("routing") or {}).get("route") if isinstance(det.get("routing"), dict) else det.get("route")
        rep["cards"].append(rec)
    rep["fetched_refs"] = sorted({p.name for p in ref.iterdir()} - before_refs)
    rep["stats"] = dict(getattr(pipe, "stats", {}) or {})
    rep["finished"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return rep


def cmd_run(a):
    code, batch, out = Path(a.code).resolve(), Path(a.batch).expanduser().resolve(), Path(a.out).expanduser()
    if a.child:
        rep = run_once(code, batch, Path(a.child), Path(a.data_seed).expanduser(), a.mode)
        (Path(a.child) / "result.json").write_text(json.dumps(rep, indent=1, default=str))
        return
    for i in range(1, a.repeat + 1):
        d = out / f"{a.label}-{batch.name}-r{i}"
        if (d / "result.json").exists() and not a.force:
            print(f"exists, skipped: {d}")
            continue
        if d.exists():
            shutil.rmtree(d)
        t = time.time()
        # a fresh interpreter per replay: module-level paths (DATA_DIR, reference images) read env at import
        cmd = [sys.executable, __file__, "run", "--code", str(code), "--batch", str(batch), "--label", a.label,
               "--out", str(out), "--data-seed", a.data_seed, "--mode", a.mode, "--child", str(d)]
        subprocess.run(cmd, check=True, cwd=str(code))
        print(f"{d} done in {time.time() - t:.0f} s", flush=True)


def frozen(db: Path, batch_id: str) -> dict:
    """Outcomes the scanner instance stored (read-only)."""
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = c.execute("select id, filename, back_filename, pair_status, status, catalog_entry, details, scan_seq "
                     "from cards where batch_id=? order by scan_seq", (batch_id,)).fetchall()
    cards = []
    for pos, (cid, front, back, pair, status, ce, det, seq) in enumerate(rows, 1):
        ce = json.loads(ce) if ce else {}
        d = json.loads(det) if det else {}
        passes = d.get("passes") or []
        cards.append({"position": pos, "id": cid, "front": front, "back": back, "pair_status": pair,
                      "status": d.get("id_status") or status, "product_id": ce.get("product_id"),
                      "name": ce.get("product_name"), "set": ce.get("set_name"), "number": ce.get("number"),
                      "printing": d.get("printing"), "needs": d.get("needs"), "confidence": d.get("id_confidence"),
                      "candidates": d.get("candidates") or [], "evidence": d.get("id_evidence") or [],
                      "seconds_total": d.get("id_seconds"), "thorough_passes": len(passes),
                      "passes": [{"mode": p.get("mode"), "status": p.get("status")} for p in passes]})
    return {"batch": batch_id, "source": str(db), "source_sha256": _sha(db), "cards": cards}


def cmd_frozen(a):
    r = frozen(Path(a.db).expanduser(), a.batch_id)
    Path(a.out).write_text(json.dumps(r, indent=1))
    print(f"{len(r['cards'])} cards -> {a.out}")


# ------------------------------------------------------------------ scoring

def score_card(c: dict, t: dict) -> dict:
    """c: one card result; t: its truth entry. Outcome: correct | wrong | review (unresolved)."""
    truth_pid = t.get("product_id")
    cands = [x.get("product_id") for x in (c.get("candidates") or [])]
    status = c.get("status")
    if status == "matched" and truth_pid is None:
        outcome = "unverified"      # exact product not established by the truth set (owner confirmation)
    elif status == "matched" and c.get("product_id") == truth_pid:
        outcome = "correct"
    elif status == "matched":
        outcome = "wrong"
    else:
        outcome = "review"
    pr_truth = t.get("printing")
    printing = None
    if pr_truth and status == "matched" and c.get("printing"):
        printing = c["printing"] == pr_truth
    elif status == "matched" and c.get("printing") and not pr_truth:
        printing = "unknown truth"
    thorough = c.get("thorough_passes")
    if thorough is None:
        thorough = sum(1 for p in c.get("passes", []) if p.get("mode") == "thorough")
    return {"outcome": outcome, "top1": bool(cands) and cands[0] == truth_pid,
            "top3": truth_pid in cands[:3] or (status == "matched" and c.get("product_id") == truth_pid),
            "printing_ok": printing, "thorough": thorough, "seconds": c.get("seconds_total")}


def summarize(res: dict, truth: dict) -> dict:
    pages = truth["positions"]
    per = {}
    for c in res["cards"]:
        t = pages.get(str(c["position"]))
        if t:
            per[c["position"]] = {**score_card(c, t), "got": c.get("product_id"), "status": c.get("status"),
                                  "printing": c.get("printing"), "truth": t.get("product_id")}
    n = len(per)
    cnt = lambda k, v: sum(1 for x in per.values() if x[k] == v)
    pk = [x for x in per.values() if x["printing_ok"] in (True, False)]
    secs = [x["seconds"] for x in per.values() if isinstance(x["seconds"], (int, float))]
    return {"n": n, "correct": cnt("outcome", "correct"), "wrong": cnt("outcome", "wrong"),
            "review": cnt("outcome", "review"), "unverified": cnt("outcome", "unverified"),
            "exact_product": sum(1 for x in per.values() if x["got"] == x["truth"] and x["status"] == "matched"),
            "top3": cnt("top3", True), "printing_known": len(pk), "printing_ok": sum(1 for x in pk if x["printing_ok"]),
            "avg_seconds": round(sum(secs) / len(secs), 2) if secs else None,
            "thorough": sum(x["thorough"] or 0 for x in per.values()), "per": per}


def cmd_report(a):
    truth = json.loads(Path(a.truth).expanduser().read_text())
    cols = []
    for spec in a.col:
        name, path = spec.split("=", 1)
        res = json.loads(Path(path).expanduser().read_text())
        tb = truth["batches"].get(res["batch"])
        if not tb:
            sys.exit(f"truth has no batch {res['batch']}")
        cols.append((name, res, summarize(res, tb)))
    pct = lambda x, n: f"{x}/{n} ({100 * x / n:.1f}%)" if n else "-"
    lines = ["| Metric | " + " | ".join(n for n, _, _ in cols) + " |", "|---|" + "---:|" * len(cols)]
    rows = [("Correct automatic identifications", lambda s: pct(s["correct"], s["n"])),
            ("Incorrect automatic identifications", lambda s: str(s["wrong"])),
            ("Unresolved identifications", lambda s: str(s["review"])),
            ("Matched, exact product unverifiable (owner)", lambda s: str(s["unverified"])),
            ("Exact product accuracy", lambda s: pct(s["exact_product"], s["n"])),
            ("Top-3 candidate recall", lambda s: pct(s["top3"], s["n"])),
            ("Printing accuracy where known", lambda s: pct(s["printing_ok"], s["printing_known"])),
            ("Average processing time (s per card)", lambda s: str(s["avg_seconds"])),
            ("Thorough passes required", lambda s: str(s["thorough"]))]
    for label, f in rows:
        lines.append(f"| {label} | " + " | ".join(f(s) for _, _, s in cols) + " |")
    lines += ["", "Per position (outcome; product id when matched):", "",
              "| Pos | Truth | " + " | ".join(n for n, _, _ in cols) + " |", "|---|---|" + "---|" * len(cols)]
    positions = sorted({p for _, _, s in cols for p in s["per"]})
    for p in positions:
        t = None
        cells = []
        for _, _, s in cols:
            x = s["per"].get(p)
            t = t or (x and x["truth"])
            cells.append("-" if not x else (x["outcome"] + (f" {x['got']}" if x["outcome"] == "wrong" else "")))
        lines.append(f"| {p} | {t} | " + " | ".join(cells) + " |")
    out = "\n".join(lines) + "\n"
    if a.out:
        Path(a.out).write_text(out)
        Path(a.out).with_suffix(".json").write_text(json.dumps({n: s for n, _, s in cols}, indent=1, default=str))
    print(out)


def _reason(c: dict) -> str:
    """The acceptance or rejection reason: the gate's last evidence line."""
    ev = [e for e in (c.get("evidence") or []) if not e.startswith(("thorough second pass", "second pass:"))]
    return ev[-1] if ev else ""


def cmd_compare(a):
    """Pairs of results by physical position: two scans of the same cards (cross-scan), before
    and after a change, or repeated runs of one batch (nondeterminism)."""
    truth = json.loads(Path(a.truth).expanduser().read_text())
    lines, out = [], {}
    for spec in a.pair:
        name, x, y = spec.split("=", 1)[0], *spec.split("=", 1)[1].split(",")
        X, Y = (json.loads(Path(p).expanduser().read_text()) for p in (x, y))
        sx = summarize(X, truth["batches"][X["batch"]])["per"]
        sy = summarize(Y, truth["batches"][Y["batch"]])["per"]
        cx, cy = ({c["position"]: c for c in R["cards"]} for R in (X, Y))
        trans, agree, diffs = {}, 0, []
        for p in sorted(set(sx) & set(sy)):
            ox, oy = sx[p]["outcome"], sy[p]["outcome"]
            trans[f"{ox}->{oy}"] = trans.get(f"{ox}->{oy}", 0) + 1
            same = (cx[p].get("status"), cx[p].get("product_id"), cx[p].get("printing")) == \
                   (cy[p].get("status"), cy[p].get("product_id"), cy[p].get("printing"))
            agree += same
            rx, ry = _reason(cx[p]), _reason(cy[p])
            if not same or rx != ry:
                diffs.append(f"| {p} | {ox} {cx[p].get('product_id') or ''} | {oy} {cy[p].get('product_id') or ''} | "
                             f"{rx[:90]} | {ry[:90]} |")
        n = len(set(sx) & set(sy))
        out[name] = {"n": n, "agree": agree, "transitions": trans}
        lines += [f"### {name}", "", f"Identical status, product and printing: {agree}/{n}. Transitions: "
                  + ", ".join(f"{k} {v}" for k, v in sorted(trans.items())), ""]
        if diffs:
            lines += ["| Pos | A | B | A reason | B reason |", "|---|---|---|---|---|", *diffs, ""]
    text = "\n".join(lines) + "\n"
    if a.out:
        Path(a.out).write_text(text)
        Path(a.out).with_suffix(".json").write_text(json.dumps(out, indent=1))
    print(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--code", default=str(HERE))
    r.add_argument("--batch", required=True)
    r.add_argument("--label", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--data-seed", required=True, help="instance data folder: thresholds, catalog, reference images, back library")
    r.add_argument("--mode", default="unattended")
    r.add_argument("--repeat", type=int, default=1)
    r.add_argument("--force", action="store_true")
    r.add_argument("--child", help=argparse.SUPPRESS)
    f = sub.add_parser("frozen")
    f.add_argument("--db", required=True)
    f.add_argument("--batch-id", required=True)
    f.add_argument("--out", required=True)
    p = sub.add_parser("report")
    p.add_argument("--truth", required=True)
    p.add_argument("--col", action="append", required=True, help="'Column name=result.json'")
    p.add_argument("--out")
    c = sub.add_parser("compare")
    c.add_argument("--truth", required=True)
    c.add_argument("--pair", action="append", required=True, help="'Name=A.json,B.json'")
    c.add_argument("--out")
    a = ap.parse_args()
    {"run": cmd_run, "frozen": cmd_frozen, "report": cmd_report, "compare": cmd_compare}[a.cmd](a)


if __name__ == "__main__":
    main()
