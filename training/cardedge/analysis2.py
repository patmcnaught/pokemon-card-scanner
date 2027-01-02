"""
Experiment 2 analysis: metrics, hybrids, selection gates and real-scan statistics from the records
written by evaluate2.py (CARDEDGE_EXPERIMENT_2.md sections 6 to 8).

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.analysis2 select --eval DIR --names M0,M1,... [--real DIR]

Definitions (as Experiment 1): coverage = measured / axes that should be measured; confidently
wrong = |error| > stated 95% half-width + 0.5 points, plus every false measurement (a measurement
where the truth says abstain); calibration = share of errors inside the stated 95% interval.
Hybrids use app/services/cardedge/hybrid.py on the same per-axis records: "review" counts as not
measured for coverage (a person decides), and is reported separately.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

CW_MARGIN = 0.5


def load_rows(path) -> list[dict]:
    return [json.loads(l) for l in Path(path).expanduser().read_text().splitlines() if l.strip()]


def method_axis(ax: dict, method: str) -> dict:
    """The per-axis result of a method, with hybrids "D:<cand>" (fallback) and "E:<cand>"
    (conservative) computed from centering-v2 and the candidate."""
    from app.services.cardedge.hybrid import combine
    if method.startswith(("D:", "E:")):
        pol, cand = method.split(":", 1)
        a, c = ax["methods"]["A_v2"], ax["methods"][cand]
        r = combine(a, c, policy="fallback" if pol == "D" else "conservative")
        if r["status"] == "measured":
            src = a if r["source"].endswith("v2") or r["source"] in ("v2 only", "v2 fallback") else c
            out = {"status": "measured", "first_pct": r["first_pct"], "unc": r["unc"], "source": r["source"]}
            if "err" in src:
                out["err"] = src["err"]
            if "worst_err" in src:
                out["worst_err"] = src["worst_err"]
            return out
        return {"status": r["status"], "why": r["reason"], "source": r["source"]}
    return ax["methods"][method]


def records(rows: list[dict], method: str) -> list[dict]:
    out = []
    for r in rows:
        for axn, ax in r["axes"].items():
            p = method_axis(ax, method)
            rec = {"expected": ax["expected"], "status": p["status"], "err": p.get("err"), "unc": p.get("unc"),
                   "worst_err": p.get("worst_err"), "why": p.get("why"), "source": p.get("source"), "axis": axn,
                   **{k: r.get(k) for k in ("family", "side", "stress", "border_kind", "border_mat", "banner", "negative",
                                            "border_class", "tilt_bin", "difficulty", "set")}}
            if rec["status"] == "measured" and rec["err"] is not None and not (isinstance(rec["err"], float) and math.isnan(rec["err"])):
                tp = r.get("tilt", {}).get(method)
                if tp is not None:
                    rec["tilt_err"] = tp
            out.append(rec)
    return out


def err_stats(x) -> dict:
    x = np.abs(np.asarray([v for v in x if v is not None and np.isfinite(v)], float))
    if not len(x):
        return {"n": 0}
    return {"n": int(len(x)), "mae": float(x.mean()), "median": float(np.median(x)), "rmse": float(np.sqrt((x ** 2).mean())),
            "p95": float(np.percentile(x, 95)), "p99": float(np.percentile(x, 99)), "max": float(x.max())}


def summary(recs: list[dict]) -> dict:
    meas_exp = [r for r in recs if r["expected"] == "measure"]
    abst_exp = [r for r in recs if r["expected"] != "measure"]
    measured = [r for r in meas_exp if r["status"] == "measured"]
    fm = [r for r in abst_exp if r["status"] == "measured"]
    cw = [r for r in measured if r.get("unc") is not None and r["err"] is not None and abs(r["err"]) > r["unc"] + CW_MARGIN]
    inside = [abs(r["err"]) <= r["unc"] for r in measured if r.get("unc") is not None and r["err"] is not None]
    reasons = Counter(_reason(r.get("why")) for r in meas_exp if r["status"] != "measured")
    return {"axes": len(recs), "expected_measure": len(meas_exp), "measured": len(measured),
            "coverage": len(measured) / max(1, len(meas_exp)), "review": sum(r["status"] == "review" for r in recs),
            "expected_abstain": len(abst_exp), "false_measurements": len(fm), "confidently_wrong": len(cw) + len(fm),
            "conf_wrong_rate": (len(cw) + len(fm)) / max(1, len(measured) + len(fm)),
            "calibration_inside_95": float(np.mean(inside)) if inside else None, "error": err_stats([r["err"] for r in measured]),
            "worst_local_error": err_stats([r.get("worst_err") for r in measured]),
            "tilt_error_deg": err_stats([r.get("tilt_err") for r in measured]), "abstention_reasons": dict(reasons)}


def _reason(why) -> str:
    w = str(why or "")
    for key, lab in (("geometry", "geometry failed"), ("no printed border", "no printed border"), ("too few", "too few columns"),
                     ("one half", "support in one half"), ("too little", "too little support"), ("varies", "edge varies"),
                     ("miscut", "miscut rule"), ("colour", "border colours differ"), ("uncertainty", "uncertainty too large"),
                     ("disagree", "engines disagree (review)"), ("outside its validated", "outside distribution (review)"),
                     ("too wide", "interval too wide (review)"), ("neither", "neither engine")):
        if key in w:
            return lab
    return "other" if w else "none"


def coverage_curve(recs: list[dict], points=(0.5, 0.6, 0.7, 0.8, 0.9, 0.95)) -> list[dict]:
    meas_exp = [r for r in recs if r["expected"] == "measure"]
    measured = sorted([r for r in meas_exp if r["status"] == "measured" and r["err"] is not None and np.isfinite(r["err"])],
                      key=lambda r: r.get("unc") or 0)
    n = len(meas_exp)
    out = []
    for c in points:
        k = int(round(c * n))
        if k == 0 or k > len(measured):
            out.append({"coverage": c, "available": False})
            continue
        e = np.abs([r["err"] for r in measured[:k]])
        out.append({"coverage": c, "available": True, "mae": float(e.mean()), "p95": float(np.percentile(e, 95)), "max": float(e.max())})
    return out


def calibration_curve(recs: list[dict], scales=np.linspace(0.1, 2.0, 20)) -> list[dict]:
    """Observed share of errors inside s x the stated 95% interval against the Gaussian nominal."""
    from math import erf, sqrt
    z = [abs(r["err"]) / r["unc"] for r in recs if r["status"] == "measured" and r.get("unc") and r["err"] is not None and np.isfinite(r["err"])]
    z = np.asarray(z)
    return [{"scale": float(s), "nominal": float(erf(1.959964 * s / sqrt(2))), "observed": float(np.mean(z <= s)) if len(z) else None}
            for s in scales]


def by(recs: list[dict], key: str) -> dict:
    g = defaultdict(list)
    for r in recs:
        g[str(r.get(key))].append(r)
    return {k: summary(v) for k, v in sorted(g.items())}


def line_errors(rows: list[dict], method: str) -> dict:
    out = {}
    for part in ("outer", "inner"):
        e = [x for r in rows for l in r["lines"] if l["method"] == method and l["part"] == part for x in (l["err10"], l["err90"])]
        out[part] = err_stats(e)
    return out


def timing(rows: list[dict], method: str) -> dict:
    t = [r["timing"] for r in rows if f"net_{method}" in r["timing"]]
    if not t:
        return {}
    return {"net_s_per_side": float(np.median([x[f"net_{method}"] for x in t])),
            "decode_s_per_side": float(np.median([x[f"decode_{method}"] for x in t])),
            "geometry_strips_s": float(np.median([x.get("geometry_strips", 0) for x in t])),
            "v2_s": float(np.median([x["v2"] for x in t])), "peak_worker_mb": float(max(r["maxrss_mb"] for r in rows))}


# ------------------------------------------------------------------ real development scans

def real_card_table(real_doc: dict, method: str, T_note=None) -> dict:
    """Per physical card (position) axes measured for a method, for grouped bootstrap."""
    sides = real_doc["sides"]
    dec = real_doc["models"][method]["decoded"] if method != "A_v2" else None
    per = defaultdict(int)
    if method == "A_v2":
        for key, v in real_doc["v2"].items():
            s, cid, side = key.split("|")
            for ax in ("left_right", "top_bottom"):
                per[cid.split("-")[-1]] += v[ax]["status"] == "measured"
        return dict(per)
    for sd, d in zip(sides, dec):
        for ax in ("left_right", "top_bottom"):
            per[sd["id"].split("-")[-1]] += d["axes"][ax]["status"] == "measured"
    return dict(per)


def bootstrap_diff(a: dict, b: dict, n: int = 5000, seed: int = 0) -> dict:
    """Paired difference in total axes measured (a - b), resampling physical cards."""
    cards = sorted(set(a) | set(b))
    da = np.array([a.get(c, 0) - b.get(c, 0) for c in cards], float)
    rng = np.random.default_rng(seed)
    bs = [da[rng.integers(0, len(cards), len(cards))].sum() for _ in range(n)]
    return {"diff": float(da.sum()), "ci95": [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], "cards": len(cards)}


def real_halves(real_doc: dict, method: str) -> dict:
    """Axes measured on odd and even card positions (selection stability check)."""
    t = real_card_table(real_doc, method)
    return {"odd": sum(v for k, v in t.items() if int(k) % 2), "even": sum(v for k, v in t.items() if int(k) % 2 == 0)}


def select(eval_dir: Path, names: list[str], real_doc: dict | None) -> dict:
    rows = load_rows(eval_dir / "sel2.jsonl")
    table = {}
    for n in names:
        rec = records(rows, n)
        s = summary(rec)
        fa = [r for r in rec if r["family"] == "full_art"]
        ban = [r for r in rec if r.get("banner")]
        t = {"sel2": s, "full_art_measured": sum(r["status"] == "measured" for r in fa), "full_art_axes": len(fa),
             "banner": summary(ban)}
        gates = {"conf_wrong_rate<=1.5%": s["conf_wrong_rate"] <= 0.015,
                 "full_art_all_abstain": t["full_art_measured"] == 0,
                 "false_meas<=1%": s["false_measurements"] <= 0.01 * max(1, s["expected_abstain"])}
        if real_doc and n in real_doc["models"]:
            m = real_doc["models"][n]["metrics"]
            t["real"] = m
            t["real_halves"] = real_halves(real_doc, n)
            gates["repeatability>=95%"] = m["repeat_pairs"] == 0 or m["repeat_within_unc"] >= 0.95 * m["repeat_pairs"]
        t["gates"] = gates
        t["passes"] = all(gates.values())
        table[n] = t
    return table


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["select"])
    ap.add_argument("--eval", required=True)
    ap.add_argument("--names", required=True)
    ap.add_argument("--real", default=None)
    a = ap.parse_args()
    ev = Path(a.eval).expanduser()
    real = json.loads((Path(a.real).expanduser() / "real_dev.json").read_text()) if a.real else None
    names = a.names.split(",")
    tab = select(ev, names, real)
    (ev / "selection.json").write_text(json.dumps(tab, indent=1, default=float))
    for n, t in tab.items():
        s = t["sel2"]
        r = t.get("real") or {}
        print(f"{n:6s} sel2 cov {s['coverage']:.1%} MAE {s['error'].get('mae', float('nan')):.3f} p95 {s['error'].get('p95', float('nan')):.3f} "
              f"cw {s['confidently_wrong']} ({s['conf_wrong_rate']:.2%}) fm {s['false_measurements']} fullart {t['full_art_measured']}/{t['full_art_axes']} "
              f"banner cov {t['banner']['coverage']:.1%} cw {t['banner']['confidently_wrong']} | real {r.get('axes_total')} {r.get('axes_per_set')} "
              f"rep {r.get('repeat_within_unc')}/{r.get('repeat_pairs')} v2>2 {r.get('v2_over_2pt')} halves {t.get('real_halves')} gates {t['passes']} {t['gates']}")


if __name__ == "__main__":
    main()


# ------------------------------------------------------------------ seed ensemble (out-of-distribution signal)

def _agree(a: dict, b: dict) -> str:
    am, bm = a.get("status") == "measured", b.get("status") == "measured"
    if am and bm:
        return "agree" if abs(a["first_pct"] - b["first_pct"]) <= max(a["unc"], b["unc"]) + CW_MARGIN else "disagree"
    if am != bm:
        return "one measures"
    return "both abstain"


def seed_agreement_synth(rows: list[dict], a: str, b: str) -> dict:
    """How often two independently trained seeds agree, and how the errors split by agreement."""
    c, err = Counter(), defaultdict(list)
    for r in rows:
        for ax in r["axes"].values():
            if ax["expected"] != "measure":
                continue
            k = _agree(ax["methods"][a], ax["methods"][b])
            c[k] += 1
            p = ax["methods"][a]
            if p.get("status") == "measured" and p.get("err") is not None and np.isfinite(p["err"]):
                err[k].append(abs(p["err"]))
    return {"counts": dict(c), "error_of_first": {k: err_stats(v) for k, v in err.items()}}


def seed_agreement_real(real_doc: dict, a: str, b: str) -> dict:
    c = Counter()
    for da, db in zip(real_doc["models"][a]["decoded"], real_doc["models"][b]["decoded"]):
        for ax in ("left_right", "top_bottom"):
            c[_agree(da["axes"][ax], db["axes"][ax])] += 1
    return dict(c)


# ------------------------------------------------------------------ calibration under shift (real, no truth)

def real_interval_inflation(real_doc: dict, method: str) -> dict:
    """Lower bounds on how much a method's stated intervals must grow on real scans:
    repeat scans (same card and axis on both batches) need |d| <= k sqrt(u1^2 + u2^2) for 95% of pairs;
    agreement with centering-v2 needs |CE - v2| <= k sqrt(u_ce^2 + u_v2^2) for 95% of axes. Neither is
    accuracy (no truth): repeatability misses shared bias, and v2 is not truth."""
    sides = real_doc["sides"]
    dec = real_doc["models"][method]["decoded"]
    by_key, v2r = {}, []
    for s, d in zip(sides, dec):
        v2 = real_doc["v2"][f"{s['set']}|{s['id']}|{s['side']}"]
        for ax in ("left_right", "top_bottom"):
            a = d["axes"][ax]
            by_key.setdefault((s["id"].split("-")[-1], s["side"], ax), {})[s["set"]] = a
            if a["status"] == "measured" and v2[ax]["status"] == "measured":
                v2r.append(abs(a["first_pct"] - v2[ax]["first_pct"]) / np.hypot(a["unc"], v2[ax]["unc"]))
    pairs = [tuple(v.values()) for v in by_key.values() if len(v) == 2 and all(x["status"] == "measured" for x in v.values())]
    rep = [abs(a["first_pct"] - b["first_pct"]) / np.hypot(a["unc"], b["unc"]) for a, b in pairs]
    q = lambda x: float(np.quantile(x, 0.95)) if len(x) else None          # noqa: E731
    return {"repeat_pairs": len(rep), "repeat_k95": q(rep), "repeat_share_inside": float(np.mean(np.array(rep) <= 1)) if rep else None,
            "v2_pairs": len(v2r), "v2_k95": q(v2r), "v2_share_inside": float(np.mean(np.array(v2r) <= 1)) if v2r else None}
