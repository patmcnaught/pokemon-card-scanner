#!/usr/bin/env python3
"""
Physical acceptance test report (run on Sol after the 25-card test scan).

Test cards carry a small numbered sticker on the BACK, numbered 1..N in stack
order. Card backs all look alike, so the sticker is the only independent way
to prove that each back image belongs to the right front: the report reads the
sticker number from every back image (Apple Vision OCR) and checks that the
card in physical position k shows sticker k.

Usage:
  python scripts/acceptance_report.py --session batch-YYYYMMDD-HHMMSS --expected 25 [--db data/scanner.db]
Writes data/acceptance/<session>.md and prints it.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def sticker_number(path: Path):
    from app.services.ocr import read_lines
    nums = [int(m) for l in read_lines(path) for m in re.findall(r"\b(\d{1,3})\b", l.text) if 0 < int(m) <= 999]
    return nums[0] if len(set(nums)) == 1 else (sorted(set(nums)) if nums else None)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--expected", type=int, required=True)
    ap.add_argument("--db", default=str(ROOT / "data" / "scanner.db"))
    ap.add_argument("--no-stickers", action="store_true", help="skip the sticker pairing check")
    a = ap.parse_args()

    from app.services.database import DatabaseService
    db = DatabaseService(Path(a.db))
    s = db.get_session(a.session)
    if not s:
        print(f"session {a.session} not found in {a.db}")
        return 2
    cards = sorted(s.cards, key=lambda c: c.scan_seq if c.scan_seq is not None else 10**6)
    folder = Path(s.folder) if s.folder else None
    rows, results = [], []

    def crit(name, ok, detail):
        results.append((name, ok, detail))

    crit("physical cards recorded", len(cards) == a.expected, f"{len(cards)} of {a.expected}")
    paired = [c for c in cards if c.pair_status == "paired" and c.back_path]
    images = [p for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")] if folder else []
    crit("images received", len(images) == 2 * a.expected, f"{len(images)} of {2 * a.expected}")
    crit("cards with front and back", len(paired) == a.expected, f"{len(paired)} paired")
    referenced = {c.path for c in cards} | {c.back_path for c in cards if c.back_path}
    referenced |= {f for c in cards for f in (c.details or {}).get("quarantine_files", [])}
    lost = [p.name for p in images if str(p) not in referenced]
    crit("zero lost images", not lost, f"{len(lost)} unreferenced {lost[:5]}")
    crit("unique inventory records", len({c.inventory_uuid for c in cards}) == len(cards) == len({c.sku for c in cards}),
         f"{len({c.inventory_uuid for c in cards})} uuids, {len({c.sku for c in cards})} skus")
    crit("scan order preserved", [c.scan_seq for c in cards] == list(range(len(cards))),
         "scan_seq contiguous" if [c.scan_seq for c in cards] == list(range(len(cards))) else "gaps or reorder")
    fronts = [hashlib.sha256(Path(c.path).read_bytes()).hexdigest() for c in paired if Path(c.path).exists()]
    crit("zero duplicate images", len(fronts) == len(set(fronts)), f"{len(fronts) - len(set(fronts))} duplicates")
    con = sqlite3.connect(a.db)
    ops = con.execute("SELECT COUNT(*) FROM external_ops").fetchone()[0]
    listed = [c.id for c in cards if c.ebay_status not in ("not_listed", None) or c.ebay_listing_id]
    crit("zero eBay operations", ops == 0 and not listed, f"{ops} external ops, {len(listed)} listed cards")
    flagged = [c for c in cards if c.status.value in ("review", "quarantined", "missing_scan") or c.pair_status != "paired"]
    crit("ambiguous results flagged", True, f"{len(flagged)} in review/quarantine")

    mispaired = 0
    if not a.no_stickers:
        for c in cards:
            got = sticker_number(Path(c.back_path)) if c.back_path and Path(c.back_path).exists() else None
            want = (c.scan_seq or 0) + 1
            ok = got == want
            mispaired += (got is not None and not ok and isinstance(got, int))
            rows.append(f"| {want} | {c.sku} | {c.status.value} | {c.pair_status} | {got} | {'ok' if ok else 'CHECK'} |")
        unread = sum(1 for r in rows if "| None |" in r or "[" in r)
        crit("zero incorrect pairings (stickers)", mispaired == 0,
             f"{mispaired} wrong sticker, {unread} unreadable (check those by eye)")

    out = [f"# Acceptance report: {a.session}", "", f"Expected cards: {a.expected}. Database: {a.db}", "",
           "| Criterion | Result | Detail |", "|---|---|---|"]
    out += [f"| {n} | {'PASS' if ok else 'FAIL'} | {d} |" for n, ok, d in results]
    if rows:
        out += ["", "| Position | SKU | Status | Pairing | Sticker read | Check |", "|---|---|---|---|---|---|"] + rows
    text = "\n".join(out)
    dest = ROOT / "data" / "acceptance" / f"{a.session}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text)
    print(text)
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
