"""
Experiment report: summary statistics and a self-contained HTML page (M12 brief sections 11, 14).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.report --exp exp1 --eval ~/pcs-private/cardedge/evaluations/exp1 \
      --out ~/pcs-private/cardedge/evaluations/exp1/report

Writes summary.json (every number in the report) and report.html (charts embedded as PNG, a table
beside each chart). Uses actual results only. Synthetic examples only; real scans have their own
private report (replay.py).
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
from pathlib import Path

import numpy as np

from training.cardedge import metrics as MT
from training.cardedge.evaluate import METHODS, records

COL = {"A_v2": "#2a78d6", "B_net": "#eb6834", "C_refined": "#1baf7a", "D_combined": "#eda100"}
LABEL = {"A_v2": "A centering-v2", "B_net": "B CardEdge network", "C_refined": "C CardEdge refined", "D_combined": "D combined"}
BREAKDOWNS = ("family", "side", "difficulty", "illumination", "rotation_bin", "tilt_bin", "text_interference", "thickness")
PRIV = Path("~/pcs-private/cardedge").expanduser()


def load_eval(d: Path) -> dict:
    return {p.stem: [json.loads(l) for l in open(p)] for p in sorted(d.glob("*.jsonl"))}


def modern_front_tb(r, ax):
    return ax == "top_bottom" and r["side"] == "front" and r["family"] in ("modern_silver", "modern_yellow", "energy")


def failure_summary(rows: list[dict], method: str) -> dict:
    """Edge-level failure types for the CardEdge methods (inner line picks at mid-edge)."""
    from app.services.cardedge import strips as S
    out = {"decorative_or_band_taken_as_border": 0, "text_taken_as_border": 0, "borderless_measured": 0,
           "dark_edge_outer_error_gt_0.1mm_or_geometry_failed": 0, "edges_checked": 0, "dark_border_sides": 0}
    for r in rows:
        if r["family"] == "full_art":
            out["borderless_measured"] += sum(d[method]["status"] == "measured" for ax, d in r["axes"].items())
        if r["family"] == "dark_border":
            out["dark_border_sides"] += 1
            if r.get("geometry") != "ok":
                out["dark_edge_outer_error_gt_0.1mm_or_geometry_failed"] += 1
            else:
                errs = [abs(x["err10"]) for x in r.get("lines", []) if x["method"] == method and x["part"] == "outer"] + \
                       [abs(x["err90"]) for x in r.get("lines", []) if x["method"] == method and x["part"] == "outer"]
                if errs and max(errs) > 0.1:
                    out["dark_edge_outer_error_gt_0.1mm_or_geometry_failed"] += 1
        picks, truth = (r.get("edge_picks") or {}).get(method), r.get("edge_truth")
        if not picks or not truth:
            continue
        for side, v in picks.items():
            t = truth.get(side)
            if v is None or t is None:
                continue
            out["edges_checked"] += 1
            d = (v - t) * S.MM_PER_PX
            if d >= 0.3:
                out["decorative_or_band_taken_as_border"] += 1
            elif d <= -0.3:
                text = r.get("text", {})
                if text.get("copyright") and side == "bottom" or text.get("energy") and side == "top":
                    out["text_taken_as_border"] += 1
                else:
                    out.setdefault("inner_picked_too_shallow_other", 0)
                    out["inner_picked_too_shallow_other"] += 1
    return out


def summarize(ev: dict) -> dict:
    S = {"sets": {}}
    for name, rows in ev.items():
        s = {"sides": len(rows), "geometry_failed": sum(r.get("geometry") != "ok" for r in rows),
             "geometry_stages": {}, "methods": {}}
        for r in rows:
            if r.get("geometry") != "ok":
                s["geometry_stages"][str(r.get("geometry_stage"))] = s["geometry_stages"].get(str(r.get("geometry_stage")), 0) + 1
        for m in METHODS:
            rec = records(rows, m)
            d = MT.summarise(rec)
            d["coverage_curve"] = MT.coverage_curve(rec)
            d["modern_front_top_bottom"] = MT.summarise(records(rows, m, modern_front_tb))
            d["breakdowns"] = {b: MT.by(rec, b) for b in BREAKDOWNS}
            if m in ("B_net", "C_refined"):
                d["failures"] = failure_summary(rows, m)
                le = [x for r in rows for x in r.get("lines", []) if x["method"] == m]
                d["line_error_mm"] = {f"{part}": MT.stats([x["err10"] for x in le if x["part"] == part] +
                                                           [x["err90"] for x in le if x["part"] == part]) for part in ("outer", "inner")}
                d["line_error_mm_by_edge"] = {f"{part}/{e}": MT.stats([x["err10"] for x in le if x["part"] == part and x["edge"] == e] +
                                                                       [x["err90"] for x in le if x["part"] == part and x["edge"] == e])
                                              for part in ("outer", "inner") for e in ("left", "right", "top", "bottom")}
            if m == "D_combined":
                src = {}
                for r in rows:
                    for ax, dd in r["axes"].items():
                        src[str(dd[m].get("source"))] = src.get(str(dd[m].get("source")), 0) + 1
                d["sources"] = src
            s["methods"][m] = d
        tim = {}
        for k in ("render", "v2", "geometry_strips", "inference", "decode", "refine"):
            v = [r["timing"][k] for r in rows if k in r["timing"]]
            if v:
                tim[k] = {"mean_s": float(np.mean(v)), "p95_s": float(np.percentile(v, 95))}
        s["timing_per_side_one_thread"] = tim
        s["maxrss_mb_worker"] = float(max(r.get("maxrss_mb", 0) for r in rows))
        S["sets"][name] = s
    # refinement diagnostics
    return S


# ------------------------------------------------------------------ charts

def _fig():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "grid.color": "#e6e5e0", "grid.linewidth": 0.6, "axes.edgecolor": "#888", "lines.linewidth": 2})
    return plt


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    import matplotlib.pyplot as plt
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def training_charts(exp: str) -> dict:
    plt = _fig()
    hist = [json.loads(l) for l in open(PRIV / "experiments" / exp / "history.jsonl")]
    tr = [h for h in hist if h["type"] == "train"]
    va = [h for h in hist if h["type"] == "val"]
    out = {}
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.2))
    st = [h["step"] for h in tr]
    for k, c in (("loss", "#2a78d6"), ("cls", "#eb6834")):
        ax[0].plot(st, [h[k] for h in tr], color=c, label=f"train {k}")
    ax[0].plot([h["step"] for h in va], [h["loss"] for h in va], "o-", color="#1baf7a", label="validation loss", markersize=5)
    ax[0].set_yscale("log"); ax[0].set_xlabel("step"); ax[0].set_title("Loss"); ax[0].legend(frameon=False)
    for k, c in (("reg", "#2a78d6"), ("line", "#eb6834"), ("vis", "#1baf7a")):
        ax[1].plot(st, [h[k] for h in tr], color=c, label=k)
    ax[1].set_yscale("log"); ax[1].set_xlabel("step"); ax[1].set_title("Loss parts (train, 100-step means)"); ax[1].legend(frameon=False)
    out["loss"] = _png(fig)
    fig, ax = plt.subplots(1, 3, figsize=(12, 3))
    ax[0].plot(st, [h["lr"] for h in tr], color="#2a78d6"); ax[0].set_title("Learning rate"); ax[0].set_xlabel("step")
    vs = [h["step"] for h in va]
    ax[1].plot(vs, [h["error"].get("mae") for h in va], "o-", color="#2a78d6", label="MAE", markersize=5)
    ax[1].plot(vs, [h["error"].get("p95") for h in va], "o-", color="#eb6834", label="p95", markersize=5)
    ax[1].set_title("Validation centering error (points, network lines)"); ax[1].legend(frameon=False); ax[1].set_xlabel("step")
    ax[2].plot(vs, [100 * h["coverage"] for h in va], "o-", color="#1baf7a", label="coverage %", markersize=5)
    ax[2].plot(vs, [100 * (h["calibration_inside_95"] or 0) for h in va], "o-", color="#eda100", label="inside 95% interval %", markersize=5)
    ax[2].set_title("Validation coverage and calibration (T = 1)"); ax[2].legend(frameon=False); ax[2].set_xlabel("step")
    out["val"] = _png(fig)
    fig, ax = plt.subplots(1, 2, figsize=(10, 3))
    ax[0].plot(st, [h["strips_per_s"] for h in tr], color="#2a78d6"); ax[0].set_title("Training throughput (strips/s)"); ax[0].set_xlabel("step")
    ax[1].plot(st, [100 * h["data_wait_frac"] for h in tr], color="#eb6834", label="waiting for data %")
    ax[1].plot(st, [h["mem_free_pct"] for h in tr], color="#1baf7a", label="system memory free %")
    ax[1].plot(st, [10 * h.get("mps_driver_gb", 0) for h in tr], color="#eda100", label="MPS driver memory x10 GB")
    ax[1].set_title("Resources"); ax[1].legend(frameon=False); ax[1].set_xlabel("step")
    out["resources"] = _png(fig)
    out["summary"] = {"steps": tr[-1]["step"] if tr else 0, "seconds": (tr[-1]["t"] - tr[0]["t"]) if len(tr) > 1 else 0,
                      "mean_strips_per_s": float(np.mean([h["strips_per_s"] for h in tr])) if tr else 0,
                      "max_mps_driver_gb": float(max(h.get("mps_driver_gb", 0) for h in tr)) if tr else 0,
                      "min_mem_free_pct": int(min(h["mem_free_pct"] for h in tr)) if tr else 0,
                      "val": [{k: h[k] for k in ("step", "loss", "coverage", "calibration_inside_95", "temperature_fit")} |
                              {"mae": h["error"].get("mae"), "p95": h["error"].get("p95")} for h in va],
                      "stream": tr[-1].get("stream") if tr else None}
    return out


def eval_charts(ev: dict, S: dict) -> dict:
    plt = _fig()
    out = {}
    test = ev.get("test", [])
    if test:
        fig, ax = plt.subplots(1, 2, figsize=(11, 3.4))
        for m in METHODS:
            e = [abs(r["axes"][a][m]["err"]) for r in test for a in r["axes"] if r["axes"][a][m]["status"] == "measured"
                 and r["axes"][a][m].get("err") is not None and np.isfinite(r["axes"][a][m]["err"])]
            if e:
                x = np.sort(e)
                ax[0].plot(x, np.arange(1, len(x) + 1) / len(x), color=COL[m], label=LABEL[m])
            cc = S["sets"]["test"]["methods"][m]["coverage_curve"]
            ax[1].plot([c["coverage"] * 100 for c in cc if c["available"]], [c["p95"] for c in cc if c["available"]], "o-",
                       color=COL[m], label=LABEL[m], markersize=5)
        ax[0].set_xscale("log"); ax[0].set_xlabel("absolute centering error (points, log)"); ax[0].set_ylabel("share of measured axes")
        ax[0].set_title("Test: error distribution (measured axes)"); ax[0].legend(frameon=False)
        ax[1].set_xlabel("coverage of axes that should be measured (%)"); ax[1].set_ylabel("p95 error (points)")
        ax[1].set_title("Test: p95 error at equal coverage"); ax[1].legend(frameon=False)
        out["test_errors"] = _png(fig)
        # calibration: stated uncertainty vs actual error
        fig, ax = plt.subplots(1, 1, figsize=(5, 3.4))
        for m in METHODS:
            pts = [(r["axes"][a][m]["unc"], abs(r["axes"][a][m]["err"])) for r in test for a in r["axes"]
                   if r["axes"][a][m]["status"] == "measured" and r["axes"][a][m].get("err") is not None and np.isfinite(r["axes"][a][m]["err"])]
            if not pts:
                continue
            u, e = np.array(pts).T
            qs = np.quantile(u, np.linspace(0, 1, 7))
            xs, ys = [], []
            for lo, hi in zip(qs[:-1], qs[1:]):
                k = (u >= lo) & (u <= hi)
                if k.sum() > 5:
                    xs.append(u[k].mean()); ys.append(100 * (e[k] <= u[k]).mean())
            ax.plot(xs, ys, "o-", color=COL[m], label=LABEL[m], markersize=5)
        ax.axhspan(93, 99, color="#e6e5e0", zorder=0)
        ax.set_xlabel("stated 95% uncertainty (points, binned)"); ax.set_ylabel("errors inside (%)")
        ax.set_title("Test: uncertainty calibration (band 93 to 99%)"); ax.legend(frameon=False)
        out["calibration"] = _png(fig)
    return out


def _table(rows: list[list], head: list[str]) -> str:
    h = "".join(f"<th>{html.escape(str(x))}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{html.escape(str(x))}</td>" for x in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


def _f(x, p=3):
    return "-" if x is None else (f"{x:.{p}f}" if isinstance(x, float) else str(x))


def method_table(s: dict) -> str:
    rows = []
    for m in METHODS:
        d = s["methods"][m]
        e = d["error"]
        rows.append([LABEL[m], f"{100 * d['coverage']:.1f}%", _f(e.get("mae")), _f(e.get("rmse")), _f(e.get("median")), _f(e.get("p95")),
                     _f(e.get("max"), 2), d["confidently_wrong"], d["false_measurements"],
                     _f(100 * d["calibration_inside_95"], 1) if d["calibration_inside_95"] is not None else "-",
                     _f(d["worst_local_error"].get("p95")), _f((d.get("tilt_error_deg") or {}).get("p95"), 3),
                     f"{d['modern_front_top_bottom']['coverage'] * 100:.1f}%"])
    return _table(rows, ["method", "coverage", "MAE", "RMSE", "median", "p95", "max", "confidently wrong", "false measurements",
                         "inside 95% (%)", "worst-local p95", "tilt p95 (deg)", "modern front TB coverage"])


def breakdown_table(s: dict, key: str) -> str:
    groups = sorted({g for m in METHODS for g in s["methods"][m]["breakdowns"][key]})
    rows = []
    for g in groups:
        row = [g]
        for m in METHODS:
            d = s["methods"][m]["breakdowns"][key].get(g)
            row.append("-" if not d else f"{100 * d['coverage']:.0f}% / {_f(d['error'].get('mae'), 2)} / {_f(d['error'].get('p95'), 2)} / {d['confidently_wrong']}")
        rows.append(row)
    return _table(rows, [key] + [f"{LABEL[m]} (cov / MAE / p95 / conf-wrong)" for m in METHODS])


def visual_examples(ev: dict, onnx: str, T: float, out_dir: Path, n_each: int = 4) -> list[tuple[str, str]]:
    """Side-by-side panels: scan, truth, v2, CardEdge network, CardEdge refined; for chosen
    successes, failures and the worst predictions of the test set (regenerated exactly)."""
    import cv2
    from app.services import centering as C
    from app.services.cardedge import geom, lines as LN, strips as S
    from training.cardedge import dataset as DS, sample, synth
    from training.cardedge.evaluate import _net
    from training.cardedge.replay import v2_lines
    test = ev.get("test", [])
    def err(r, m):
        es = [abs(r["axes"][a][m]["err"]) for a in r["axes"] if r["axes"][a][m]["status"] == "measured" and r["axes"][a][m].get("err") is not None]
        return max(es) if es else None
    meas = [r for r in test if err(r, "C_refined") is not None]
    good = sorted([r for r in meas if r["family"] in ("modern_silver", "energy", "back", "gold_metallic")], key=lambda r: err(r, "C_refined"))[:n_each]
    worst = sorted(meas, key=lambda r: -err(r, "C_refined"))[:n_each]
    v2fail = [r for r in meas if r["axes"]["top_bottom"]["A_v2"]["status"] != "measured" and r["side"] == "front"][:n_each]
    panels = []
    for title, picks in (("Representative successes (C refined)", good), ("CardEdge measured where centering-v2 abstained", v2fail),
                         ("Worst CardEdge predictions (C refined)", worst)):
        for r in picks:
            split, idx, fam, force = DS.entry_args(r["set"], r["i"])
            s, page, truth = synth.make(split, idx, fam, **force)
            v2 = C.measure(page, synth.DPI, s["side"])
            g, frames = sample.geometry(page)
            x, _ = S.extract(page, frames)
            net = _net(onnx)
            net.setInput(x.astype(np.float32))
            o, n_, v = net.forward(["outer", "inner", "vis"])
            outs = {"outer": np.asarray(o), "inner": np.asarray(n_), "vis": np.asarray(v)}
            el = LN.edge_lines(outs, frames)
            rf = LN.refine(page, frames, el)
            mb, mc = LN.measure(el, frames, g["ppm"], T, strips=x), LN.measure(rf, frames, g["ppm"], T, strips=x)
            o_t, i_t = synth.lines_scan(truth)
            sets = [("scan", None, None), ("truth", {"outer": o_t, "inner": i_t}, (60, 200, 60)),
                    ("centering-v2", {k: {s2: (np.array(l[0]), np.array(l[1])) for s2, l in d.items()} for k, d in v2_lines(v2).items()}, (255, 160, 0)),
                    ("CardEdge network", mb["lines_scan"], (40, 100, 255)), ("CardEdge refined", mc["lines_scan"], (0, 0, 200))]
            # zoom on the bottom-left corner region where the bottom border and left border meet
            H, W = page.shape[:2]
            c = geom.corners(o_t)["bottom"][0]
            x0, y0 = int(max(0, c[0] - 60)), int(max(0, c[1] - 420))
            crop_w, crop_h = 560, 480
            tiles = []
            for name, lines, col in sets:
                im = page[y0:y0 + crop_h, x0:x0 + crop_w].copy()
                if lines:
                    for part in ("outer", "inner"):
                        for sd, ln in (lines.get(part) or {}).items():
                            if ln is None:
                                continue
                            p, d = np.array(ln[0], float), np.array(ln[1], float)
                            a, b = p - 3000 * d - [x0, y0], p + 3000 * d - [x0, y0]
                            cv2.line(im, (int(a[0] * 16), int(a[1] * 16)), (int(b[0] * 16), int(b[1] * 16)), col, 1, cv2.LINE_AA, shift=4)
                lab = np.full((24, im.shape[1], 3), 255, np.uint8)
                cv2.putText(lab, name, (4, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1, cv2.LINE_AA)
                tiles.append(np.vstack([lab, im]))
            strip = np.hstack([np.hstack([t, np.full((t.shape[0], 6, 3), 255, np.uint8)]) for t in tiles])
            cap = []
            for ax in geom.AXES:
                tt = truth["measure"]["axes"][ax]
                parts = [f"{ax}: true {tt.get('first_pct', float('nan')):.2f}"] if tt.get("status") == "ok" else [f"{ax}: {tt.get('status')}"]
                for m in ("A_v2", "B_net", "C_refined"):
                    d = r["axes"][ax][m]
                    parts.append(f"{m[0]} " + (f"{d['pred']:.2f}+-{d['unc']:.2f}" if d["status"] == "measured" else "abst"))
                cap.append(" | ".join(parts))
            fn = out_dir / f"example-{r['set']}-{r['i']}.png"
            cv2.imwrite(str(fn), strip)
            panels.append((title, f"{r['family']} (test #{r['i']}, rot {s['scan_rot_deg']:+.1f}, tilt {s['tilt_deg']:+.2f}): " + "; ".join(cap),
                           base64.b64encode(cv2.imencode('.jpg', strip, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()).decode()))
    return panels


def build_html(exp: str, S: dict, tc: dict, ec: dict, bench: dict, panels, extra: dict) -> str:
    css = """body{font-family:-apple-system,Helvetica,Arial,sans-serif;max-width:1240px;margin:24px auto;padding:0 16px;color:#222;line-height:1.45}
    h1{font-size:24px}h2{font-size:19px;margin-top:34px;border-bottom:1px solid #ddd;padding-bottom:4px}h3{font-size:15px}
    table{border-collapse:collapse;font-size:12px;margin:8px 0 16px}td,th{border:1px solid #ddd;padding:3px 7px;text-align:right}
    th{background:#f4f3ef}td:first-child,th:first-child{text-align:left}img{max-width:100%}.note{color:#555;font-size:13px}
    .kpi{display:inline-block;margin:6px 18px 6px 0}.kpi b{display:block;font-size:20px}"""
    h = [f"<html><head><meta charset='utf-8'><title>CardEdge {exp} report</title><style>{css}</style></head><body>"]
    h.append(f"<h1>CardEdge-M0, {html.escape(exp)}: training and synthetic evaluation</h1>")
    h.append("<p class='note'>Synthetic data only (procedural, generated from disjoint seeds and asset pools). Nothing here is evidence of accuracy on physical cards. "
             "Methods: A centering-v2 (unchanged), B CardEdge network lines, C B with full-resolution refinement, D combined rule. "
             "Headline numbers use every side of each set; sides whose geometry failed count as abstentions for B, C and D.</p>")
    ts = tc.get("summary", {})
    h.append("<div>" + "".join(f"<span class='kpi'><b>{v}</b>{k}</span>" for k, v in extra.get("kpis", {}).items()) + "</div>")
    h.append("<h2>Training</h2>")
    for k in ("loss", "val", "resources"):
        if k in tc:
            h.append(f"<img src='data:image/png;base64,{tc[k]}'>")
    h.append(_table([[v["step"], _f(v["loss"], 4), f"{100 * v['coverage']:.1f}%", _f(v["mae"]), _f(v["p95"]),
                      _f(100 * v["calibration_inside_95"], 1) if v["calibration_inside_95"] is not None else "-", _f(v["temperature_fit"], 2)]
                     for v in ts.get("val", [])], ["step", "val loss", "coverage", "MAE", "p95", "inside 95% at T=1 (%)", "T fit"]))
    h.append(f"<p class='note'>Training: {ts.get('steps')} steps in {ts.get('seconds', 0) / 3600:.2f} h, mean {ts.get('mean_strips_per_s', 0):.0f} strips/s, "
             f"MPS driver memory max {ts.get('max_mps_driver_gb', 0):.1f} GB, lowest system memory free {ts.get('min_mem_free_pct')}%. "
             f"Training stream: {json.dumps(ts.get('stream'))}.</p>")
    h.append("<h2>Synthetic test and stress sets</h2>")
    for name, s in S["sets"].items():
        h.append(f"<h3>{html.escape(name)}: {s['sides']} sides, geometry failed on {s['geometry_failed']} {json.dumps(s['geometry_stages'])}</h3>")
        h.append(method_table(s))
    for k in ("test_errors", "calibration"):
        if k in ec:
            h.append(f"<img src='data:image/png;base64,{ec[k]}'>")
    if "test" in S["sets"]:
        t = S["sets"]["test"]
        h.append("<h3>Equal-coverage comparison (test)</h3>")
        rows = []
        for i, c in enumerate(t["methods"]["A_v2"]["coverage_curve"]):
            row = [f"{100 * c['coverage']:.0f}%"]
            for m in METHODS:
                cc = t["methods"][m]["coverage_curve"][i]
                row.append(f"{_f(cc['mae'])} / {_f(cc['p95'])}" if cc["available"] else "not reached")
            rows.append(row)
        h.append(_table(rows, ["coverage"] + [f"{LABEL[m]} MAE / p95" for m in METHODS]))
        h.append("<h3>Breakdowns (test)</h3>")
        for b in BREAKDOWNS:
            h.append(breakdown_table(t, b))
        h.append("<h3>Failure summaries (test; inner line at mid-edge against truth)</h3>")
        h.append(_table([[LABEL[m]] + [str(v) for v in t["methods"][m]["failures"].values()] for m in ("B_net", "C_refined")],
                        ["method"] + list(t["methods"]["B_net"]["failures"].keys())))
        h.append("<h3>Line position error, mm (test, at 10% and 90% of each edge)</h3>")
        h.append(_table([[LABEL[m], part] + [_f(t["methods"][m]["line_error_mm"][part].get(k), 4) for k in ("mae", "median", "p95", "max")]
                         for m in ("B_net", "C_refined") for part in ("outer", "inner")], ["method", "line", "MAE", "median", "p95", "max"]))
        h.append("<h3>Timing per side (one CPU thread per worker)</h3>")
        h.append(_table([[k, _f(v["mean_s"], 3), _f(v["p95_s"], 3)] for k, v in t["timing_per_side_one_thread"].items()], ["stage", "mean s", "p95 s"]))
    if bench:
        h.append("<h2>Hardware (Experiment 0 benchmark)</h2>")
        h.append(_table([[g["workers"], g["sides_per_s"], g["strips_per_s"]] for g in bench.get("generation", [])], ["generation workers", "sides/s", "strips/s"]))
        h.append(_table([[t["device"], t["batch"], t["strips_per_s"], t.get("mps_driver_gb", "-")] for t in bench.get("train", [])],
                        ["device", "batch", "training strips/s", "MPS driver GB"]))
        h.append(_table([[i["device"], i["per_card_s"]] for i in bench.get("inference", [])] +
                        [["OpenCV DNN (ONNX)", extra.get("opencv_per_card_s", "-")]], ["inference", "s per card (8 strips)"]))
    if panels:
        h.append("<h2>Visual comparisons (synthetic test; bottom-left border region)</h2>")
        h.append("<p class='note'>Green: truth. Orange: centering-v2. Blue: CardEdge network. Dark red: CardEdge refined. Each panel: scan, truth, v2, network, refined.</p>")
        cur = None
        for title, cap, b64 in panels:
            if title != cur:
                h.append(f"<h3>{html.escape(title)}</h3>")
                cur = title
            h.append(f"<p class='note'>{html.escape(cap)}</p><img src='data:image/jpeg;base64,{b64}'>")
    h.append("</body></html>")
    return "\n".join(h)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", required=True)
    ap.add_argument("--eval", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--onnx", default=None)
    ap.add_argument("--temperature", type=float, default=1.0)
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    ev = load_eval(Path(a.eval).expanduser())
    S = summarize(ev)
    tc = training_charts(a.exp)
    S["training"] = tc.get("summary")
    (out / "summary.json").write_text(json.dumps(S, indent=1, default=float))
    ec = eval_charts(ev, S)
    bp = PRIV / "diagnostics" / "bench.json"
    bench = json.loads(bp.read_text()) if bp.exists() else {}
    extra = json.loads((out / "extra.json").read_text()) if (out / "extra.json").exists() else {}
    panels = visual_examples(ev, a.onnx, a.temperature, out) if a.onnx else []
    (out / "report.html").write_text(build_html(a.exp, S, tc, ec, bench, panels, extra))
    print("wrote", out / "report.html")


if __name__ == "__main__":
    main()
