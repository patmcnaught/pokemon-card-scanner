"""
eBay listing prices for liquidation, using TCGplayer market prices (via TCGCSV)
as the reference. eBay is the only selling marketplace; TCGplayer is used only
for identification and as a price reference.

Market price is an aggregate of TCGplayer sales, not an eBay sold comparable,
and this module never invents comparables. All fees and costs are settings
(defaults are assumptions to verify, not current eBay fees).

Net proceeds = price + shipping charged - eBay fees - shipping cost - supplies.
Recommendation: "individual" if net >= min_net, otherwise "lot" (worth
grouping) or "bulk".
"""

from __future__ import annotations

import math
import os
from dataclasses import asdict, dataclass

STRATEGIES = {"quick": 0.80, "balanced": 0.92, "max": 1.00}


@dataclass
class PricingSettings:
    strategy: str = os.getenv("PRICING_STRATEGY", "balanced")
    custom_percent: float | None = None
    fvf_percent: float = float(os.getenv("EBAY_FVF_PERCENT", "13.25"))
    per_order_fee: float = float(os.getenv("EBAY_PER_ORDER_FEE", "0.40"))
    shipping_charged: float = float(os.getenv("SHIPPING_CHARGED", "0.00"))
    shipping_cost: float = float(os.getenv("SHIPPING_COST", "1.00"))
    supplies: float = float(os.getenv("SUPPLIES_COST", "0.35"))   # sleeve, toploader, team bag, envelope
    min_price: float = float(os.getenv("MIN_PRICE", "0.99"))
    min_net: float = float(os.getenv("MIN_NET", "1.00"))
    lot_floor: float = float(os.getenv("LOT_FLOOR", "0.25"))       # below this market value: bulk
    high_value_review: float = float(os.getenv("HIGH_VALUE_REVIEW", "50"))


def _psych(price: float) -> float:
    """Round up to the next .49/.99 under $5, else to the next .99."""
    if price <= 0.99:
        return 0.99
    if price < 5:
        return round(math.ceil(price * 2 - 1e-9) / 2 - 0.01, 2)
    return round(math.ceil(price - 1e-9) - 0.01, 2)


def suggest(market: float | None, printing: str | None, printing_known: bool,
            s: PricingSettings | None = None, retrieved_at: str | None = None) -> dict:
    s = s or PricingSettings()
    if market is None:
        return {"source": "tcgcsv market", "market": None, "recommendation": "review",
                "reason": "no market price", "settings": asdict(s)}
    pct = s.custom_percent if s.custom_percent else STRATEGIES.get(s.strategy, STRATEGIES["balanced"])
    price = max(s.min_price, round(_psych(market * pct), 2))
    fees = round(price * s.fvf_percent / 100 + s.per_order_fee, 2)
    net = round(price + s.shipping_charged - fees - s.shipping_cost - s.supplies, 2)
    if market < s.lot_floor:
        rec = "bulk"
    elif net >= s.min_net:
        rec = "individual"
    else:
        rec = "lot"
    return {
        "source": "tcgcsv market",
        "retrieved_at": retrieved_at,
        "printing": printing,
        "printing_known": printing_known,
        "reference_condition": "Near Mint (TCGplayer market)",
        "comparable_count": None,           # not available from this source
        "confidence": "high" if printing_known else "medium",
        "currency": "USD",
        "market": market,
        "strategy": s.strategy if not s.custom_percent else f"custom {s.custom_percent:.0%}",
        "suggested_price": price,
        "estimated_fees": fees,
        "expected_net": net,
        "recommendation": rec,
        "high_value_review": market >= s.high_value_review,
        "assumptions": "fees, shipping and supplies are settings, not verified current eBay rates",
    }
