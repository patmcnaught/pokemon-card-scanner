"""
Combining CardEdge and centering-v2 per axis (Experiment 2, CARDEDGE_EXPERIMENT_2.md section 8).
Research code: not imported by the application. Pure Python, no I/O.

Every output says where its number came from ("source") and why ("reason"). Nothing is resolved
silently: a disagreement, a CardEdge-only result on a side outside the validated distribution, or a
CardEdge-only result with a wide interval goes to "review" for a person, never to "measured".

Inputs per axis: {"status": "measured" | "abstained", "first_pct", "unc" (95% half-width, points),
"why"} for each engine. CardEdge values are its network lines (no refinement).

Policies
- "fallback" (D): CardEdge when it measures, otherwise centering-v2 when it measures. Maximum
  coverage with no cross-check; a disagreement is not detected.
- "conservative" (E):
    both measure and agree within max(U) + AGREE_MARGIN  -> measured, the lower stated uncertainty
    both measure and disagree                            -> review (the gap is reported)
    only v2 measures                                     -> measured from v2 (today's behaviour)
    only CardEdge measures, U <= CE_ONLY_MAX_UNC, side in distribution, and centering-v2 did not
        abstain because the catalog marks the card full art   -> measured from CardEdge
    only CardEdge measures otherwise                     -> review (a catalog full-art card with a
        frame CardEdge found goes to a person: is that frame the centering reference?)
    neither measures; both say there is no printed border -> abstained: borderless
    neither measures otherwise                           -> abstained
"""

from __future__ import annotations

AGREE_MARGIN = 0.5          # points, as the Calibration tab's confidently-wrong rule
CE_ONLY_MAX_UNC = 2.0       # points: a CardEdge-only result must be at least this tight


def _m(a: dict | None) -> bool:
    return bool(a) and a.get("status") == "measured"


def _catalog_full_art(a: dict | None) -> bool:
    return bool(a) and "full-art card" in str(a.get("why") or "")


def _no_border(a: dict | None) -> bool:
    return bool(a) and "no printed border" in str(a.get("why") or "")


def combine(v2: dict | None, ce: dict | None, policy: str = "conservative", ood: bool = False) -> dict:
    """One axis. ood: the side is flagged outside CardEdge's validated distribution (for example
    two independent CardEdge seeds disagree, or the caller's distribution check fails)."""
    if policy not in ("fallback", "conservative"):
        raise ValueError(policy)
    vm, cm = _m(v2), _m(ce)
    if policy == "fallback":
        if cm:
            return {"status": "measured", "first_pct": ce["first_pct"], "unc": ce["unc"], "source": "cardedge",
                    "reason": "CardEdge measured"}
        if vm:
            return {"status": "measured", "first_pct": v2["first_pct"], "unc": v2["unc"], "source": "v2 fallback",
                    "reason": "CardEdge abstained: " + str((ce or {}).get("why"))}
        return {"status": "abstained", "source": "none", "reason": "neither engine measured"}
    if vm and cm:
        gap = abs(ce["first_pct"] - v2["first_pct"])
        if gap <= max(ce["unc"], v2["unc"]) + AGREE_MARGIN:
            pick, src = (ce, "both agree: cardedge") if ce["unc"] <= v2["unc"] else (v2, "both agree: v2")
            return {"status": "measured", "first_pct": pick["first_pct"], "unc": pick["unc"], "source": src,
                    "reason": f"engines agree (gap {gap:.2f} points)", "gap": gap}
        return {"status": "review", "source": "disagree", "gap": gap, "v2": v2["first_pct"], "cardedge": ce["first_pct"],
                "reason": f"engines disagree by {gap:.2f} points: a person decides (possible error in either)"}
    if vm:
        return {"status": "measured", "first_pct": v2["first_pct"], "unc": v2["unc"], "source": "v2 only",
                "reason": "CardEdge abstained: " + str((ce or {}).get("why"))}
    if cm:
        if _catalog_full_art(v2):
            return {"status": "review", "source": "cardedge only", "cardedge": ce["first_pct"],
                    "reason": "the catalog marks this card full art but CardEdge found a frame: a person decides "
                              "whether that frame is the centering reference"}
        if ood:
            return {"status": "review", "source": "cardedge only", "cardedge": ce["first_pct"],
                    "reason": "only CardEdge measured and the side is outside its validated distribution"}
        if ce["unc"] > CE_ONLY_MAX_UNC:
            return {"status": "review", "source": "cardedge only", "cardedge": ce["first_pct"],
                    "reason": f"only CardEdge measured, interval +-{ce['unc']:.1f} points is too wide to stand alone"}
        return {"status": "measured", "first_pct": ce["first_pct"], "unc": ce["unc"], "source": "cardedge only",
                "reason": "only CardEdge measured; needs human verification before anyone relies on it"}
    if _no_border(ce) and (_no_border(v2) or not v2):
        return {"status": "abstained", "source": "none", "reason": "borderless: no printed border found"}
    return {"status": "abstained", "source": "none", "reason": "neither engine measured"}
