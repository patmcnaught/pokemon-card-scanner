"""
Measurement metrics shared by validation and the final evaluation (CARDEDGE_DESIGN section 7).

An axis record: {"expected": "measure" | "abstain: ...", "status": "measured" | "abstained",
"err": predicted - true first share (points) or None, "unc": stated 95% half-width or None,
"worst_err": error of the worst supported local ratio against the truth on the same span,
... grouping keys}. Errors are unrounded.
"""

from __future__ import annotations

import numpy as np

CONF_WRONG_MARGIN = 0.5       # the Calibration tab rule: error above stated uncertainty + 0.5 points


def stats(x) -> dict:
    x = np.abs(np.asarray([v for v in x if v is not None], float))
    if not len(x):
        return {"n": 0}
    return {"n": int(len(x)), "mae": float(x.mean()), "rmse": float(np.sqrt((x ** 2).mean())),
            "median": float(np.median(x)), "p95": float(np.percentile(x, 95)), "max": float(x.max())}


def summarise(recs: list[dict]) -> dict:
    """Coverage, abstention, errors, confidently wrong and calibration over axis records."""
    meas_exp = [r for r in recs if r["expected"] == "measure"]
    abst_exp = [r for r in recs if r["expected"] != "measure"]
    measured = [r for r in meas_exp if r["status"] == "measured"]
    out = {"axes": len(recs), "expected_measure": len(meas_exp), "expected_abstain": len(abst_exp),
           "coverage": len(measured) / max(1, len(meas_exp)),
           "abstention_rate": 1 - len(measured) / max(1, len(meas_exp)),
           "false_measurements": sum(r["status"] == "measured" for r in abst_exp),
           "correct_abstentions": sum(r["status"] != "measured" for r in abst_exp),
           "error": stats([r["err"] for r in measured]),
           "worst_local_error": stats([r.get("worst_err") for r in measured])}
    cw = [r for r in measured if r.get("unc") is not None and abs(r["err"]) > r["unc"] + CONF_WRONG_MARGIN]
    out["confidently_wrong"] = len(cw) + out["false_measurements"]
    inside = [abs(r["err"]) <= r["unc"] for r in measured if r.get("unc") is not None]
    out["calibration_inside_95"] = float(np.mean(inside)) if inside else None
    if any("tilt_err" in r for r in measured):
        out["tilt_error_deg"] = stats([r.get("tilt_err") for r in measured])
    return out


def by(recs: list[dict], key: str) -> dict:
    groups = {}
    for r in recs:
        groups.setdefault(str(r.get(key)), []).append(r)
    return {k: summarise(v) for k, v in sorted(groups.items())}


def coverage_curve(recs: list[dict], score_key: str = "unc", points=(0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0)) -> list[dict]:
    """Error versus coverage: measured axes sorted by their own confidence (smallest stated
    uncertainty first), errors at each coverage of the axes that should be measured. Comparing
    methods at equal coverage keeps a method from looking better only by rejecting more."""
    meas_exp = [r for r in recs if r["expected"] == "measure"]
    measured = sorted([r for r in meas_exp if r["status"] == "measured"], key=lambda r: r.get(score_key) or 0)
    out = []
    n = len(meas_exp)
    for c in points:
        k = int(round(c * n))
        if k == 0 or k > len(measured):
            out.append({"coverage": c, "available": False})
            continue
        e = np.abs([r["err"] for r in measured[:k]])
        out.append({"coverage": c, "available": True, "mae": float(e.mean()), "p95": float(np.percentile(e, 95)),
                    "max": float(e.max())})
    return out


def temperature_for(recs: list[dict], target: float = 0.95) -> float:
    """Smallest scale T on the stated uncertainty so that the target share of measured errors
    lies inside T x unc (uncertainty abstention ignored here; used on validation only)."""
    # only axes that should be measured and have a finite error (a false measurement of a
    # borderless or clipped axis has no true ratio, and a NaN would poison the quantile)
    r = np.array([abs(x["err"]) / x["unc"] for x in recs if x["status"] == "measured" and x.get("unc")
                  and x["expected"] == "measure" and x.get("err") is not None and np.isfinite(x["err"])])
    if not len(r):
        return 1.0
    return float(max(1e-3, np.quantile(r, target)))
