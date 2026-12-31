"""
Centering calibration: human-verified reference measurements, and the automatic measurement
compared against them.

A reference is one side of one card: the guides a person checked (their own manual guides, or
the automatic guides they confirmed), the image geometry those guides refer to (crop, rotation,
size, DPI: enough to place them on the original scan again whatever later versions do), the
ratios they give, why the automatic measurement was wrong (or that it was right), and the
automatic result at the time. It is keyed to the scan by SHA-256, so an export can be imported
into another database and matched to the same scan file.

Each reference belongs to a split. Development references may be used to tune the detector;
validation references only to report on it. The split is chosen once, deterministically from
the image hash (VALIDATION_SHARE of them), unless the person sets it; it is never changed by the
software afterwards.

Nothing here writes a card's measurements: re-running the detector against the references
computes fresh results and reports them.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Optional

from app.services import centering

FORMAT = "pcs-centering-references"
FORMAT_VERSION = 1
VALIDATION_SHARE = 0.3
REFERENCE_UNC_PTS = 0.5     # a person places a guide to about a pixel: allowance on top of the stated uncertainty
SPLITS = ("development", "validation")
REASONS = {
    "automatic_correct": "Automatic guides were correct",
    "automatic_abstained": "Automatic measurement abstained; placed by hand",
    "text_or_symbol": "Text or a symbol in the border was taken for the edge",
    "artwork_edge": "An artwork edge was taken for the border edge",
    "decorative_line": "A decorative or rule line was taken for the edge",
    "texture": "Glitter, foil or texture moved the edge",
    "outer_edge": "The outer card edge was wrong",
    "dark_border": "Dark border against the scanner background",
    "full_art": "Full art: frame judged by eye",
    "damage": "Damage, cut or whitening at the edge",
    "other": "Other (see note)",
}


def sha256_file(path) -> Optional[str]:
    if not path or not Path(path).exists():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def split_for(sha: Optional[str]) -> str:
    if not sha:
        return "development"
    return "validation" if int(sha[:8], 16) % 1000 < VALIDATION_SHARE * 1000 else "development"


def _image(card, side: str):
    return card.path if side == "front" else card.back_path


def build_reference(card, side: str, reason: str, note: Optional[str] = None, split: Optional[str] = None,
                    verified_by: Optional[str] = None, existing: Optional[dict] = None) -> dict:
    """A reference from the card's current guides on one side: the person's manual guides when
    saved, else the automatic guides they confirm (only edges the automatic measurement found)."""
    if reason not in REASONS:
        raise ValueError(f"reason must be one of {', '.join(REASONS)}")
    if split is not None and split not in SPLITS:
        raise ValueError("split must be development or validation")
    d = card.details or {}
    auto = (d.get("centering") or {}).get(side) or {}
    man = (d.get("centering_manual") or {}).get(side) or {}
    if not auto.get("view_px"):
        raise ValueError("measure the card first")
    if man.get("status"):
        src, guides, meas = "manual", {"outer": man.get("outer") or {}, "inner": man.get("inner") or {}}, man
    else:
        if reason != "automatic_correct":
            raise ValueError("place the guides first (no manual guides saved on this side)")
        inner = {s: f for s, f in (auto.get("inner") or {}).items() if (auto.get("borders") or {}).get(s, {}).get("measured")}
        guides = {"outer": auto.get("outer") or {}, "inner": inner}
        src = "automatic_confirmed"
        meas = centering.manual_measurement(auto, guides, auto.get("layout") or d.get("centering_layout") or "standard")
    axes = {k: {kk: v.get(kk) for kk in ("status", "ratio", "first_pct", "worst_pct", "uncertainty_pts", "widths_mm", "why")}
            for k, v in (meas.get("axes") or {}).items()}
    if not any(v.get("status") == "measured" for v in axes.values()):
        raise ValueError("the guides do not measure any axis (place outer and inner guides on both opposite edges)")
    sha = (existing or {}).get("image_sha256") or sha256_file(_image(card, side))
    name = card.identification.name if card.identification else None
    return {"format_version": FORMAT_VERSION, "card_id": card.id, "sku": card.sku, "name": name, "side": side,
            "image_sha256": sha, "image_file": Path(_image(card, side) or "").name or None,
            "split": split or (existing or {}).get("split") or split_for(sha),
            "source": src, "reason": reason, "note": (note or "").strip() or None,
            "verified_by": verified_by or "owner", "verified_at": time.time(),
            "layout": meas.get("layout") or "standard",
            "geometry": {k: auto.get(k) for k in ("crop", "angle_deg", "view_px", "dpi")},
            "guides": guides, "axes": axes,
            "auto_at_verification": {"version": auto.get("version"), "status": auto.get("status"),
                                     "axes": {k: {kk: v.get(kk) for kk in ("status", "ratio", "first_pct", "uncertainty_pts", "why")}
                                              for k, v in (auto.get("axes") or {}).items()}}}


def compare(ref: dict, auto_side: Optional[dict]) -> dict:
    """Per axis: the automatic result against the reference."""
    out = {}
    for k, rv in (ref.get("axes") or {}).items():
        if rv.get("status") != "measured":
            continue
        av = ((auto_side or {}).get("axes") or {}).get(k) or {}
        row = {"reference": rv.get("ratio"), "reference_pct": rv.get("first_pct"), "auto_status": av.get("status") or "none"}
        if av.get("status") == "measured":
            e = abs(float(av["first_pct"]) - float(rv["first_pct"]))
            u = float(av.get("uncertainty_pts") or 0)
            row.update(auto=av.get("ratio"), auto_pct=av.get("first_pct"), auto_unc=u, error=round(e, 2),
                       within=e <= u + REFERENCE_UNC_PTS)
        else:
            row["auto_why"] = av.get("why")
        out[k] = row
    return out


def summarize(rows: list[dict]) -> dict:
    """rows: [{"split": .., "compare": {axis: row}}]. Coverage and error by split."""
    out = {}
    for split in SPLITS + ("all",):
        axes = [a for r in rows if split == "all" or r["split"] == split for a in r["compare"].values()]
        errs = sorted(a["error"] for a in axes if "error" in a)
        out[split] = {"reference_axes": len(axes), "measured": len(errs),
                      "coverage": round(len(errs) / len(axes), 3) if axes else None,
                      "mean_error": round(sum(errs) / len(errs), 2) if errs else None,
                      "p95_error": errs[int(0.95 * (len(errs) - 1))] if errs else None,
                      "max_error": errs[-1] if errs else None,
                      "outside_uncertainty": sum(1 for a in axes if a.get("within") is False)}
    return out


def export_doc(refs: list[dict]) -> dict:
    return {"format": FORMAT, "version": FORMAT_VERSION, "exported_at": time.time(),
            "note": "Private: card identities and measurements, no images. Keep outside Git.", "references": refs}


def import_doc(db, doc: dict, cards: list) -> dict:
    """Upsert references from an export. A reference matches a card by id when that card's
    scan has the same SHA-256, else any card whose scan has that SHA-256; references with no
    matching scan are reported, not stored."""
    if doc.get("format") != FORMAT or int(doc.get("version") or 0) > FORMAT_VERSION:
        raise ValueError("not a centering reference export this version understands")
    by_id = {c.id: c for c in cards}
    sha_index: Optional[dict] = None
    stored, unmatched = 0, []
    for ref in doc.get("references") or []:
        side, sha = ref.get("side"), ref.get("image_sha256")
        if side not in ("front", "back") or not sha or not ref.get("axes"):
            unmatched.append({"card_id": ref.get("card_id"), "side": side, "why": "incomplete reference"})
            continue
        card = by_id.get(ref.get("card_id"))
        if not card or sha256_file(_image(card, side)) != sha:
            if sha_index is None:
                sha_index = {}
                for c in cards:
                    for s in ("front", "back"):
                        h = sha256_file(_image(c, s))
                        if h:
                            sha_index[(h, s)] = c
            card = sha_index.get((sha, side))
        if not card:
            unmatched.append({"card_id": ref.get("card_id"), "side": side, "why": "no scan with this SHA-256"})
            continue
        r = {**ref, "card_id": card.id, "split": ref.get("split") if ref.get("split") in SPLITS else split_for(sha),
             "imported_at": time.time()}
        db.put_reference(r)
        stored += 1
    return {"stored": stored, "unmatched": unmatched}


def rerun(db, refs: list[dict], measure) -> dict:
    """Fresh automatic measurements (measure(card, side) -> side result) against each reference;
    nothing is written to the cards."""
    rows = []
    for ref in refs:
        card = db.get_card(ref["card_id"])
        if not card:
            rows.append({**_row_head(ref), "error": "card not found", "compare": {}})
            continue
        if sha256_file(_image(card, ref["side"])) != ref.get("image_sha256"):
            rows.append({**_row_head(ref), "error": "scan file changed since verification", "compare": {}})
            continue
        m = measure(card, ref["side"])
        rows.append({**_row_head(ref), "version": m.get("version"), "compare": compare(ref, m)})
    return {"version": centering.VERSION, "at": time.time(), "rows": rows, "summary": summarize(rows)}


def _row_head(ref: dict) -> dict:
    return {k: ref.get(k) for k in ("card_id", "sku", "name", "side", "split", "reason", "source", "verified_at")}


def dumps(doc: dict) -> str:
    return json.dumps(doc, indent=1, default=float)
