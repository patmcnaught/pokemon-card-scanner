"""
The one valuation service (milestone 7, priority 1). Every value the application shows
(dashboards, inventory and batch summaries, reports) comes from card_value() and summarize().

Categories per card (removed cards are excluded):

  resolved      identity and printing known, priced: route is a listing route, lot or bulk.
                Counts in the owned reference value and in the realizable estimate.
  held_priced   identified but not resolved for valuation (finish unknown, which variant, ...):
                only its floor (lowest possible printing) is shown, separately; never in the
                owned reference value.
  unpriced      unidentified, image problem, or no catalog price: no value.

Speculative values (the range over unconfirmed candidates) are review information only, under
"review_speculative", and are never added to an owned total.

Reference values are TCGplayer market prices from the catalog snapshot (Near Mint, catalog
reference), not eBay valuations. Realizable net is an estimate (routing.realizable). eBay
valuation and realized proceeds stay None until eBay data exists.
"""

from __future__ import annotations

from typing import Optional

from app.models import CardStatus

RESOLVED_ROUTES = {"individual", "priority", "detailed_review", "bulk", "lot"}
FLOOR_ROUTES = {"hold_finish", "hold_variant"}


def card_value(card, catalog, rules, profile, econ=None) -> dict:
    """Valuation of one card under the shared definitions."""
    from app.services import routing
    from app.services.review import Economics, value_range
    d = card.details or {}
    product = catalog.get(card.catalog_entry.product_id) if (catalog and card.catalog_entry) else None
    r = d.get("route") or routing.route(card, product, rules, profile, catalog)
    rt = r.get("route")
    out = {"route": rt, "category": "unpriced", "reference": None, "realizable": None, "floor": None,
           "speculative_min": None, "speculative_max": None, "confirmed_listing": None, "route_info": r}
    if rt in RESOLVED_ROUTES and r.get("value") is not None:
        out.update(category="resolved", reference=r["value"], realizable=routing.realizable(r, rules))
        if rt in routing.LISTING_ROUTES and d.get("identity_confirmed") and d.get("condition_reviewed") \
                and card.price_cents:
            out["confirmed_listing"] = card.price_cents / 100
        return out
    if rt in FLOOR_ROUTES and r.get("value") is not None:
        out.update(category="held_priced", floor=r["value"])
    try:
        vr = value_range(card, catalog, econ or Economics())
    except Exception:
        vr = {"min": None, "max": None}
    out.update(speculative_min=vr.get("min"), speculative_max=vr.get("max"))
    return out


def _band(v: float) -> str:
    return ("under $1" if v < 1 else "$1 to $3" if v < 3 else "$3 to $10" if v < 10 else
            "$10 to $50" if v < 50 else "$50 and more")


