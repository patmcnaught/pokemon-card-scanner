"""
Experiment 2 report: tables, figures and a private HTML page (real scans stay private).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.report2 --eval DIR --real DIR --methods M0,M1,... \
      --best NAME --runs exp2-screen,exp2-full,... --out ~/pcs-private/cardedge/exp2/reports/final

Hybrids: "D:<best>" (CardEdge first, centering-v2 fallback) and "E:<best>" (conservative combined),
computed from the same per-axis records. Real-scan statistics resample physical cards (22 cards).
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from training.cardedge import analysis2 as AN

EXP2 = Path("~/pcs-private/cardedge/exp2").expanduser()
COLORS = {"A_v2": "#e08a00", "M0": "#7a7a7a", "M1": "#1f77b4", "M2": "#2ca02c", "M3": "#9467bd", "M4": "#8c564b", "M5": "#17becf",
          "F1": "#000080", "F4": "#c71585", "S1": "#6b8e23"}


def col(m: str) -> str:
    if m.startswith("D:"):
        return "#ff7f0e"
    if m.startswith("E:"):
        return "#d62728"
    return COLORS.get(m, "#333333")


# ------------------------------------------------------------------ synthetic

def synthetic(eval_dir: Path, methods: list[str]) -> dict:
    out = {}
    for f in sorted(eval_dir.glob("*.jsonl")):
        rows = AN.load_rows(f)
        name = f.stem
        meths = [m for m in methods if m.startswith(("D:", "E:")) or m in rows[0]["axes"]["left_right"]["methods"]]
        s = {}
        for m in meths:
            rec = AN.records(rows, m)
            s[m] = {"summary": AN.summary(rec), "curve": AN.coverage_curve(rec), "calibration": AN.calibration_curve(rec)}
            if not m.startswith(("D:", "E:")) and m != "A_v2":
                s[m]["lines"] = AN.line_errors(rows, m)
                s[m]["timing"] = AN.timing(rows, m)
            if name in ("test2", "sel2"):
                for key in ("family", "border_kind", "border_mat", "banner", "side"):
                    s[m][f"by_{key}"] = AN.by(rec, key)
        out[name] = {"n_sides": len(rows), "methods": s, "geometry_failed": sum(r["geometry"] != "ok" for r in rows)}
    return out


# ------------------------------------------------------------------ real

def real(real_doc: dict, methods: list[str], best: str, seed: str | None = None) -> dict:
    """Real development tables. seed: a second, independently trained model of the same configuration;
    adds the policy "conservative+seed", where a side counts as outside the validated distribution
    (hybrid.combine ood=True) when the two seeds do not agree on that axis."""
    from app.services.cardedge.hybrid import combine
    res = {"v2": real_doc["v2_baseline"], "methods": {}, "paired": {}, "hybrid": {}, "inflation": {}}
    tabs = {"A_v2": AN.real_card_table(real_doc, "A_v2")}
    for m in methods:
        if m in real_doc["models"]:
            res["methods"][m] = {**real_doc["models"][m]["metrics"], "halves": AN.real_halves(real_doc, m),
                                 "net_seconds_per_side": real_doc["models"][m]["net_seconds_per_side"]}
            tabs[m] = AN.real_card_table(real_doc, m)
            res["inflation"][m] = AN.real_interval_inflation(real_doc, m)
    for m in tabs:
        if m != "A_v2":
            res["paired"][f"{m} - A_v2"] = AN.bootstrap_diff(tabs[m], tabs["A_v2"])
            if "M0" in tabs and m != "M0":
                res["paired"][f"{m} - M0"] = AN.bootstrap_diff(tabs[m], tabs["M0"])
    # hybrids on the real sides (the 3 sides without geometry: v2 alone)
    if best in real_doc["models"]:
        sides = real_doc["sides"]
        dec = real_doc["models"][best]["decoded"]
        keyed = {(s["set"], s["id"], s["side"]): d for s, d in zip(sides, dec)}
        keyed_seed = ({(s["set"], s["id"], s["side"]): d for s, d in zip(sides, real_doc["models"][seed]["decoded"])}
                      if seed and seed in real_doc["models"] else None)
        if keyed_seed is not None:
            res["seed_agreement"] = {"pair": f"{best} / {seed}", "counts": AN.seed_agreement_real(real_doc, best, seed)}
        v2_person = sum(any(v2[ax]["status"] != "measured" for ax in ("left_right", "top_bottom")) for v2 in real_doc["v2"].values())
        res["workflow"] = {"sides": len(real_doc["v2"]), "v2_alone_sides_needing_a_person": v2_person}
        none = {"status": "abstained", "why": "geometry failed"}
        pols = ("fallback", "conservative") + (("conservative+seed",) if keyed_seed is not None else ())
        for pol in pols:
            c = Counter()
            groups = Counter()
            person = 0
            for key, v2 in real_doc["v2"].items():
                st, cid, side = key.split("|")
                d = keyed.get((st, cid, side))
                ds = keyed_seed.get((st, cid, side)) if keyed_seed is not None else None
                need = False
                for ax in ("left_right", "top_bottom"):
                    ce = d["axes"][ax] if d else none
                    ood = pol == "conservative+seed" and AN._agree(ce, ds["axes"][ax] if ds else none) != "agree"
                    r = combine(v2[ax], ce, policy=pol.split("+")[0], ood=ood)
                    need |= r["status"] != "measured"
                    c[r["status"]] += 1
                    c[f"source: {r['source']}"] += 1
                    if r["status"] == "measured":
                        groups[f"{side} {ax}"] += 1
                    if v2[ax]["status"] == "measured" and r["status"] != "measured":
                        c["v2 measurements moved to review"] += 1
                    if v2[ax]["status"] != "measured" and r["status"] == "measured":
                        c["added beyond v2"] += 1
                    if r["source"] == "disagree":
                        c["possible error flagged"] += 1
                person += need
            res["hybrid"][pol] = {"counts": dict(c), "groups": dict(groups), "sides_needing_a_person": person}
    return res


# ------------------------------------------------------------------ figures

def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def fig_learning(runs: list[str], out: Path) -> str | None:
    plt = _plt()
    fig, ax = plt.subplots(1, 3, figsize=(17, 4.6))
    any_ = False
    for run in runs:
        h = EXP2 / "experiments" / run / "history.jsonl"
        if not h.exists():
            continue
        rows = [json.loads(l) for l in h.read_text().splitlines()]
        for m in sorted({r["model"] for r in rows}):
            tr = [r for r in rows if r["type"] == "train" and r["model"] == m]
            va = [r for r in rows if r["type"] == "val" and r["model"] == m]
            lab = f"{run.replace('exp2-', '')}/{m}"
            c = col(m)
            ls = "-" if "full" in run else ":" if "seed" in run else "--"
            ax[0].plot([r["step"] for r in tr], [r.get("loss") for r in tr], ls, color=c, lw=0.8, label=lab)
            ax[0].plot([r["step"] for r in va], [r["loss"] for r in va], "o", color=c, ms=3)
            ax[1].plot([r["step"] for r in va], [r["coverage"] for r in va], ls + "o" if ls != ":" else ":o", color=c, ms=3, label=lab)
            ax[2].plot([r["step"] for r in va], [(r.get("real") or {}).get("axes_total") for r in va], ls + "o" if ls != ":" else ":o",
                       color=c, ms=3, label=lab)
            any_ = True
    if not any_:
        plt.close(fig)
        return None
    ax[0].set_ylim(2.5, 4.0); ax[0].set_title("Training loss (lines) and val2 loss (dots)"); ax[0].set_xlabel("step")
    ax[1].set_title("val2 coverage (synthetic)"); ax[1].set_xlabel("step")
    ax[2].set_title("Real development axes measured (of 176)"); ax[2].set_xlabel("step")
    tr = ax[2].get_yaxis_transform()
    ax[2].axhline(134, color=COLORS["A_v2"], lw=1, ls="--"); ax[2].text(0.02, 137, "centering-v2: 134", color=COLORS["A_v2"], fontsize=8, transform=tr)
    ax[2].axhline(45, color=COLORS["M0"], lw=1, ls="--"); ax[2].text(0.02, 48, "CardEdge-M0: 45", color=COLORS["M0"], fontsize=8, transform=tr)
    ax[2].set_ylim(0, 180)
    for a in ax:
        a.grid(alpha=0.3)
    ax[1].legend(fontsize=6, ncol=2)
    fig.tight_layout()
    p = out / "fig_learning.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    return p.name


def fig_curves(syn: dict, set_name: str, methods: list[str], out: Path) -> str | None:
    if set_name not in syn:
        return None
    plt = _plt()
    fig, ax = plt.subplots(1, 3, figsize=(17, 4.6))
    for m in methods:
        d = syn[set_name]["methods"].get(m)
        if not d:
            continue
        cv = [c for c in d["curve"] if c["available"]]
        ax[0].plot([c["coverage"] for c in cv], [c["mae"] for c in cv], "o-", color=col(m), label=m, ms=3)
        ax[1].plot([c["coverage"] for c in cv], [c["p95"] for c in cv], "o-", color=col(m), label=m, ms=3)
        cal = [c for c in d["calibration"] if c["observed"] is not None]
        ax[2].plot([c["nominal"] for c in cal], [c["observed"] for c in cal], "o-", color=col(m), label=m, ms=3)
    ax[0].set_title(f"{set_name}: MAE at equal coverage (points)"); ax[0].set_xlabel("coverage of axes that should be measured")
    ax[1].set_title(f"{set_name}: p95 at equal coverage (points)"); ax[1].set_xlabel("coverage"); ax[1].set_yscale("log")
    ax[2].plot([0, 1], [0, 1], color="grey", lw=0.6)
    ax[2].set_title("Interval calibration: observed vs nominal"); ax[2].set_xlabel("nominal share inside s x interval")
    for a in ax:
        a.grid(alpha=0.3)
        a.legend(fontsize=7)
    fig.tight_layout()
    p = out / f"fig_curves_{set_name}.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    return p.name


def overlays(real_doc: dict, methods: list[str], best: str, out: Path, limit: int = 24) -> str | None:
    """Private real-scan overlays: original, centering-v2, M0, best, hybrid (conservative).
    Thin lines only over each edge's 10 to 90% span (corners unobstructed); values and abstention
    reasons under each panel."""
    import cv2
    from app.services.cardedge.hybrid import combine
    from training.cardedge.replay import v2_lines
    replay = Path("~/pcs-private/cardedge/replay").expanduser()
    sides = real_doc["sides"]
    rows_v2 = {}
    for name in {s["set"] for s in sides}:
        for l in (replay / name / "results.jsonl").read_text().splitlines():
            r = json.loads(l)
            rows_v2[(name, r["id"], r["side"])] = r
    sets = {name: {c["id"]: c for c in json.loads((replay / name / "set.json").read_text())["cards"]} for name in {s["set"] for s in sides}}
    dec = {m: real_doc["models"][m]["decoded"] for m in ("M0", best) if m in real_doc["models"]}
    # priority: disagreements and axes only the best candidate measured first, then fronts, then backs
    def prio(i):
        s = sides[i]
        v2 = real_doc["v2"][f"{s['set']}|{s['id']}|{s['side']}"]
        b = dec[best][i]["axes"]
        score = 0
        for ax in ("left_right", "top_bottom"):
            if b[ax]["status"] == "measured" and v2[ax]["status"] == "measured" and abs(b[ax]["first_pct"] - v2[ax]["first_pct"]) > 1:
                score -= 10
            if b[ax]["status"] == "measured" and v2[ax]["status"] != "measured":
                score -= 5
        return score + (0 if s["side"] == "front" else 1) + (0 if s["set"].endswith("141349") else 0.5)
    order = sorted(range(len(sides)), key=prio)[:limit]

    def draw(img, lines, colr, sc, thick=1):
        for part in ("outer", "inner"):
            for sd, ln in (lines.get(part) or {}).items():
                if ln is None:
                    continue
                p, d = np.array(ln[0], float), np.array(ln[1], float)
                d = d / np.linalg.norm(d)
                # the measured span only: 10% to 90% of the card edge through the image
                H, W = img.shape[0] / sc, img.shape[1] / sc
                t = np.array([-5000.0, 5000.0])
                pts = p[None] + t[:, None] * d[None]
                if sd in ("left", "right"):
                    ys = np.array([0.1 * H, 0.9 * H]); tt = (ys - p[1]) / d[1]
                else:
                    xs = np.array([0.1 * W, 0.9 * W]); tt = (xs - p[0]) / d[0]
                pts = p[None] + tt[:, None] * d[None]
                a, b = (pts[0] * sc).astype(int), (pts[1] * sc).astype(int)
                cv2.line(img, tuple(a), tuple(b), colr, thick, cv2.LINE_AA)

    tiles = []
    for i in order:
        s = sides[i]
        card = sets[s["set"]][s["id"]]
        img = cv2.imread(card[s["side"]])
        sc = 360 / img.shape[0]
        base = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
        v2r = rows_v2[(s["set"], s["id"], s["side"])]
        v2ax = real_doc["v2"][f"{s['set']}|{s['id']}|{s['side']}"]
        panels, texts = [], []
        for lab in ("original", "centering-v2", "CardEdge-M0", f"{best}", f"hybrid E ({best})"):
            p = base.copy()
            txt = [lab]
            if lab == "centering-v2":
                draw(p, v2_lines(v2r["v2"]), (0, 140, 255), sc)
                axes = v2ax
            elif lab == "CardEdge-M0" and "M0" in dec:
                draw(p, dec["M0"][i]["lines"], (255, 255, 0), sc)
                axes = dec["M0"][i]["axes"]
            elif lab == best:
                draw(p, dec[best][i]["lines"], (0, 0, 255), sc)
                axes = dec[best][i]["axes"]
            elif lab.startswith("hybrid"):
                axes = {ax: combine(v2ax[ax], dec[best][i]["axes"][ax]) for ax in ("left_right", "top_bottom")}
                draw(p, dec[best][i]["lines"], (0, 0, 255), sc)
                draw(p, v2_lines(v2r["v2"]), (0, 140, 255), sc)
            else:
                axes = None
            if axes:
                for ax in ("left_right", "top_bottom"):
                    a = axes[ax]
                    if a["status"] == "measured":
                        txt.append(f"{'LR' if ax == 'left_right' else 'TB'} {a['first_pct']:.1f} +-{a['unc']:.1f}" + (f" [{a['source']}]" if "source" in a else ""))
                    else:
                        txt.append(f"{'LR' if ax == 'left_right' else 'TB'} {a['status']}: {str(a.get('why') or a.get('reason'))[:34]}")
            pad = np.full((62, p.shape[1], 3), 255, np.uint8)
            for k, t in enumerate(txt):
                cv2.putText(pad, t[:44], (2, 13 + 16 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.34, (0, 0, 0), 1, cv2.LINE_AA)
            panels.append(np.vstack([p, pad]))
        head = np.full((18, sum(x.shape[1] for x in panels), 3), 235, np.uint8)
        cv2.putText(head, f"{s['name']} {s['side']} ({s['set']})", (3, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1, cv2.LINE_AA)
        tiles.append(np.vstack([head, np.hstack(panels)]))
    w = max(t.shape[1] for t in tiles)
    tiles = [np.hstack([t, np.full((t.shape[0], w - t.shape[1], 3), 255, np.uint8)]) for t in tiles]
    legend = np.full((26, w, 3), 255, np.uint8)
    cv2.putText(legend, "orange: centering-v2 | cyan: CardEdge-M0 | red: best candidate | lines drawn over 10-90% of each edge | no line is ground truth",
                (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    p = out / "real_overlays.jpg"
    cv2.imwrite(str(p), np.vstack([legend] + tiles), [cv2.IMWRITE_JPEG_QUALITY, 88])
    return p.name


# ------------------------------------------------------------------ HTML

def _fmt(v, nd=3):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return html.escape(str(v))


def table(headers, rows) -> str:
    h = "".join(f"<th>{html.escape(x)}</th>" for x in headers)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


def synth_rows(syn: dict, set_name: str, methods: list[str]) -> list:
    rows = []
    for m in methods:
        d = syn.get(set_name, {}).get("methods", {}).get(m)
        if not d:
            continue
        s = d["summary"]
        e = s["error"]
        rows.append([m, f"{s['coverage']:.1%} ({s['measured']}/{s['expected_measure']})", _fmt(e.get("mae")), _fmt(e.get("median")),
                     _fmt(e.get("rmse")), _fmt(e.get("p95")), _fmt(e.get("p99")), _fmt(e.get("max"), 2), s["confidently_wrong"],
                     f"{s['false_measurements']}/{s['expected_abstain']}", _fmt(s["calibration_inside_95"]), s.get("review", 0)])
    return rows


SYN_HEAD = ["method", "coverage", "MAE", "median", "RMSE", "p95", "p99", "max", "conf. wrong", "false meas.", "inside 95%", "review"]


def build_html(out: Path, syn: dict, rl: dict, rl10: dict | None, methods: list[str], best: str, figs: dict, extra: dict) -> None:
    parts = [f"<h1>CardEdge Experiment 2: comparison report (private)</h1><p>{html.escape(extra.get('note', ''))}</p>"]
    if figs.get("learning"):
        parts.append(f"<h2>Learning curves</h2><img src='{figs['learning']}'>")
    parts.append("<h2>Real development scans (22 cards scanned twice; development data, no ground truth)</h2>")
    rows = [["centering-v2", rl["v2"]["axes_per_set"], rl["v2"]["groups"], "-", "-", "-", "-"]]
    for m, v in rl["methods"].items():
        rows.append([m, v["axes_per_set"], v["groups"], f"{v['repeat_within_unc']}/{v['repeat_pairs']}",
                     f"{v['v2_within_1pt']}/{v['both_with_v2']} (>2: {v['v2_over_2pt']})", v["only_cardedge"], v["halves"]])
    parts.append(table(["method", "axes per batch (of 88)", "groups (of 44)", "repeatable", "v2 agreement <=1 pt", "only CardEdge",
                        "odd/even cards"], rows))
    parts.append(table(["paired difference (cards resampled)", "axes", "95% interval"],
                       [[k, _fmt(v["diff"], 0), f"{v['ci95'][0]:.0f} to {v['ci95'][1]:.0f}"] for k, v in rl["paired"].items()]))
    if rl.get("hybrid"):
        parts.append(f"<h3>Hybrids with {html.escape(best)} on real scans (176 axes)</h3>")
        wf = rl.get("workflow", {})
        parts.append(f"<p>Sides needing a person (any axis not measured), of {wf.get('sides')}: centering-v2 alone "
                     f"{wf.get('v2_alone_sides_needing_a_person')}; " +
                     "; ".join(f"{p} {v['sides_needing_a_person']}" for p, v in rl["hybrid"].items()) + "</p>")
        parts.append(table(["policy", "counts", "measured by group"],
                           [[p, v["counts"], v["groups"]] for p, v in rl["hybrid"].items()]))
    if rl.get("seed_agreement"):
        parts.append(f"<h3>Independent seeds on real scans ({html.escape(rl['seed_agreement']['pair'])}; a signal, not accuracy)</h3>")
        parts.append(table(["outcome", "axes"], [[k, v] for k, v in sorted(rl["seed_agreement"]["counts"].items())]))
    if extra.get("seed_synth"):
        parts.append("<h3>Independent seeds on synthetic test2 (axes that should be measured; error of the first model by agreement)</h3>")
        ss = extra["seed_synth"]
        parts.append(table(["outcome", "axes", "MAE", "p95", "max"],
                           [[k, n, _fmt(ss["error_of_first"].get(k, {}).get("mae")), _fmt(ss["error_of_first"].get(k, {}).get("p95")),
                             _fmt(ss["error_of_first"].get(k, {}).get("max"), 2)] for k, n in sorted(ss["counts"].items())]))
    if rl.get("inflation"):
        parts.append("<h3>How far stated intervals must grow on real scans (k95: the factor that puts 95% of pairs inside; "
                     "lower bounds, not accuracy)</h3>")
        parts.append(table(["method", "repeat pairs", "repeat k95", "repeat inside at k=1", "v2 pairs", "v2 k95", "v2 inside at k=1"],
                           [[m, v["repeat_pairs"], _fmt(v["repeat_k95"], 2), _fmt(v["repeat_share_inside"], 3), v["v2_pairs"],
                             _fmt(v["v2_k95"], 2), _fmt(v["v2_share_inside"], 3)] for m, v in rl["inflation"].items()]))
    if rl10:
        parts.append("<h3>M10 cards (historical regression evidence only)</h3>")
        parts.append(table(["method", "axes (of 64)", "groups", "v2 agreement <=1 pt"],
                           [["centering-v2", rl10["v2"]["axes_per_set"], rl10["v2"]["groups"], "-"]] +
                           [[m, v["axes_total"], v["groups"], f"{v['v2_within_1pt']}/{v['both_with_v2']}"] for m, v in rl10["methods"].items()]))
    if figs.get("overlays"):
        parts.append(f"<h3>Real scan overlays</h3><img src='{figs['overlays']}' style='max-width:100%'>")
    for set_name in sorted(syn, key=lambda n: (not n.startswith("test"), n)):
        parts.append(f"<h2>Synthetic: {html.escape(set_name)} ({syn[set_name]['n_sides']} sides, geometry failed on {syn[set_name]['geometry_failed']})</h2>")
        parts.append(table(SYN_HEAD, synth_rows(syn, set_name, methods)))
        if figs.get(f"curves_{set_name}"):
            parts.append(f"<img src='{figs['curves_' + set_name]}'>")
    for k, v in extra.get("images", {}).items():
        parts.append(f"<h2>{html.escape(k)}</h2><img src='{v}' style='max-width:100%'>")
    css = ("body{font-family:-apple-system,Helvetica,sans-serif;margin:24px;max-width:1500px;color:#222}"
           "table{border-collapse:collapse;margin:8px 0 18px;font-size:12px}td,th{border:1px solid #ccc;padding:3px 6px;text-align:left}"
           "th{background:#f2f2f2}img{max-width:100%;border:1px solid #ddd;margin:6px 0}h2{margin-top:30px}")
    (out / "report.html").write_text(f"<!doctype html><meta charset='utf-8'><title>CardEdge Experiment 2</title><style>{css}</style>" + "".join(parts))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval", required=True)
    ap.add_argument("--real", required=True)
    ap.add_argument("--methods", required=True)
    ap.add_argument("--best", required=True)
    ap.add_argument("--runs", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", default=None, help="second seed of the best configuration (seed agreement, seed-flagged hybrid)")
    ap.add_argument("--images", default="", help="extra figures: 'Title=path;Title=path' (copied next to the report)")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    methods = a.methods.split(",")
    allm = ["A_v2"] + methods + [f"D:{a.best}", f"E:{a.best}"]
    syn = synthetic(Path(a.eval).expanduser(), allm)
    real_doc = json.loads((Path(a.real).expanduser() / "real_dev.json").read_text())
    rl = real(real_doc, methods, a.best, a.seed)
    m10p = Path(a.real).expanduser() / "real_m10.json"
    rl10 = real(json.loads(m10p.read_text()), methods, a.best) if m10p.exists() else None
    figs = {"learning": fig_learning([r for r in a.runs.split(",") if r], out)}
    for sname in ("test2", "ood2", "test", "sel2"):
        figs[f"curves_{sname}"] = fig_curves(syn, sname, allm, out)
    figs["overlays"] = overlays(real_doc, methods, a.best, out)
    summ = {"synthetic": {k: {"n_sides": v["n_sides"], "geometry_failed": v["geometry_failed"],
                              "methods": {m: {kk: vv for kk, vv in d.items() if kk not in ("calibration",)} for m, d in v["methods"].items()}}
                          for k, v in syn.items()}, "real": rl, "m10": rl10}
    (out / "summary.json").write_text(json.dumps(summ, indent=1, default=float))
    extra = {"note": f"Private. Experiment 1 versus Experiment 2: M0 is Experiment 1's model (generator v1); {a.best} is the selected "
                     f"Experiment 2 model" + (f" and {a.seed} its independent-seed replicate" if a.seed else "") +
                     ". Real scans are development data; nothing here is ground truth for physical cards.", "images": {}}
    t2 = Path(a.eval).expanduser() / "test2.jsonl"
    if a.seed and t2.exists():
        extra["seed_synth"] = AN.seed_agreement_synth(AN.load_rows(t2), a.best, a.seed)
        summ["seed_synth"] = extra["seed_synth"]
        (out / "summary.json").write_text(json.dumps(summ, indent=1, default=float))
    for item in [x for x in a.images.split(";") if x.strip()]:
        title, src = item.split("=", 1)
        src = Path(src).expanduser()
        if src.exists():
            if src.parent.resolve() != out.resolve():
                shutil.copy(src, out / src.name)
            extra["images"][title] = src.name
    build_html(out, syn, rl, rl10, allm, a.best, figs, extra)
    print("report:", out / "report.html")


if __name__ == "__main__":
    main()
