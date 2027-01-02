"""
Real development scans for Experiment 2 model selection (never training): the 22 development cards
scanned twice (M8 batches 141349 and 165012), read-only replay copies, strips extracted once by
forensics.extract through the production geometry.

These are development data. They are used for monitoring and for choosing between candidates, so
they are not independent evidence. centering-v2's results are loaded only for agreement counts: v2
is not truth, and agreement between engines is not accuracy.

Metrics (per model, same decoding and abstention rules as Experiment 1):
- axes measured per batch (of 88: 3 sides whose shared geometry failed count as abstentions) and
  per group (front/back x left_right/top_bottom, both batches, of 44);
- repeatability: axes measured on both scans of the same card, share within the combined stated
  uncertainty sqrt(u1^2 + u2^2), mean and max absolute difference (precision, not accuracy);
- agreement with centering-v2 where both measure: share within 1 point, count above 2 points;
- axes measured by the model but not by v2 (need human verification), and by v2 but not the model;
- inner-edge rejection reasons.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

PRIV = Path("~/pcs-private/cardedge").expanduser()
FOR = PRIV / "exp2" / "forensics"
SETS = ("dev-141349", "dev-165012")
AXES = ("left_right", "top_bottom")


M10_SETS = ("val-112351", "val-113415", "val-135613")


def load_m10() -> dict:
    """The 16 M10 cards (historical regression evidence only), extracted by forensics extract-m10."""
    return load(np.float32, kind="m1032" if (FOR / "meta_m1032.json").exists() else "m10", sets=M10_SETS)


def load(repr_dtype=np.float16, kind: str | None = None, sets=SETS) -> dict:
    """Representation (N, 4, 5, D, A) of the real sides with strips, their metas, and v2 results
    for every real side (including those whose geometry failed)."""
    from app.services.cardedge import strips as S
    if kind is None:                       # exact float32 strips when extracted (evaluation), else the float16 copies
        kind = "real32" if (FOR / "meta_real32.json").exists() else "real"
    metas_all = json.loads((FOR / f"meta_{kind}.json").read_text())
    X = np.load(FOR / f"strips_{kind}.npy", mmap_mode="r")
    metas = [m for m in metas_all if m.get("row") is not None]
    reps = np.zeros((len(metas), 4, S.N_REPR, S.DEPTH, S.ALONG), repr_dtype)
    for i, m in enumerate(metas):
        reps[i] = S.represent(np.asarray(X[m["row"]], np.float32), np.array(m["valid"], bool))
    v2 = {}
    for name in sets:
        for line in (PRIV / "replay" / name / "results.jsonl").read_text().splitlines():
            r = json.loads(line)
            v2[(name, r["id"], r["side"])] = r["methods"]["A_v2"]
    return {"reps": reps, "metas": metas, "v2": v2, "n_sides_total": len(metas_all)}


def decode_all(outs: list[dict], real: dict, T: float) -> list[dict]:
    """Per real side with strips: {ax: {status, first_pct, unc, why}} plus inner-edge reasons."""
    from app.services.cardedge import lines as LN
    from training.cardedge.forensics import frame_from
    res = []
    for o, m, rep in zip(outs, real["metas"], real["reps"]):
        frames = {sd: frame_from(m["frames"][sd]) for sd in ("left", "right", "top", "bottom")}
        el = LN.edge_lines(o, frames)
        mm = LN.measure(el, frames, m["ppm"], T, strips=np.asarray(rep[:, :3], np.float32))
        axes = {}
        for ax in AXES:
            a = mm["axes"][ax]
            axes[ax] = ({"status": "measured", "first_pct": a["first_pct"], "unc": a["uncertainty_pts"],
                         "worst": a.get("worst_local_pct")} if a["status"] == "measured" else {"status": "abstained", "why": a.get("why")})
        res.append({"axes": axes, "inner_why": {sd: el[sd].get("why") for sd in frames},
                    "lines": {k: {sd: (None if ln is None else [list(map(float, ln[0])), list(map(float, ln[1]))])
                                  for sd, ln in mm["lines_scan"][k].items()} for k in ("outer", "inner")}})
    return res


def _reason(why):
    if why is None:
        return "line found"
    for key in ("no printed border", "too few supported", "one half", "too little", "varies"):
        if key in why:
            return key
    return "other"


def metrics(dec: list[dict], real: dict) -> dict:
    metas, v2 = real["metas"], real["v2"]
    per_set = Counter()
    groups = Counter()
    reasons = Counter()
    by_key = {}
    only_ce, only_v2, both, agree1, over2 = 0, 0, 0, 0, 0
    for d, m in zip(dec, metas):
        for ax in AXES:
            a = d["axes"][ax]
            key = (m["id"].split("-")[-1], m["side"], ax)     # the same card's position in both batches (as replay.py)
            by_key.setdefault(key, {})[m["set"]] = a
            a2 = v2[(m["set"], m["id"], m["side"])][ax]
            ce, vm = a["status"] == "measured", a2["status"] == "measured"
            if ce:
                per_set[m["set"]] += 1
                groups[f"{m['side']} {ax}"] += 1
            if ce and vm:
                both += 1
                diff = abs(a["first_pct"] - a2["first_pct"])
                agree1 += diff <= 1.0
                over2 += diff > 2.0
            elif ce:
                only_ce += 1
            elif vm:
                only_v2 += 1
        for sd, w in d["inner_why"].items():
            reasons[_reason(w)] += 1
    pairs = [v for v in by_key.values() if all(v.get(s, {}).get("status") == "measured" for s in SETS)]
    rep = [abs(v[SETS[0]]["first_pct"] - v[SETS[1]]["first_pct"]) for v in pairs]
    rep_in = [abs(v[SETS[0]]["first_pct"] - v[SETS[1]]["first_pct"]) <= math.hypot(v[SETS[0]]["unc"], v[SETS[1]]["unc"]) for v in pairs]
    return {"axes_per_set": dict(per_set), "axes_total": int(sum(per_set.values())), "groups": dict(groups),
            "repeat_pairs": len(rep), "repeat_within_unc": int(sum(rep_in)),
            "repeat_mean_diff": float(np.mean(rep)) if rep else None, "repeat_max_diff": float(np.max(rep)) if rep else None,
            "both_with_v2": both, "v2_within_1pt": agree1, "v2_over_2pt": over2, "only_cardedge": only_ce, "only_v2": only_v2,
            "inner_reasons": dict(reasons)}


def v2_baseline(real: dict) -> dict:
    """centering-v2 on the same real sides, in the same format (all 88 sides per batch)."""
    per_set, groups = Counter(), Counter()
    for (s, cid, side), a in real["v2"].items():
        for ax in AXES:
            if a[ax]["status"] == "measured":
                per_set[s] += 1
                groups[f"{side} {ax}"] += 1
    return {"axes_per_set": dict(per_set), "groups": dict(groups)}
