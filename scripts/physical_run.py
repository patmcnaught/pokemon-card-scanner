#!/usr/bin/env python3
"""
Blind physical batch run: a real scanner batch (manifest v2 folder) through the production
pipeline (ingest, pairing with the confirmed back library, identification, pricing, local
draft) in an isolated database and data folder per mode. Nothing touches the production
database, inventory or eBay; the originals are copied, never modified.

  python scripts/physical_run.py ~/batch-YYYYMMDD-HHMMSS                       # blind run, all modes
  python scripts/physical_run.py BATCH --modes fast --truth ~/pcs-private/physical/truth.json
  python scripts/physical_run.py --score RESULTS/result.json --truth ~/pcs-private/physical/truth.json

Without --truth the report lists predictions only (for a blind test: Codex validates).
--score evaluates an existing, frozen result.json against the truth WITHOUT running
recognition again; the result file is never modified (scores go to a new scores-*.json).
It checks dataset identity (batch name; manifest checksum when the result or a
provenance.json next to it records one), missing sheets, duplicate and unexpected records
and incomplete predictions. Running a batch with --truth scores the fresh run the same way. Output (private): ~/pcs-private/physical/results/<batch>-<timestamp>/
  result.json (everything), summary.md (tables), and the isolated run folders.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import urllib.request
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = Path(os.getenv("PHYSICAL_PRIVATE_DIR", str(Path.home() / "pcs-private")))


class _NoQueue:
    def __init__(self):
        self.jobs = []

    def enqueue(self, kind, target, **kw):
        self.jobs.append((kind, target))


class _Capture:
    """Keeps the recognizer result of each card for the report."""

    def __init__(self, pipe):
        self.pipe, self.results = pipe, {}
        self.dir = pipe.dir

    def identify(self, path, key="card", mode=None, dpi=None):
        r = self.pipe.identify(path, key=key, mode=mode, dpi=dpi)
        self.results[key] = r
        return r


def run(batch: Path, modes: list[str], out: Path) -> dict:
    os.environ.setdefault("BACK_TEMPLATES_DIR", str(PRIVATE / "back_templates"))
    os.environ.setdefault("OLLAMA_NUM_CTX", "8192")
    os.environ.setdefault("EBAY_ENV", "sandbox")
    sys.path.insert(0, str(ROOT))
    from app.services import collection_profile, ocr
    from app.services.card_visual import default_library
    from app.services.catalog_index import CatalogIndex
    from app.services.database import DatabaseService
    from app.services.local_vision import OllamaVisionIdentifier
    from app.services.processing import Processing
    from app.services.recognizer import Config, Recognizer, Thresholds
    from app.services.visual_match import VisualMatcher

    th_file = ROOT / "data" / "recognizer_thresholds.json"
    thresholds = Thresholds(**json.loads(th_file.read_text())) if th_file.exists() else Thresholds()
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    reader = OllamaVisionIdentifier()
    esc = OllamaVisionIdentifier(model=os.getenv("ESCALATE_MODEL", "qwen3-vl:32b"), timeout=600)
    report = {"batch": batch.name, "started": datetime.now().isoformat(timespec="seconds"), "modes": {}}
    for mode in modes:
        d = out / mode
        os.environ["DATA_DIR"] = str(d / "data")
        dst = d / batch.name
        shutil.copytree(batch, dst)
        for f in dst.iterdir():
            f.chmod(0o644)
        db = DatabaseService(d / "scanner.db")
        pipe = Recognizer(cat, ocr=ocr.read_lines, visual=VisualMatcher(), llm=reader, derivatives_dir=d / "rec",
                          config=Config(thresholds=thresholds), escalate=esc, profile=collection_profile.load(db))
        pipe.mode = mode
        cap = _Capture(pipe)
        lib = default_library()
        proc = Processing(db, _NoQueue(), cap, cat, None, d / "data", None, lib)
        t0 = time.time()
        ing = proc.ingest(str(dst))
        m = {"ingest": ing, "ingest_s": round(time.time() - t0, 2), "back_templates": len(lib.templates), "cards": []}
        for c in db.get_session(batch.name).cards:
            rec = {"id": c.id, "front": c.filename, "back": c.back_filename, "pair_status": c.pair_status,
                   "error": c.error, "sku": c.sku}
            if c.pair_status not in ("quarantined", "missing") and c.path:
                t = time.time()
                proc.identify(c.id, mode=mode)
                rec["identify_s"] = round(time.time() - t, 2)
                proc.price(c.id)
                proc.draft(c.id)
                r = cap.results[c.id]
                det = db.get_card(c.id).details or {}
                p = r.product
                rec.update({"status": r.status, "product_id": p.product_id if p else None,
                            "name": p.name if p else None, "set": p.set_name if p else None,
                            "number": p.number if p else None, "printing": r.printing, "needs": r.needs,
                            "evidence": r.evidence, "candidates": [x.summary() for x in r.candidates[:5]],
                            "confidence": r.confidence, "readers": r.readers, "seconds": r.seconds,
                            "signals": r.signals,     # model votes, escalation, visual scores, gate inputs
                            "pricing": det.get("pricing"), "draft": det.get("listing_draft"),
                            "crop": (det.get("derivatives") or {}).get("crop"), "scan_dpi": det.get("scan_dpi")})
            m["cards"].append(rec)
        m["stats"] = dict(pipe.stats)
        report["modes"][mode] = m
    return report


def _sha(path: Path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else None


def provenance(batch: Path) -> dict:
    """Commit, models and dataset checksums recorded with every run."""
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.strip()
    models = {}
    try:
        tags = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5))
        models = {m["name"]: m["digest"] for m in tags.get("models", [])}
    except Exception:
        pass
    return {"git_commit": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain")),
            "models": models, "thresholds_sha256": _sha(ROOT / "data" / "recognizer_thresholds.json"),
            "set_codes_sha256": _sha(ROOT / "app" / "resources" / "set_codes.json"),
            "catalog_db_sha256": _sha(ROOT / "data" / "catalog.db"),
            "dataset": {"batch": batch.name, "manifest_sha256": _sha(batch / "manifest.json"),
                        "files": {p.name: _sha(p) for p in sorted(batch.iterdir()) if p.name != "manifest.json"}}}


def score(report: dict, truth: dict, dataset: dict | None = None) -> dict:
    """
    Pairing and identification against owner-confirmed truth (pages keyed by file name).
    Pure: never runs recognition. Returns {"errors": [...], "warnings": [...], "modes": {...}}.
    Errors (scores not trustworthy): truth has no entry for this batch, the dataset checksum
    differs, a front appears in two records. Every truth sheet must be accounted for in every
    mode: absent sheets count as missing, records not in the truth as unexpected, paired
    records without an identification result as incomplete.
    """
    out = {"batch": report.get("batch"), "errors": [], "warnings": [], "modes": {}}
    entry = truth.get("batches", {}).get(report.get("batch"))
    if not entry or not entry.get("pages"):
        out["errors"].append(f"truth has no pages for batch {report.get('batch')!r}")
        return out
    rec_ds = (report.get("provenance") or {}).get("dataset") or {}
    if rec_ds.get("batch") and rec_ds["batch"] != report.get("batch"):
        out["errors"].append(f"result provenance is for batch {rec_ds['batch']!r}, not {report.get('batch')!r}")
    if not rec_ds.get("manifest_sha256"):
        out["warnings"].append("result records no dataset checksum; identity checked by batch name only")
    elif dataset and dataset.get("manifest_sha256") and dataset["manifest_sha256"] != rec_ds["manifest_sha256"]:
        out["errors"].append("dataset manifest checksum differs from the one recorded with the result")
    pages = entry["pages"]
    sheets = {}
    for f, t in pages.items():
        sheets.setdefault(t["sheet"], {})[t["role"]] = (f, t)
    want = {}
    for n, v in sorted(sheets.items()):
        if "front" not in v:
            out["warnings"].append(f"truth sheet {n} has no front")
            continue
        want[v["front"][0]] = {"sheet": n, "back": v.get("back", (None,))[0], "product_id": v["front"][1].get("product_id")}
    for mode, m in report.get("modes", {}).items():
        s = {"sheets": len(want), "paired_right": 0, "paired_wrong": 0, "quarantined": 0, "missing": [],
             "unexpected": [], "duplicates": [], "incomplete": [], "correct": 0, "wrong": 0, "review": 0,
             "not_in_catalog": 0, "wrong_cards": [], "per_sheet": []}
        seen = {}
        for c in m.get("cards", []):
            files = [c.get("front"), c.get("back")]
            if c.get("front") in seen:
                s["duplicates"].append(c.get("front"))
                continue
            seen[c.get("front")] = c
            if c.get("front") not in want and not any(f in want for f in files if f):
                s["unexpected"].append(c.get("front") or c.get("id"))
        for front, w in want.items():
            c = seen.get(front)
            row = {"sheet": w["sheet"], "front": front, "truth_product_id": w["product_id"]}
            if c is None:
                s["missing"].append(front)
                row["outcome"] = "missing"
            elif c.get("pair_status") in ("quarantined", "missing"):
                s["quarantined"] += 1
                row["outcome"] = "quarantined"
            else:
                right = c.get("back") == w["back"]
                s["paired_right" if right else "paired_wrong"] += 1
                if "status" not in c:
                    s["incomplete"].append(front)
                    row["outcome"] = "incomplete"
                elif c["status"] == "matched" and w["product_id"] is not None and c.get("product_id") == w["product_id"]:
                    s["correct"] += 1
                    row["outcome"] = "correct"
                elif c["status"] == "matched":
                    s["wrong"] += 1
                    s["wrong_cards"].append({"front": front, "got": c.get("product_id"), "truth": w["product_id"]})
                    row["outcome"] = "wrong"
                else:
                    s["review"] += 1
                    row["outcome"] = "review"
                if w["product_id"] is None:
                    s["not_in_catalog"] += 1
                row.update(pairing="right" if right else "wrong", got_product_id=c.get("product_id"))
            s["per_sheet"].append(row)
        if s["duplicates"]:
            out["errors"].append(f"{mode}: duplicate records for {s['duplicates']}")
        for k in ("missing", "unexpected", "incomplete"):
            if s[k]:
                out["warnings"].append(f"{mode}: {len(s[k])} {k} record(s)")
        out["modes"][mode] = s
    return out


def score_only(result_path: Path, truth_path: Path) -> tuple[dict, Path]:
    """Score a frozen result.json; never runs recognition, never modifies the result."""
    report = json.loads(result_path.read_text())
    truth = json.loads(truth_path.read_text())
    prov_file = result_path.parent / "provenance.json"
    prov = json.loads(prov_file.read_text()) if prov_file.exists() else {}
    if prov and not report.get("provenance"):
        report = {**report, "provenance": prov}
    batch_dir = PRIVATE / "physical" / str(report.get("batch"))
    current = {"manifest_sha256": _sha(batch_dir / "manifest.json")} if (batch_dir / "manifest.json").exists() else None
    res = score(report, truth, current)
    res.update(result_file=str(result_path), result_sha256=_sha(result_path), truth_sha256=_sha(truth_path),
               scored_at=datetime.now().isoformat(timespec="seconds"))
    out = result_path.parent / f"scores-{datetime.now():%Y%m%d-%H%M%S}.json"
    n = 1
    while out.exists():
        out = result_path.parent / f"scores-{datetime.now():%Y%m%d-%H%M%S}-{n}.json"
        n += 1
    out.write_text(json.dumps(res, indent=1))
    return res, out


def summary_md(report: dict, scores: dict) -> str:
    lines = [f"# Physical run {report['batch']} ({report['started']})", ""]
    for mode, m in report["modes"].items():
        ing = m["ingest"]
        lines += [f"## {mode}", "", f"Ingest {m['ingest_s']} s: {ing.get('sheets')} sheets, {ing.get('paired')} paired, "
                  f"{ing.get('quarantined')} quarantined; back templates {m['back_templates']}.", "",
                  "| Front | Pairing | Result | Product | Printing | Needs | Time s | Draft blockers |", "|---|---|---|---|---|---|---|---|"]
        for c in m["cards"]:
            prod = f"{c.get('name')} ({c.get('set')} #{c.get('number')})" if c.get("product_id") else "-"
            dr = (c.get("draft") or {}).get("problems")
            lines.append(f"| {c['front'] or '-'} | {c['pair_status']} | {c.get('status', c.get('error') or '-')} | {prod} | "
                         f"{c.get('printing') or '-'} | {', '.join(c.get('needs') or []) or '-'} | {c.get('identify_s', '-')} | "
                         f"{'; '.join(dr) if dr else '-'} |")
        if mode in (scores.get("modes") or {}):
            s = scores["modes"][mode]
            lines += ["", f"Scored against truth: {s['correct']} correct, {s['wrong']} wrong, {s['review']} review; "
                      f"pairing {s['paired_right']} right, {s['paired_wrong']} wrong, {s['quarantined']} quarantined of {s['sheets']} sheets."]
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("batch", nargs="?")
    ap.add_argument("--score", help="existing result.json to score (no recognition is run)")
    ap.add_argument("--modes", default="fast,balanced,thorough")
    ap.add_argument("--truth", help="truth.json (owner-confirmed); omit for a blind run")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.score:
        if not a.truth:
            raise SystemExit("--score needs --truth")
        res, out = score_only(Path(a.score).expanduser(), Path(a.truth).expanduser())
        for mode, s in res["modes"].items():
            print(f"{mode}: {s['correct']} correct, {s['wrong']} wrong, {s['review']} review, {s['quarantined']} quarantined, "
                  f"{len(s['missing'])} missing; pairing {s['paired_right']} right, {s['paired_wrong']} wrong")
        for e in res["errors"]:
            print("ERROR", e)
        for w in res["warnings"]:
            print("WARN", w)
        print(f"scores: {out}")
        raise SystemExit(1 if res["errors"] else 0)
    if not a.batch:
        raise SystemExit("give a batch folder, or --score RESULT --truth TRUTH")
    batch = Path(a.batch).expanduser().resolve()
    if not (batch / "manifest.json").exists():
        raise SystemExit(f"{batch} has no manifest.json")
    out = Path(a.out) if a.out else PRIVATE / "physical" / "results" / f"{batch.name}-{datetime.now():%Y%m%d-%H%M%S}"
    if out.exists():
        raise SystemExit(f"{out} exists; refusing to overwrite results")
    out.mkdir(parents=True)
    prov = provenance(batch)
    report = run(batch, [m.strip() for m in a.modes.split(",") if m.strip()], out)
    report["provenance"] = prov
    scores = score(report, json.loads(Path(a.truth).expanduser().read_text())) if a.truth else {}
    report["scores"] = scores
    (out / "result.json").write_text(json.dumps(report, indent=1, default=str))
    (out / "summary.md").write_text(summary_md(report, scores))
    print(summary_md(report, scores))
    print(f"results: {out}")


if __name__ == "__main__":
    main()
