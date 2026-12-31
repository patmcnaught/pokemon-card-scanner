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
validation references only to report on it. Splits are per physical card, not per scan: the
front, the back and every rescan of one card share a group and always share a split, so tuning
on one of them cannot leak into the validation of another. The default group is the catalog
product (every copy and rescan of an identified card; conservative: different copies of one
product also share a split), else the inventory record (front and back). When identity is
uncertain (an unidentified rescan) a person names the group explicitly. A new group's split is
chosen once from a hash of the group key (VALIDATION_SHARE of groups); a person can move a whole
group; the software never splits a group.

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


def group_key(card_id: str, product_id=None, explicit: Optional[str] = None) -> tuple[str, str]:
    """(group key, source) of the physical card a reference belongs to."""
    if explicit and str(explicit).strip():
        return f"manual:{str(explicit).strip()}", "manual"
    if product_id:
        return f"product:{product_id}", "catalog product"
    return f"card:{card_id}", "inventory record"


def card_group(card, explicit: Optional[str] = None) -> tuple[str, str]:
    pid = getattr(getattr(card, "catalog_entry", None), "product_id", None)
    return group_key(card.id, pid, explicit)


def split_for_group(key: str) -> str:
    return split_for(hashlib.sha256(key.encode()).hexdigest())


def assign_split(db, ref: dict, requested: Optional[str] = None, existing: Optional[dict] = None,
                 incoming: Optional[str] = None) -> dict:
    """Give ref the split of its group. requested (a person's choice) moves the whole group;
    otherwise the group's current split wins, then the reference's own earlier split in the
    same group, then an imported split, then the group hash. Returns what changed."""
    others = db.group_splits(ref["group"], exclude=(ref["card_id"], ref["side"]))
    moved = 0
    if requested:
        if requested not in SPLITS:
            raise ValueError("split must be development or validation")
        ref["split"] = requested
        if others - {requested}:
            moved = db.set_group_split(ref["group"], requested, "a person moved the whole physical card")
    elif others:
        ref["split"] = "development" if len(others) > 1 else next(iter(others))
    elif existing and existing.get("group") == ref["group"] and existing.get("split") in SPLITS:
        ref["split"] = existing["split"]
    elif incoming in SPLITS:
        ref["split"] = incoming
    else:
        ref["split"] = split_for_group(ref["group"])
    return {"split": ref["split"], "moved_in_group": moved}


def regroup(db, card_ids: list[str], group: Optional[str], split: Optional[str] = None) -> dict:
    """Put the references of these cards (both sides) into one explicit group (group None: back
    to each card's default group). The group ends up in one split: a person's split if given,
    else the split already shared by all of them, else development when they disagree (some
    may already have been used for tuning)."""
    if split is not None and split not in SPLITS:
        raise ValueError("split must be development or validation")
    refs = [r for r in db.references() if r["card_id"] in set(card_ids)]
    if not refs:
        raise LookupError("no references for these cards")
    keys = set()
    for r in refs:
        card = db.get_card(r["card_id"])
        key, src = card_group(card, group) if card else group_key(r["card_id"], None, group)
        r.update(group=key, group_source=src)
        keys.add(key)
    out = {"groups": sorted(keys), "references": len(refs), "moved": 0}
    for key in keys:
        members = [r for r in refs if r["group"] == key]
        current = {r["split"] for r in members} | db.group_splits(key)
        target = split or (next(iter(current)) if len(current) == 1 else "development")
        for r in members:
            if r["split"] != target:
                r["split_changed"] = {"from": r["split"], "reason": "regrouped: a group has one split"}
                r["split"] = target
                out["moved"] += 1
            db.put_reference(r)
        out["moved"] += db.set_group_split(key, target, "regrouped: a group has one split")
    return out


def _image(card, side: str):
    return card.path if side == "front" else card.back_path


def build_reference(card, side: str, reason: str, note: Optional[str] = None, split: Optional[str] = None,
                    verified_by: Optional[str] = None, existing: Optional[dict] = None,
                    group: Optional[str] = None, sibling: Optional[dict] = None) -> dict:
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
    # keep an explicit group already given to this card unless a new one is named
    # (or to the card's other side: sibling)
    keep = next((r.get("group") for r in (existing, sibling) if r and r.get("group_source") == "manual"), None)
    gkey, gsrc = card_group(card, group or (keep[len("manual:"):] if keep else None))
    return {"format_version": FORMAT_VERSION, "card_id": card.id, "sku": card.sku, "name": name, "side": side,
            "image_sha256": sha, "image_file": Path(_image(card, side) or "").name or None,
            "group": gkey, "group_source": gsrc,
            "split": split or (existing or {}).get("split") or split_for_group(gkey),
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
    stored, unmatched, regrouped = 0, [], 0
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
        explicit = ref["group"][len("manual:"):] if ref.get("group_source") == "manual" and ref.get("group") else None
        gkey, gsrc = card_group(card, explicit)
        r = {**ref, "card_id": card.id, "group": gkey, "group_source": gsrc, "imported_at": time.time()}
        before = ref.get("split")
        assign_split(db, r, existing=db.get_reference(card.id, side), incoming=before)
        if before in SPLITS and r["split"] != before:
            r["split_changed"] = {"from": before, "reason": "imported into a physical card group with the other split"}
            regrouped += 1
        db.put_reference(r)
        stored += 1
    return {"stored": stored, "unmatched": unmatched, "split_changed_to_match_group": regrouped}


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
    return {k: ref.get(k) for k in ("card_id", "sku", "name", "side", "split", "reason", "source", "verified_at",
                                    "group", "group_source")}


def dumps(doc: dict) -> str:
    return json.dumps(doc, indent=1, default=float)
