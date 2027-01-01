#!/usr/bin/env python3
"""
Identification evaluation tables (milestone 11) from frozen benchmark result files.

  python scripts/id_eval.py data/benchmark2/results/A.json data/benchmark2/results/B.json [--labels A,B] [--md OUT.md]

Per file: automatic identification rate, correct and incorrect automatic rates, top-1/3/5
candidate accuracy, unresolved rate, manual intervention rate (identity unresolved, or the exact
printing still needs a person), mean and p95 seconds per card; and the same by generation
(series), layout (from the catalog rarity: full art or special art vs regular frame) and rarity.
Result files are never modified.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

FULL_ART = re.compile(r"(?i)illustration|special|hyper|secret|full art|ultra rare|trainer gallery|character|shiny|"
                      r"rainbow|gold|alternate|double rare|futuristic|pikachu rare|mega attack")


def layout(r) -> str:
    return "full or special art" if FULL_ART.search(r.get("rarity") or "") else "regular frame"


def metrics(rows) -> dict:
    n = len(rows)
    if not n:
        return {}
    auto = [r for r in rows if r["outcome"] != "review"]
    ok = sum(r["outcome"] == "correct" for r in rows)
    bad = sum(r["outcome"] == "false_positive" for r in rows)
    manual = sum(r["outcome"] == "review" or bool(set(r.get("needs") or []) & {"printing", "finish", "edition", "product"})
                 for r in rows)
    secs = sorted(r["seconds"] for r in rows)
    pct = lambda k: round(100 * k / n, 1)  # noqa: E731
    return {"n": n, "automatic": pct(len(auto)), "correct": pct(ok), "incorrect": pct(bad), "incorrect_n": bad,
            "top1": pct(sum(bool(r.get("top1")) for r in rows)), "top3": pct(sum(bool(r.get("top3")) for r in rows)),
            "top5": pct(sum(bool(r.get("top5", r.get("top3"))) for r in rows)) if any("top5" in r for r in rows) else None,
            "unresolved": pct(n - len(auto)), "manual": pct(manual),
            "mean_s": round(sum(secs) / n, 2), "p95_s": round(secs[int(0.95 * (n - 1))], 2)}


def table(cols: dict, keys) -> str:
    head = "| Metric | " + " | ".join(cols) + " |\n|---|" + "---:|" * len(cols) + "\n"
    lab = {"n": "Cards", "automatic": "Automatic identification %", "correct": "Correct automatic %",
           "incorrect": "Incorrect automatic %", "incorrect_n": "Incorrect automatic (cards)", "top1": "Top-1 candidate %",
           "top3": "Top-3 candidate %", "top5": "Top-5 candidate %", "unresolved": "Unresolved %",
           "manual": "Manual intervention %", "mean_s": "Seconds per card (mean)", "p95_s": "Seconds per card (p95)"}
    return head + "".join(f"| {lab[k]} | " + " | ".join(str(c.get(k, "-") if c.get(k) is not None else "-") for c in cols.values()) + " |\n"
                          for k in keys)


def groups(rows, key):
    g = defaultdict(list)
    for r in rows:
        g[key(r)].append(r)
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--labels")
    ap.add_argument("--md")
    a = ap.parse_args()
    labels = a.labels.split(",") if a.labels else [Path(f).stem for f in a.files]
    data = {lab: json.loads(Path(f).read_text()) for lab, f in zip(labels, a.files)}
    out = []
    keys = ("n", "automatic", "correct", "incorrect", "incorrect_n", "top1", "top3", "top5", "unresolved", "manual", "mean_s", "p95_s")
    out.append(table({lab: metrics(d["rows"]) for lab, d in data.items()}, keys))
    for title, key in (("generation", lambda r: r.get("series") or "?"), ("layout", layout),
                       ("rarity", lambda r: r.get("rarity") or "unknown")):
        allk = sorted({k for d in data.values() for k in groups(d["rows"], key)}, key=str)
        out.append(f"\nBy {title} (correct % / incorrect cards / n):\n\n| {title} | " + " | ".join(labels) + " |\n|---|" + "---|" * len(labels))
        for k in allk:
            cells = []
            for d in data.values():
                m = metrics(groups(d["rows"], key).get(k, []))
                cells.append(f"{m['correct']} / {m['incorrect_n']} / {m['n']}" if m else "-")
            if title == "rarity" and all(c == "-" or int(c.split(" / ")[-1]) < 5 for c in cells):
                continue     # rarities with fewer than 5 cards are not shown
            out.append(f"| {k} | " + " | ".join(cells) + " |")
    text = "\n".join(out) + "\n"
    print(text)
    if a.md:
        Path(a.md).write_text(text)


if __name__ == "__main__":
    main()