def summarize(cards, catalog, rules, profile, econ=None) -> dict:
    """Totals under the shared definitions. by_set and by_batch reconcile to reference_value_usd."""
    from app.services import routing
    r2 = lambda x: round(x, 2)
    t = {"reference": 0.0, "resolved": 0, "realizable": 0.0, "floor": 0.0, "floor_cards": 0, "unpriced": 0,
         "spec_min": 0.0, "spec_max": 0.0, "spec_cards": 0, "confirmed": 0.0}
    routes = {"listing": {"cards": 0, "reference_value": 0.0, "expected_net": 0.0},
              "bulk": {"cards": 0, "reference_value": 0.0, "realizable": 0.0},
              "lot": {"cards": 0, "reference_value": 0.0, "realizable": 0.0},
              "hold": {"cards": 0, "by_reason": {}}}
    by_set: dict[str, dict] = {}
    by_batch: dict[str, dict] = {}
    bands = {"under $1": 0, "$1 to $3": 0, "$3 to $10": 0, "$10 to $50": 0, "$50 and more": 0, "unknown": 0}
    per_card = {}
    for c in cards:
        if (c.details or {}).get("removed"):
            continue
        v = card_value(c, catalog, rules, profile, econ)
        per_card[c.id] = v
        r = v["route_info"]
        rt = v["route"]
        bb = by_batch.setdefault(c.batch_id or "none", {"batch": c.batch_id, "cards": 0, "reference_value": 0.0,
                                                         "realizable_net": 0.0, "held": 0})
        bb["cards"] += 1
        if v["category"] == "resolved":
            ref = v["reference"]
            t["reference"] += ref
            t["resolved"] += 1
            t["realizable"] += v["realizable"] or 0
            t["confirmed"] += v["confirmed_listing"] or 0
            bb["reference_value"] += ref
            bb["realizable_net"] += v["realizable"] or 0
            key = c.catalog_entry.set_name if c.catalog_entry else "unidentified"
            s = by_set.setdefault(key, {"set": key, "cards": 0, "reference_value": 0.0})
            s["cards"] += 1
            s["reference_value"] += ref
            bands[_band(ref)] += 1
            if rt in routing.LISTING_ROUTES:
                routes["listing"]["cards"] += 1
                routes["listing"]["reference_value"] += ref
                routes["listing"]["expected_net"] += r.get("expected_net") or 0
            else:
                routes[rt]["cards"] += 1
                routes[rt]["reference_value"] += ref
                routes[rt]["realizable"] += v["realizable"] or 0
        else:
            bands["unknown"] += 1
            bb["held"] += 1
            if rt and rt != "removed":
                routes["hold"]["cards"] += 1
                lab = r.get("label", rt)
                routes["hold"]["by_reason"][lab] = routes["hold"]["by_reason"].get(lab, 0) + 1
            if v["category"] == "held_priced":
                t["floor"] += v["floor"]
                t["floor_cards"] += 1
            else:
                t["unpriced"] += 1
            if v["speculative_max"] is not None:
                t["spec_min"] += v["speculative_min"] or 0
                t["spec_max"] += v["speculative_max"]
                t["spec_cards"] += 1
    rd = lambda dct: {k: r2(x) if isinstance(x, float) else x for k, x in dct.items()}
    return {
        "reference_value_usd": r2(t["reference"]), "reference_value_cards": t["resolved"],
        "estimated_realizable_net_usd": r2(t["realizable"]),
        "confirmed_listing_value_usd": r2(t["confirmed"]),
        "individual_listing": rd(routes["listing"]), "bulk": rd(routes["bulk"]), "lot": rd(routes["lot"]),
        "held": routes["hold"],
        "held_minimum_usd": r2(t["floor"]), "held_minimum_cards": t["floor_cards"], "unpriced_cards": t["unpriced"],
        "review_speculative": {"cards": t["spec_cards"], "min_usd": r2(t["spec_min"]), "max_usd": r2(t["spec_max"]),
                               "note": "range over unconfirmed candidates and printings of held cards; review "
                                       "information only, not owned inventory value"},
        "by_set": sorted((rd(x) for x in by_set.values()), key=lambda x: -x["reference_value"]),
        "by_batch": sorted((rd(x) for x in by_batch.values()), key=lambda x: str(x["batch"])),
        "value_bands": bands,
        "ebay_valuation_usd": None, "realized_proceeds_usd": None,
        "_per_card": per_card,
    }


def definitions(rules) -> dict:
    return {
        "reference": "TCGplayer market prices from the catalog snapshot (not eBay sold prices); only cards whose "
                     "identity and printing are resolved",
        "realizable": "estimate: listing routes use expected net after fees and shipping; lots at "
                      f"{rules.lot_realization:.0%} of reference; bulk at ${rules.bulk_value_per_card_usd:.2f} per card",
        "held_minimum": "lowest possible value of identified cards still waiting on finish or variant; not in the total",
        "confirmed_listing": "listing prices of cards with confirmed identity and reviewed condition",
        "speculative": "review information only: range over unconfirmed candidates",
        "ebay": "no eBay valuation or sales yet",
    }
