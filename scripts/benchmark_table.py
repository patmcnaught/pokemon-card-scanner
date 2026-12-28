#!/usr/bin/env python3
"""Markdown table from benchmark_v2 result files (for BENCHMARK_RESULTS.md)."""
import json
import sys
from pathlib import Path

HEAD = ("| Run | Split / variant | n | Correct auto | Wrong auto | Review | Precision (95% CI) | Wrong rate (95% CI) | "
        "Top-3 recall | Printing determined | Mean / P95 s | CPU s | Peak RSS MB | Refs fetched |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def row(f: Path) -> str:
    s = json.loads(f.read_text())["summary"]
    ci = lambda c: f"[{100*c[0]:.1f}, {100*c[1]:.1f}]" if c else "-"
    prec = f"{100*s['precision']:.2f}% {ci(s['precision_ci'])}" if s["precision"] is not None else "-"
    return (f"| {s['config']} | {s['split']} / {s['variant']} | {s['n']} | {s['correct']} ({100*s['correct_rate']:.1f}%) | "
            f"{s['false_positive']} | {s['review']} ({100*s['review_rate']:.1f}%) | {prec} | "
            f"{100*s['fp_rate']:.2f}% {ci(s['fp_rate_ci'])} | {100*s['top3_recall']:.1f}% | "
            f"{s['exact_printing_known']} of {s['correct']} | {s['mean_s']} / {s['p95_s']} | {s.get('cpu_seconds', '-')} | "
            f"{s.get('peak_rss_mb', '-')} | {s.get('references_downloaded', '-')} |")


if __name__ == "__main__":
    print(HEAD)
    for f in sys.argv[1:]:
        print(row(Path(f)))
