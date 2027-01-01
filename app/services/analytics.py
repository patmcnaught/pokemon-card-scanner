"""Collection intelligence (milestone 11): one pass over the inventory with the shared valuation
service, cached until the inventory changes, with every metric drillable to its cards.

Values follow app/services/valuation.py: owned reference value counts only resolved cards (identity
and printing known); held cards show their floor separately; candidate ranges are review
information and never added to a total. Reference values are catalog market prices, not proceeds;
the net estimate uses the existing routing assumptions and is labelled an estimate."""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from typing import Optional

TOP_N = 25
CONDITION_ORDER = ("NM", "LP", "MP", "HP", "DMG")


def _set_sizes(catalog, set_names) -> dict:
    """Set size from the catalog: the printed total when the set's numbers carry one (the most
    common total), else None (completion is not shown for such sets)."""
    out = {}
    con = getattr(catalog, "con", None)
    if con is None:
        return out
    for s in set_names:
        try:
            rows = con.execute("SELECT number_total, COUNT(*) FROM products WHERE set_name=? AND number_total IS NOT NULL "
                               "AND number_total != '' GROUP BY number_total ORDER BY COUNT(*) DESC LIMIT 1", (s,)).fetchall()
        except Exception:
            rows = []
        tot = rows[0][0] if rows else None
        out[s] = int(tot) if tot and str(tot).isdigit() else None
    return out


def compute(db, catalog, force: bool = False) -> dict:
    """The analytics document and its drill-down index, reused until the inventory changes (and
    for up to 5 s while cards are being processed)."""
    from app.services import doc_cache

    def make():
        t0 = time.time()
        doc = _compute(db, catalog)
        doc["computed_seconds"] = round(time.time() - t0, 3)
        doc["computed_at"] = time.time()
        return doc
    return doc_cache.get("analytics", db, make, max_stale=5.0, force=force, background=True)


