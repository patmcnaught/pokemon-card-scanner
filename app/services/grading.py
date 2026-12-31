"""
Grading candidate detection: combines the centering measurement (centering.py), the condition
measurements (condition.py), identity and printing confirmation and the card's raw value into
one of four classes, each with its reasons:

  strong        every core piece of evidence is present and nothing argues against grading
  borderline    close to a limit, a minor finding, or secondary evidence missing
  unlikely      definite evidence against (wear, a crease, centering outside the next grade
                down, value below the owner's grading threshold, a person's condition below NM)
  insufficient  core evidence is missing (centering or condition not measurable, printing
                not confirmed, no value)

Missing evidence is never read as perfect condition: a side that could not be measured makes
the card "insufficient", not "strong". Centering within tolerance is reported as pass,
borderline, fail or insufficient evidence for a grading profile; it is never a predicted grade.
Flatbed scans cannot show surface scratches or dents on glossy and holo areas, so even a
strong candidate carries that limitation.

Profitability (profitability()) uses only numbers a person entered or the catalog's raw market
price: no graded market values or grade probabilities are invented.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

PROFILES_PATH = Path(__file__).resolve().parent.parent / "resources" / "grading_profiles.json"
SETTINGS_KEY = "grading_settings"
PROFILES_KEY = "grading_profiles"
CLASSES = ("strong", "borderline", "unlikely", "insufficient")
CLASS_LABELS = {"strong": "Strong grading candidate", "borderline": "Borderline candidate",
                "unlikely": "Unlikely candidate", "insufficient": "Insufficient evidence"}
DECISIONS = ("set_aside", "sell_raw", "review_later")
DECISION_LABELS = {"set_aside": "Set aside for grading", "sell_raw": "Sell raw", "review_later": "Review later"}


@dataclass
class GradingSettings:
    company: str = "PSA"
    target_grade: str = "10"
    # calculator defaults: None means "enter it" (fees change; they are never assumed)
    grading_fee: Optional[float] = None
    shipping_insurance: Optional[float] = None
    marketplace_fee_pct: Optional[float] = None       # None: the eBay final value fee from pricing settings
    marketplace_fixed_fee: Optional[float] = None

    @classmethod
    def load(cls, db) -> "GradingSettings":
        d = (db.get_setting(SETTINGS_KEY, None) if db else None) or {}
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def save(self, db) -> None:
        db.set_setting(SETTINGS_KEY, asdict(self))


def load_profiles(db=None) -> dict:
    base = json.loads(PROFILES_PATH.read_text())
    over = (db.get_setting(PROFILES_KEY, None) if db else None) or {}
    for name, prof in (over.get("profiles") or {}).items():
        base["profiles"][name] = {**base["profiles"].get(name, {}), **prof}
    return base


# ------------------------------------------------------------------ centering

def effective_centering(details: dict) -> dict:
    """Per side, the person's guides when saved (manual), else the automatic measurement."""
    auto = details.get("centering") or {}
    manual = details.get("centering_manual") or {}
    out = {}
    for side in ("front", "back"):
        if (manual.get(side) or {}).get("status"):
            out[side] = {**manual[side], "source": "manual"}
        elif auto.get(side):
            out[side] = {**auto[side], "source": auto[side].get("source", "automatic")}
        else:
            out[side] = None
    return out


def axis_verdict(ax: Optional[dict], limit: float) -> dict:
    """pass: worst share plus its uncertainty within the limit; fail: worst share minus its
    uncertainty beyond it; borderline: the uncertainty straddles the limit."""
    if not ax or ax.get("status") != "measured":
        return {"verdict": "insufficient", "why": (ax or {}).get("why", "not measured")}
    w, u = float(ax["worst_pct"]), float(ax.get("uncertainty_pts") or 0)
    v = "pass" if w + u <= limit else "fail" if w - u > limit else "borderline"
    return {"verdict": v, "worst_pct": w, "uncertainty_pts": u, "limit": limit, "ratio": ax.get("ratio")}


def _combine(verdicts: list[str]) -> str:
    if "fail" in verdicts:
        return "fail"
    if "insufficient" in verdicts:
        return "insufficient"
    if "borderline" in verdicts:
        return "borderline"
    return "pass"


def side_verdict(meas: Optional[dict], limit: float) -> dict:
    axes = (meas or {}).get("axes") or {}
    if not meas or meas.get("status") is None or not axes:
        return {"verdict": "insufficient", "axes": {}, "why": (meas or {}).get("why", "not measured")}
    per = {k: axis_verdict(v, limit) for k, v in axes.items()}
    return {"verdict": _combine([v["verdict"] for v in per.values()]), "axes": per}


