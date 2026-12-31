"""
Economic routing: what happens to each identified card, from its reference value and expected
net proceeds. Defaults (owner, milestone 6; all configurable in Settings):

  under $1          bulk (automatic)
  $1 to $3          lot consideration
  $3 to $10         individual listing if the expected net clears the minimum, else lot
  $10 to $50        priority individual listing
  $50 and more      mandatory detailed review (identity and printing confirmed by a person)

Never routed to bulk or lot automatically: cards whose identity is not resolved, cards whose
finish or edition is unknown while some possible printing is worth more than the bulk limit,
and cards with no market price. Confirmed reverse holos stay bulk-only. Every record and
photograph is kept whatever the route; bulk and lot cards do not ask for an individual
condition assessment unless the owner requests one.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional

from app.models import CardStatus

SETTINGS_KEY = "routing"

ROUTES = {
    "bulk": "Bulk",
    "lot": "Lot consideration",
    "individual": "Individual listing",
    "priority": "Priority individual listing",
    "detailed_review": "Detailed review (high value)",
    "hold_identification": "Identification needed",
    "hold_finish": "Finish or edition needed (could be a valuable variant)",
    "hold_variant": "Confirm the variant (a same-number collectible variant is worth more)",
    "hold_price": "No reliable price",
    "hold_image": "Scan or pairing problem",
    "removed": "Removed from storage",
}
LISTING_ROUTES = ("individual", "priority", "detailed_review")
FINAL_LOW_ROUTES = ("bulk", "lot")


@dataclass
class RoutingRules:
    bulk_below_usd: float = 1.0
    lot_below_usd: float = 3.0
    individual_below_usd: float = 10.0
    detailed_review_from_usd: float = 50.0
    min_individual_net_usd: float = 1.0       # $3 to $10 band: list individually only above this net
    bulk_value_per_card_usd: float = 0.03     # realizable estimate for bulk (an assumption, settable)
    lot_realization: float = 0.5              # share of reference value realized when sold in lots (assumption)

    @classmethod
    def load(cls, db) -> "RoutingRules":
        d = (db.get_setting(SETTINGS_KEY, None) if db else None) or {}
        return cls(**{k: float(v) for k, v in d.items() if k in cls.__dataclass_fields__})

    def save(self, db) -> None:
        db.set_setting(SETTINGS_KEY, asdict(self))

    def validate(self) -> None:
        if not (0 <= self.bulk_below_usd <= self.lot_below_usd <= self.individual_below_usd <= self.detailed_review_from_usd):
            raise ValueError("thresholds must increase: bulk <= lot <= individual <= detailed review")
        if not 0 <= self.lot_realization <= 1:
            raise ValueError("lot_realization must be between 0 and 1")


def _markets(product, printing: Optional[str]) -> list[float]:
    if not product:
        return []
    items = (product.printings or {}).items()
    return [v.get("market") for k, v in items if v.get("market") is not None and (printing is None or k == printing)]


def route(card, product, rules: RoutingRules, profile=None, catalog=None) -> dict:
    """Route for one card. product: the catalog product of its identification (or None).
    catalog: used to find same-number collectible variants (premium safeguard); without it the
    safeguard cannot run and bulk or lot routes are held unless a person confirmed the identity."""
    from app.services.pricing import suggest
    from app.services.variants import ORDINARY_REVERSE, ordinary_reverse, premium_siblings
    d = card.details or {}
    needs = set(d.get("needs") or [])
    confirmed = bool(d.get("identity_confirmed"))
    out = {"route": None, "reason": "", "value": None, "value_max": None, "expected_net": None,
           "condition_required": False, "safeguards": []}

    def done(r: str, reason: str, value=None, value_max=None, net=None):
        out.update(route=r, label=ROUTES[r], reason=reason, value=value, value_max=value_max, expected_net=net,
                   condition_required=r in LISTING_ROUTES or r == "hold_price" or bool(d.get("condition_requested")))
        return out

    def variant_conflict(ceiling: float) -> Optional[str]:
        """A same-number collectible variant worth at least `ceiling` (or unpriced) makes a bulk or
        lot route unsafe until a person has confirmed which product this is."""
        if confirmed:
            return None
        if catalog is None:
            return "same-number variants could not be checked (no catalog)"
        from app.services.premium import variant_family
        # same-set parallels and same-card special releases in other sets (milestone 11)
        sibs = variant_family(catalog, product, profile)
        unpriced = [x for x in sibs if x["max_price"] is None and x["marker"]]
        if unpriced:
            return f"a same-number variant ({unpriced[0]['name']}) has no price"
        top = max((x for x in sibs if x["max_price"] is not None), key=lambda x: x["max_price"], default=None)
        if top and top["max_price"] >= ceiling:
            return f"a same-number variant ({top['name']}) is worth up to ${top['max_price']:.2f}"
        return None

    if d.get("removed"):
        return done("removed", "removed from storage")
    if card.status in (CardStatus.QUARANTINED, CardStatus.MISSING_SCAN):
        return done("hold_image", card.error or "scan or pairing problem")
    if card.status != CardStatus.MATCHED or {"product", "printing"} & needs:
        return done("hold_identification", "identity not resolved: never routed to bulk automatically")
    printing = d.get("printing")
    if not product:
        return done("hold_price", "catalog product unavailable: no reference price")
    # owner rule: confirmed ORDINARY reverse holos go to bulk. Premium parallels (patterns, stamps,
    # promos, special sets) are excluded; a same-number variant worth more holds the card instead.
    if profile is not None and getattr(profile, "route_reverse_holo_to_bulk", False) and printing \
            and ORDINARY_REVERSE.match(printing):
        eligible, why = ordinary_reverse(product, printing)
        if eligible:
            vals = _markets(product, printing)
            if not vals:
                return done("hold_price", f"no market price for the {printing} printing (not bulked without a price)")
            conflict = variant_conflict(rules.bulk_below_usd)
            if conflict:
                return done("hold_variant", f"reverse holo, but {conflict}: confirm which card this is", vals[0], vals[0])
            return done("bulk", "routed to bulk: ordinary reverse holos are not listed individually "
                                "(collection profile setting)", vals[0], vals[0])
        out["safeguards"].append(f"reverse-holo bulk rule not applied: {why}")
    if printing:
        vals = _markets(product, printing)
        if not vals:
            return done("hold_price", f"no market price for the {printing} printing")
        v = vals[0]
        vmax = v
    else:
        vals = _markets(product, None)
        if not vals or len(vals) < len(product.printings or {}):
            return done("hold_price", "a possible printing has no market price")
        v, vmax = min(vals), max(vals)
        if vmax >= rules.bulk_below_usd:
            return done("hold_finish", f"finish unknown: printings worth ${v:.2f} to ${vmax:.2f}", v, vmax)
    net = suggest(v, printing, bool(printing)).get("expected_net")
    if vmax < rules.bulk_below_usd:
        conflict = variant_conflict(rules.bulk_below_usd)
        if conflict:
            return done("hold_variant", f"worth ${vmax:.2f}, but {conflict}: confirm which card this is", v, vmax, net)
        return done("bulk", f"worth ${vmax:.2f} (under ${rules.bulk_below_usd:g})", v, vmax, net)
    lot_reason = None
    if v < rules.lot_below_usd:
        lot_reason = f"worth ${v:.2f} (${rules.bulk_below_usd:g} to ${rules.lot_below_usd:g}): lot"
    elif v < rules.individual_below_usd and not (net is not None and net >= rules.min_individual_net_usd):
        lot_reason = (f"worth ${v:.2f} but expected net ${net if net is not None else 0:.2f} is under "
                      f"${rules.min_individual_net_usd:g}: lot")
    if lot_reason:
        conflict = variant_conflict(max(rules.lot_below_usd, v))
        if conflict:
            return done("hold_variant", f"worth ${v:.2f}, but {conflict}: confirm which card this is", v, vmax, net)
        return done("lot", lot_reason, v, vmax, net)
    if v < rules.individual_below_usd:
        return done("individual", f"worth ${v:.2f}, expected net ${net:.2f}", v, vmax, net)
    if v < rules.detailed_review_from_usd:
        return done("priority", f"worth ${v:.2f}: priority listing", v, vmax, net)
    return done("detailed_review", f"worth ${v:.2f}: detailed review required (identity, printing, condition)", v, vmax, net)


def realizable(r: dict, rules: RoutingRules) -> Optional[float]:
    """Estimated realizable net for the route (an estimate from reference prices and the
    routing assumptions, never an eBay valuation)."""
    if r.get("route") == "bulk":
        return rules.bulk_value_per_card_usd
    if r.get("route") == "lot":
        return round((r.get("value") or 0) * rules.lot_realization, 2)
    if r.get("route") in LISTING_ROUTES:
        return r.get("expected_net")
    return None