def _compute(db, catalog) -> dict:  # noqa: C901 - one pass, many small tallies
    from app.services import collection_profile as cp
    from app.services import grading, premium, valuation
    from app.services.review import Economics, question
    from app.services.routing import LISTING_ROUTES, RoutingRules
    rules, profile, econ = RoutingRules.load(db), cp.load(db), Economics.load(db)
    cards = [c for c in db.get_all_cards(limit=10 ** 9) if not (c.details or {}).get("removed")]
    reserved = db.reservations() if hasattr(db, "reservations") else {}
    profiles, gset, gthr = grading.load_profiles(db), grading.GradingSettings.load(db), econ.grading_usd
    summ = valuation.summarize(cards, catalog, rules, profile, econ)
    per = summ.pop("_per_card")
    idx: dict[str, list] = defaultdict(list)       # drill-down: metric key -> card ids
    rows: dict[str, dict] = {}
    by_product = defaultdict(list)
    by_set = {}
    rarity = Counter()
    cond = Counter()
    bands = Counter()
    routes = Counter()
    for c in cards:
        d = c.details or {}
        v = per.get(c.id) or {}
        pid = c.catalog_entry.product_id if c.catalog_entry else None
        product = catalog.get(pid) if (catalog and pid) else None
        name = (c.identification.name if c.identification else None) or (d.get("base_identity") or {}).get("name")
        sset = c.catalog_entry.set_name if c.catalog_entry else None
        ref = v.get("reference")
        row = {"id": c.id, "sku": c.sku, "name": name, "set": sset, "number": c.catalog_entry.number if c.catalog_entry else None,
               "product_id": pid, "rarity": product.rarity if product else None, "printing": d.get("printing"),
               "condition": c.condition.value if d.get("condition_reviewed") else None,
               "route": v.get("route"), "category": v.get("category"), "reference": ref, "floor": v.get("floor"),
               "confirmed": bool(d.get("identity_confirmed")), "slot": [c.box, c.row, c.position]}
        rows[c.id] = row
        idx["all"].append(c.id)
        if pid:
            by_product[pid].append(c.id)
        # set (resolved and unresolved cards both count as cards; value only from resolved)
        skey = sset or "unidentified"
        s = by_set.setdefault(skey, {"set": skey, "cards": 0, "products": set(), "numbers": set(), "reference_value": 0.0})
        s["cards"] += 1
        if pid:
            s["products"].add(pid)
            if c.catalog_entry.number:
                s["numbers"].add(re.sub(r"^0+(?=\d)", "", str(c.catalog_entry.number).split("/")[0]))
        if v.get("category") == "resolved":
            s["reference_value"] += ref or 0
        idx[f"set:{skey}"].append(c.id)
        rk = (product.rarity if product else None) or "unknown"
        rarity[rk] += 1
        idx[f"rarity:{rk}"].append(c.id)
        ck = row["condition"] or "not reviewed"
        cond[ck] += 1
        idx[f"condition:{ck}"].append(c.id)
        bk = valuation._band(ref) if v.get("category") == "resolved" and ref is not None else "unknown"
        bands[bk] += 1
        idx[f"value:{bk}"].append(c.id)
        rt = v.get("route") or "none"
        rg = ("individual" if rt in LISTING_ROUTES else rt if rt in ("bulk", "lot") else "held")
        routes[rg] += 1
        idx[f"route:{rg}"].append(c.id)
        # exceptions that need a person
        try:
            q = question(c, catalog)["kind"]
        except Exception:
            q = "unknown"
        if q in ("candidates", "search", "edition", "image", "confirm", "condition") or (q == "finish" and rt not in ("bulk", "lot")):
            idx["needs_review"].append(c.id)
        # potentially valuable and unresolved (never double counted: a flag, not a value)
        if product is not None and v.get("category") != "resolved":
            st = premium.printing_status(c, product, catalog, profile)
            if premium.potentially_valuable(st, rules.individual_below_usd):
                idx["valuable_unresolved"].append(c.id)
                row["value_ceiling"] = st.get("value_ceiling")
                row["premium"] = st.get("premium_labels")
        elif product is None and (d.get("candidates") or []):
            top = max((x.get("price_max") or x.get("market") or 0) for x in d["candidates"][:5])
            if top >= rules.individual_below_usd:
                idx["valuable_unresolved"].append(c.id)
                row["value_ceiling"] = top
        if v.get("category") == "resolved" and d.get("identity_confirmed"):
            idx["confirmed_priced"].append(c.id)
        try:
            g = grading.classify(c, profiles, gset, gthr) if c.path else {"class": None}
        except Exception:
            g = {"class": None}
        if g.get("class") in ("strong", "borderline"):
            idx[f"grading:{g['class']}"].append(c.id)
        if c.id in reserved:
            idx["grading:set_aside"].append(c.id)
    # duplicates: copies of one catalog product beyond the first; duplicate value counts only
    # resolved copies and keeps the most valuable copy out
    dup_cards, dup_value, dup_products = 0, 0.0, 0
    dup_rows = []
    for pid, ids in by_product.items():
        if len(ids) < 2:
            continue
        dup_products += 1
        dup_cards += len(ids) - 1
        vals = sorted(((rows[i]["reference"] or 0) if rows[i]["category"] == "resolved" else None) for i in ids
                      if rows[i]["category"] == "resolved")
        extra = sum(vals[:-1]) if len(vals) > 1 else 0.0
        dup_value += extra
        idx["duplicates"].extend(ids)
        dup_rows.append({"product_id": pid, "name": rows[ids[0]]["name"], "set": rows[ids[0]]["set"], "copies": len(ids),
                         "duplicate_value": round(extra, 2)})
    sizes = _set_sizes(catalog, [k for k in by_set if k != "unidentified"])
    sets = []
    for k, s in by_set.items():
        size = sizes.get(k)
        owned = len(s["numbers"])
        sets.append({"set": k, "cards": s["cards"], "unique_products": len(s["products"]),
                     "reference_value": round(s["reference_value"], 2), "set_size": size,
                     "completion_pct": round(100 * min(owned, size) / size, 1) if size else None,
                     "key": f"set:{k}"})
    sets.sort(key=lambda x: (-x["cards"], x["set"]))
    top = sorted((rows[i] for i in idx["confirmed_priced"]), key=lambda r: -(r["reference"] or 0))[:TOP_N]
    val_un = sorted((rows[i] for i in idx["valuable_unresolved"]), key=lambda r: -(r.get("value_ceiling") or 0))[:TOP_N]
    total = len(cards)
    doc = {
        "totals": {"physical_cards": total, "unique_products": len(by_product),
                   "identified_cards": sum(len(v) for v in by_product.values()),
                   "duplicate_copies": dup_cards, "duplicated_products": dup_products,
                   "duplicate_value_usd": round(dup_value, 2),
                   "needs_review": len(idx["needs_review"]), "valuable_unresolved": len(idx["valuable_unresolved"]),
                   "grading_strong": len(idx["grading:strong"]), "grading_borderline": len(idx["grading:borderline"]),
                   "grading_set_aside": len(idx["grading:set_aside"])},
        "value": {k: summ[k] for k in ("reference_value_usd", "reference_value_cards", "estimated_realizable_net_usd",
                                        "held_minimum_usd", "held_minimum_cards", "unpriced_cards", "review_speculative")},
        "distribution": {"individual": routes["individual"], "lot": routes["lot"], "bulk": routes["bulk"], "held": routes["held"],
                         "individual_reference_usd": summ["individual_listing"]["reference_value"],
                         "individual_expected_net_usd": summ["individual_listing"]["expected_net"],
                         "lot_reference_usd": summ["lot"]["reference_value"], "lot_realizable_usd": summ["lot"]["realizable"],
                         "bulk_realizable_usd": summ["bulk"]["realizable"]},
        "by_set": sets,
        "by_rarity": [{"rarity": k, "cards": n, "key": f"rarity:{k}"} for k, n in rarity.most_common()],
        "by_condition": [{"condition": k, "cards": cond[k], "key": f"condition:{k}"}
                         for k in list(CONDITION_ORDER) + ["not reviewed"] if cond.get(k)],
        "by_value": [{"band": k, "cards": bands.get(k, 0), "key": f"value:{k}"}
                     for k in ("$50 and more", "$10 to $50", "$3 to $10", "$1 to $3", "under $1", "unknown")],
        "duplicates": sorted(dup_rows, key=lambda r: (-r["copies"], -(r["duplicate_value"])))[:100],
        "top_confirmed": top, "valuable_unresolved": val_un,
        "notes": {"reference": "Catalog market prices (TCGplayer snapshot) of resolved cards only; not proceeds.",
                  "net": "Estimate from the routing assumptions (fees, shipping, lot share, bulk rate); not guaranteed.",
                  "held": "Held cards are not in the total; their lowest possible value is shown separately.",
                  "valuable_unresolved": f"Unresolved cards whose plausible printings include a premium variant or one worth "
                                         f"${rules.individual_below_usd:g} or more. A flag, never added to a total.",
                  "duplicates": "Copies of one catalog product beyond the first; duplicate value excludes the most "
                                "valuable copy and counts resolved copies only.",
                  "completion": "Distinct collector numbers owned out of the printed set total (secret rares beyond the "
                                "total count toward the total, capped at 100%)."},
    }
    doc["_index"] = {k: v for k, v in idx.items()}
    doc["_rows"] = rows
    return doc


def public(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if not k.startswith("_")}


def drill(doc: dict, key: str, offset: int = 0, limit: int = 100, sort: str = "value") -> dict:
    ids = doc["_index"].get(key)
    if ids is None:
        raise KeyError(key)
    rows = [doc["_rows"][i] for i in ids]
    if sort == "value":
        rows.sort(key=lambda r: -((r.get("reference") or r.get("value_ceiling") or r.get("floor") or 0)))
    elif sort == "name":
        rows.sort(key=lambda r: (r.get("name") or "", r.get("set") or ""))
    elif sort == "slot":
        rows.sort(key=lambda r: tuple(x or 0 for x in r["slot"]))
    limit = max(1, min(500, limit))
    return {"key": key, "total": len(rows), "offset": offset, "limit": limit, "rows": rows[offset:offset + limit]}
