"""
Printing and product classification for routing safeguards (milestone 7, priority 0).

The catalog (TCGCSV) has only seven printing names (Normal, Holofoil, Reverse Holofoil, 1st
Edition, ...). Premium parallels are separate products, recognisable by their product name
(Master Ball Pattern, Poke Ball Pattern, stamped, Cosmos or Cracked Ice holo, Prerelease,
League, Championship, Pokemon Center, ...) or by a special set (promos, collections). So a
printing name alone ("Reverse Holofoil") never decides; product metadata is always checked too.

  ordinary_reverse(product, printing)   only a plain "Reverse Holofoil" printing of a product
                                         with no variant marker in a regular set
  premium_siblings(catalog, product)    other products with the same set and collector number
                                         (pattern, stamped and other parallels), with prices
"""

from __future__ import annotations

import re
from typing import Optional

# Product-name markers of collectible variants. A plain number in brackets ("Pikachu (12)")
# only tells same-named cards apart and is not a variant marker.
VARIANT_MARKER = re.compile(
    r"(?i)\((?!\d+\)$)[^)]*\)|ball pattern|energy symbol|stamp|prerelease|staff|league|championship|"
    r"pokemon center|cosmos|cracked ice|mirror|galaxy|holiday|prize pack|play! pok|trick or trade|"
    r"\bpromo\b|celebration|anniversary|1st edition|shadowless|error|alternate|full art|secret")
SPECIAL_SET = re.compile(
    r"(?i)promo|collection|exclusive|celebration|championship|league|prize pack|trick or trade|holiday|"
    r"jumbo|deck|kit|miscellaneous|mcdonald|burger king|world")
ORDINARY_REVERSE = re.compile(r"(?i)^\s*reverse holo(foil)?\s*$")


def variant_marker(product) -> Optional[str]:
    if product is None:
        return None
    m = VARIANT_MARKER.search(product.name or "")
    return m.group(0) if m else None


def ordinary_reverse(product, printing: Optional[str]) -> tuple[bool, str]:
    """(eligible, reason). Eligible only for a plain Reverse Holofoil printing of a product with
    no variant marker in a regular set."""
    if not printing or not ORDINARY_REVERSE.match(printing):
        return False, f"printing {printing!r} is not an ordinary reverse holo"
    if product is None:
        return False, "catalog product unknown"
    mk = variant_marker(product)
    if mk:
        return False, f"collectible variant ({mk.strip('()')})"
    if SPECIAL_SET.search(product.set_name or ""):
        return False, f"special set ({product.set_name})"
    return True, "ordinary reverse holo"


def max_price(product) -> Optional[float]:
    vals = [v.get("market") for v in (getattr(product, "printings", None) or {}).values() if v.get("market") is not None]
    return max(vals) if vals else None


def premium_siblings(catalog, product) -> list[dict]:
    """Other products in the same set with the same collector number (patterned, stamped or
    other parallels of this card), with their highest market price (None when unpriced)."""
    if catalog is None or product is None or not getattr(product, "number_left", None):
        return []
    try:
        same = catalog.by_number(product.number_left, product.number_total)
    except Exception:
        return []
    out = []
    for p in same:
        if p.product_id == product.product_id or p.set_name != product.set_name:
            continue
        out.append({"product_id": p.product_id, "name": p.name, "max_price": max_price(p),
                    "marker": variant_marker(p)})
    return out
