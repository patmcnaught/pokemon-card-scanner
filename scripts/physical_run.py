#!/usr/bin/env python3
"""
Blind physical batch run: a real scanner batch (manifest v2 folder) through the production
pipeline (ingest, pairing with the confirmed back library, identification, pricing, local
draft) in an isolated database and data folder per mode. Nothing touches the production
database, inventory or eBay; the originals are copied, never modified.

  python scripts/physical_run.py ~/batch-YYYYMMDD-HHMMSS                       # blind run, all modes
  python scripts/physical_run.py BATCH --modes fast --truth ~/pcs-private/physical/truth.json

Without --truth the report lists predictions only (for a blind test: Codex validates).
With --truth (same format as ~/pcs-private/physical/truth.json) it also scores pairing and
identification. Output (private): ~/pcs-private/physical/results/<batch>-<timestamp>/
  result.json (everything), summary.md (tables), and the isolated run folders.
"""

from __future__ import annotations

import argparse
import json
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
                            "pricing": det.get("pricing"), "draft": det.get("listing_draft"),
                            "crop": (det.get("derivatives") or {}).get("crop"), "scan_dpi": det.get("scan_dpi")})
            m["cards"].append(rec)
        m["stats"] = dict(pipe.stats)
        report["modes"][mode] = m
    return report


def score(report: dict, truth: dict) -> dict:
    """Pairing and identification against owner-confirmed truth (pages keyed by file name)."""
    pages = truth.get("batches", {}).get(report["batch"], {}).get("pages", {})
    if not pages:
        return {}
    sheets = {}
    for f, t in pages.items():
        sheets.setdefault(t["sheet"], {})[t["role"]] = (f, t)
    want = {v["front"][0]: (v.get("back", (None,))[0], v["front"][1].get("product_id")) for v in sheets.values() if "front" in v}
    out = {}
    for mode, m in report["modes"].items():
        s = {"sheets": len(want), "paired_right": 0, "paired_wrong": 0, "quarantined": 0,
             "correct": 0, "wrong": 0, "review": 0, "wrong_cards": []}
        for c in m["cards"]:
            if c["pair_status"] in ("quarantined", "missing"):
                s["quarantined"] += 1
                continue
            back, pid = want.get(c["front"], (None, None))
            s["paired_right" if (c["front"] in want and c["back"] == back) else "paired_wrong"] += 1
            if c.get("status") == "matched":
                if c.get("product_id") == pid:
                    s["correct"] += 1
                else:
                    s["wrong"] += 1
                    s["wrong_cards"].append({"front": c["front"], "got": c.get("product_id"), "truth": pid})
            else:
                s["review"] += 1
        out[mode] = s
    return out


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
        if mode in scores:
            s = scores[mode]
            lines += ["", f"Scored against truth: {s['correct']} correct, {s['wrong']} wrong, {s['review']} review; "
                      f"pairing {s['paired_right']} right, {s['paired_wrong']} wrong, {s['quarantined']} quarantined of {s['sheets']} sheets."]
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("batch")
    ap.add_argument("--modes", default="fast,balanced,thorough")
    ap.add_argument("--truth", help="truth.json (owner-confirmed); omit for a blind run")
    ap.add_argument("--out")
    a = ap.parse_args()
    batch = Path(a.batch).expanduser().resolve()
    if not (batch / "manifest.json").exists():
        raise SystemExit(f"{batch} has no manifest.json")
    out = Path(a.out) if a.out else PRIVATE / "physical" / "results" / f"{batch.name}-{datetime.now():%Y%m%d-%H%M%S}"
    if out.exists():
        raise SystemExit(f"{out} exists; refusing to overwrite results")
    out.mkdir(parents=True)
    report = run(batch, [m.strip() for m in a.modes.split(",") if m.strip()], out)
    scores = score(report, json.loads(Path(a.truth).expanduser().read_text())) if a.truth else {}
    report["scores"] = scores
    (out / "result.json").write_text(json.dumps(report, indent=1, default=str))
    (out / "summary.md").write_text(summary_md(report, scores))
    print(summary_md(report, scores))
    print(f"results: {out}")


if __name__ == "__main__":
    main()