def centering_eval(details: dict, profiles: dict, company: str = "PSA") -> dict:
    prof = (profiles.get("profiles") or {}).get(company) or {}
    eff = effective_centering(details)
    grades = {}
    for g, lim in sorted((prof.get("grades") or {}).items(), key=lambda kv: -float(kv[0])):
        f = side_verdict(eff["front"], float(lim["front"]))
        b = side_verdict(eff["back"], float(lim["back"]))
        grades[g] = {"label": lim.get("label", f"{company} {g}"), "front": f, "back": b,
                     "verdict": _combine([f["verdict"], b["verdict"]]), "verified": bool(lim.get("verified")),
                     "limits": {"front": lim["front"], "back": lim["back"]}}
    best = next((g for g, v in grades.items() if v["verdict"] == "pass"), None)
    return {"company": company, "enabled": bool(prof.get("enabled")), "grades": grades,
            "best_pass": best, "sources": {"front": (eff["front"] or {}).get("source"),
                                           "back": (eff["back"] or {}).get("source")}}


# ------------------------------------------------------------------ classification

SEVERE = ("moderate", "heavy")


def _condition_evidence(card) -> tuple[Optional[dict], str]:
    d = card.details or {}
    if d.get("condition_assessment"):
        return d["condition_assessment"], "condition assessment"
    if d.get("grading_condition"):
        return d["grading_condition"], "condition measurements (no local model)"
    return None, ""


def classify(card, profiles: dict, settings: GradingSettings, grading_threshold_usd: float) -> dict:
    """Grading candidate class with reasons, the checks behind it and what is missing."""
    d = card.details or {}
    checks: list[dict] = []       # {name, status: ok|warn|fail|missing, detail}
    neg, border, missing = [], [], []

    def check(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})
        if status == "fail":
            neg.append(f"{name}: {detail}")
        elif status == "warn":
            border.append(f"{name}: {detail}")
        elif status == "missing":
            missing.append(f"{name}: {detail}")

    # identity, printing and value
    matched = card.status.value == "matched" and card.catalog_entry is not None
    check("identity", "ok" if matched else "missing", "matched to a catalog entry" if matched else "not matched yet")
    unconfirmed = {"finish", "printing"} & set(d.get("needs") or [])
    check("printing", "missing" if unconfirmed else "ok",
          "finish or edition not confirmed (the value depends on it)" if unconfirmed else "confirmed")
    market = (d.get("pricing") or {}).get("market")
    if market is None:
        check("value", "missing", "no raw market price")
    elif market < grading_threshold_usd:
        check("value", "fail", f"raw market ${market:.2f} is below the grading threshold setting (${grading_threshold_usd:.2f})")
    else:
        check("value", "ok", f"raw market ${market:.2f} (threshold ${grading_threshold_usd:.2f})")

    # centering against the target grade, and the next grade down
    cen = centering_eval(d, profiles, settings.company)
    tgt = cen["grades"].get(settings.target_grade)
    if not tgt:
        check("centering", "missing", f"no {settings.company} {settings.target_grade} centering standard configured")
    else:
        lower = [g for g in cen["grades"] if float(g) < float(settings.target_grade)]
        nxt = cen["grades"].get(lower[0]) if lower else None
        desc = "; ".join(f"{s} {_side_text(tgt[s])}" for s in ("front", "back"))
        if tgt["verdict"] == "pass":
            check("centering", "ok", f"within {tgt['label']} tolerance ({desc})")
        elif tgt["verdict"] == "borderline":
            check("centering", "warn", f"at the edge of {tgt['label']} tolerance within measurement uncertainty ({desc})")
        elif tgt["verdict"] == "insufficient":
            check("centering", "missing", f"not measurable for {tgt['label']} ({desc}): measure with the centering tool (C)")
        elif nxt and nxt["verdict"] in ("pass", "borderline"):
            check("centering", "warn", f"outside {tgt['label']} tolerance; within {nxt['label']} ({desc})")
        else:
            check("centering", "fail", f"outside {tgt['label']} tolerance" + (f" and {nxt['label']}" if nxt else "") + f" ({desc})")

    # condition
    cond, src = _condition_evidence(card)
    if d.get("condition_reviewed") and card.condition.value != "NM":
        check("condition", "fail", f"a person set the condition to {card.condition.value}")
    if cond is None:
        check("condition", "missing", "no corner or edge measurements yet")
    else:
        meas = cond.get("measured") or {}
        unm = [s for s in ("front", "back") if not (meas.get(s) or {}).get("measurable")]
        if unm:
            check("condition", "missing", f"corners and edges not measurable on the {' and '.join(unm)} "
                                          f"({(meas.get(unm[0]) or {}).get('why', 'no image')})")
        corners = [o for o in cond.get("observations") or [] if o.get("kind") == "corner wear"]
        edges = [o for o in cond.get("observations") or [] if o.get("kind") in ("edge whitening", "edge nicks")]
        sev = [o for o in corners + edges if o.get("severity") in SEVERE]
        if sev:
            check("corners and edges", "fail", "; ".join(f"{o['side']} {o['region']} {o['kind']} ({o['severity']})" for o in sev[:4]))
        elif corners or edges:
            check("corners and edges", "warn", "; ".join(f"{o['side']} {o['region']} {o['kind']} ({o['severity']})" for o in (corners + edges)[:4]))
        elif not unm:
            if cond.get("unmeasured_corners"):
                check("corners", "missing", "not measurable: " + ", ".join(cond["unmeasured_corners"]) + " (inspect by eye)")
            else:
                check("corners", "ok", "all eight corners measured, no wear above the measurement baseline")
            light = [r for r in cond.get("reasons") or [] if "not assessable" in r]
            mdl = cond.get("model") or {}
            if light and mdl.get("edge_whitening") != "none":
                check("edges", "warn", "edge whitening not measurable on this border colour; inspect the edges")
            elif not light:
                check("edges", "ok", "no edge whitening on the measurable edges")
            else:
                check("edges", "ok", "local model saw no edge whitening (border colour not measurable)")
        mdl = cond.get("model") or {}
        if mdl.get("creases_or_bends") in ("possible", "visible"):
            check("surface", "fail", f"local model reports a {mdl['creases_or_bends']} crease or bend")
        else:
            from app.services.condition import model_defects
            cited = model_defects(mdl)
            if cited:
                check("surface", "warn", "local model notes: " + "; ".join(cited[:3]))
        sug = cond.get("suggested")
        if sug and sug != "NM":
            check("condition suggestion", "fail", f"condition suggestion {sug} ({src})")

    # class
    if neg:
        cls = "unlikely"
    elif missing:
        cls = "insufficient"
    elif border:
        cls = "borderline"
    else:
        cls = "strong"
    reasons = {"unlikely": neg, "insufficient": missing, "borderline": border, "strong": []}[cls]
    if cls == "strong":
        reasons = ["centering within tolerance on both sides, corners and edges measured with no wear, identity "
                   "and printing confirmed, value at or above the threshold"]
    limits = ["flatbed scans do not show surface scratches or dents on glossy and holo areas: inspect under angled light",
              "condition thresholds are provisional (not calibrated against graded cards)",
              "centering within tolerance is required for a grade, never a guarantee of one"]
    return {"class": cls, "label": CLASS_LABELS[cls], "reasons": reasons, "checks": checks,
            "missing": missing, "centering": cen, "condition_source": src or None, "limitations": limits,
            "decision": d.get("grading_decision") if (d.get("grading_decision") or {}).get("action") in ("sell_raw", "review_later") else None}


def _side_text(sv: dict) -> str:
    parts = []
    for k, v in (sv.get("axes") or {}).items():
        lab = "L/R" if k == "left_right" else "T/B" if k == "top_bottom" else k.replace("_", "/")
        if v["verdict"] == "insufficient":
            parts.append(f"{lab} not measured")
        else:
            parts.append(f"{lab} {v.get('ratio')} ±{v['uncertainty_pts']:.1f} {v['verdict']}")
    return ", ".join(parts) or "not measured"


# ------------------------------------------------------------------ profitability

def profitability(raw_value: Optional[float], graded: dict, grading_fee: Optional[float],
                  shipping_insurance: Optional[float], fee_pct: Optional[float], fixed_fee: Optional[float]) -> dict:
    """Net proceeds selling raw versus graded at each grade for which a person entered a graded
    sale price. graded: {"10": price or None, "9": ..., "8": ...}. Nothing is estimated: a
    missing input leaves the dependent results empty and says what to enter."""
    need = [n for n, v in (("raw value", raw_value), ("grading fee", grading_fee),
                           ("shipping and insurance", shipping_insurance), ("marketplace fee %", fee_pct)) if v is None]
    f = (fee_pct or 0) / 100.0
    fx = fixed_fee or 0.0
    raw_net = None if raw_value is None or fee_pct is None else round(raw_value * (1 - f) - fx, 2)
    cost = None if grading_fee is None or shipping_insurance is None else round(grading_fee + shipping_insurance, 2)
    out = {"raw_net": raw_net, "grading_cost": cost, "grades": {}, "missing": need}
    if raw_net is not None and cost is not None and f < 1:
        out["break_even_price"] = round((raw_net + cost + fx) / (1 - f), 2)
    else:
        out["break_even_price"] = None
    for g, price in sorted(graded.items(), key=lambda kv: -float(kv[0])):
        if price is None or fee_pct is None or cost is None:
            out["grades"][g] = {"price": price, "net": None, "profit_vs_raw": None,
                                "why": "enter the graded sale price" if price is None else "enter the costs"}
            continue
        net = round(price * (1 - f) - fx - cost, 2)
        out["grades"][g] = {"price": price, "net": net,
                            "profit_vs_raw": round(net - raw_net, 2) if raw_net is not None else None}
    out["assumptions"] = ("graded sale prices, grading fee, shipping and insurance are the owner's inputs; "
                          "no graded market value or grade probability is estimated")
    return out
