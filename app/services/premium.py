"""Premium card and variant protection (milestone 11).

Two different questions are kept apart:
  product   which catalog card this is (name, set, number)
  printing  which physical printing of it (finish, stamp, pattern, edition), which may be a
            separate catalog product in another set (Cosmos Holo blister exclusives, prerelease
            and Pokémon Center stamps, Prize Pack, Classic Collection reprints)

Everything here comes from catalog metadata (rarity, product name, set, printings, reference
prices). Nothing is read from the image: foil, texture and patterns are not detected
automatically (no calibrated evidence exists), so a tag such as "textured" means "this rarity
is usually textured", never "the scan shows texture"."""

from __future__ import annotations

import re
from typing import Optional

from app.services.variants import SPECIAL_SET, VARIANT_MARKER, max_price, variant_marker

# rarity names (TCGplayer) that mark cards worth protecting
RARITY_TAGS = [
    (re.compile(r"(?i)special illustration"), "special_illustration_rare"),
    (re.compile(r"(?i)^illustration rare"), "illustration_rare"),
    (re.compile(r"(?i)hyper rare|gold|rainbow"), "gold_hyper_rare"),
    (re.compile(r"(?i)secret"), "secret_rare"),
    (re.compile(r"(?i)ultra rare|double rare|full art|ace spec|shiny|amazing|radiant|prism|legend|break|"
                r"star|crystal|prime|lv\.?x|trainer gallery|character|mega attack|futuristic|pikachu rare"), "ultra_rare"),
]
NAME_TAGS = [
    (re.compile(r"(?i)master ball pattern"), "master_ball_pattern"),
    (re.compile(r"(?i)poke ?ball pattern|pok[eé] ball pattern"), "poke_ball_pattern"),
    (re.compile(r"(?i)energy symbol pattern"), "energy_pattern"),
    (re.compile(r"(?i)pokemon center|pokémon center"), "pokemon_center"),
    (re.compile(r"(?i)stamp|prerelease|staff|league|championship|winner|play! pok"), "stamped"),
    (re.compile(r"(?i)1st edition"), "first_edition"),
    (re.compile(r"(?i)shadowless"), "shadowless"),
    (re.compile(r"(?i)error|misprint|no symbol|missing"), "error_print"),
    (re.compile(r"(?i)alternate art|alt art"), "alternate_art"),
    (re.compile(r"(?i)cosmos|cracked ice|mirror|galaxy"), "special_holo"),
]
TEXTURED_RARITIES = re.compile(r"(?i)special illustration|hyper rare|ultra rare|secret|full art|illustration rare")
LABELS = {
    "special_illustration_rare": "Special Illustration Rare", "illustration_rare": "Illustration Rare",
    "gold_hyper_rare": "Gold or Hyper Rare", "secret_rare": "Secret Rare", "ultra_rare": "Ultra Rare or special rarity",
    "master_ball_pattern": "Master Ball pattern", "poke_ball_pattern": "Poké Ball pattern", "energy_pattern": "Energy pattern",
    "pokemon_center": "Pokémon Center exclusive", "stamped": "Promotional stamp", "first_edition": "1st Edition",
    "shadowless": "Shadowless", "error_print": "Error or unusual printing", "alternate_art": "Alternate art",
    "special_holo": "Special holo pattern", "promo": "Promo", "reverse_holo": "Reverse holo printing",
    "textured_rarity": "Rarity usually textured (not verified from the scan)",
}


def base_name(name: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", (name or "").split(" - ")[0]).strip().lower()


def tags(product, printing: Optional[str] = None) -> list[str]:
    """Premium tags of a catalog product (and printing), from metadata only."""
    if product is None:
        return []
    out = []
    rar = product.rarity or ""
    for rx, t in RARITY_TAGS:
        if rx.search(rar):
            out.append(t)
            break
    for rx, t in NAME_TAGS:
        if rx.search(product.name or "") and t not in out:
            out.append(t)
    if re.search(r"(?i)promo", rar) or re.search(r"(?i)promo", product.set_name or ""):
        out.append("promo")
    prs = list((getattr(product, "printings", None) or {}))
    if any(re.search(r"(?i)1st edition", p) for p in prs) and "first_edition" not in out and \
            (printing is None or re.search(r"(?i)1st edition", printing)):
        out.append("first_edition")
    if printing and re.search(r"(?i)reverse", printing):
        out.append("reverse_holo")
    if TEXTURED_RARITIES.search(rar):
        out.append("textured_rarity")
    return out


def variant_family(catalog, product, profile=None, limit: int = 12) -> list[dict]:
    """Plausible other printings of this card that are separate catalog products: same set and
    number (patterns, stamps), and the same card name and number in another set when that set
    or product is a special release (blister and deck exclusives, prerelease, Pokémon Center,
    Prize Pack, Classic Collection). Products the owner's collection profile excludes are left
    out. Each entry has its reference price range and premium tags."""
    if catalog is None or product is None or not getattr(product, "number_left", None):
        return []
    try:
        same = catalog.by_number(product.number_left, product.number_total)
    except Exception:
        return []
    base = base_name(product.name)
    out = []
    for p in same:
        if p.product_id == product.product_id or p.language != product.language:
            continue
        same_set = p.set_name == product.set_name
        if not same_set:
            if base_name(p.name) != base:
                continue
            if not (SPECIAL_SET.search(p.set_name or "") or VARIANT_MARKER.search(p.name or "")
                    or re.search(r"(?i)classic collection", p.set_name or "")):
                continue
        if profile is not None and hasattr(profile, "excluded_by") and profile.excluded_by(p.set_name, p.name):
            continue
        prices = [v.get("market") for v in (p.printings or {}).values() if v.get("market") is not None]
        out.append({"product_id": p.product_id, "name": p.name, "set": p.set_name, "number": p.number,
                    "rarity": p.rarity, "printings": list(p.printings or {}), "same_set": same_set,
                    "price_min": min(prices) if prices else None, "price_max": max(prices) if prices else None,
                    "max_price": max_price(p), "marker": variant_marker(p) or (None if same_set else p.set_name),
                    "tags": tags(p)})
    out.sort(key=lambda x: (not x["same_set"], -(x["price_max"] or 0)))
    return out[:limit]


def printing_status(card, product, catalog=None, profile=None) -> dict:
    """Product identification vs exact-printing identification of one inventory card, with the
    plausible printings and their reference values (never a sum, never proceeds)."""
    d = card.details or {}
    needs = set(d.get("needs") or [])
    printing = d.get("printing")
    confirmed = bool(d.get("identity_confirmed"))
    fam = variant_family(catalog, product, profile) if product is not None else []
    product_known = product is not None and not ({"product"} & needs)
    options = []
    if product is not None:
        for name, v in (product.printings or {}).items():
            options.append({"kind": "printing", "product_id": product.product_id, "name": product.name,
                            "printing": name, "price": v.get("market"), "tags": tags(product, name)})
    for f in fam:
        options.append({"kind": "variant_product", "product_id": f["product_id"], "name": f["name"], "set": f["set"],
                        "printing": None, "price_min": f["price_min"], "price_max": f["price_max"], "tags": f["tags"]})
    open_reasons = []
    if not product_known:
        open_reasons.append("product not identified")
    if not printing:
        open_reasons.append("finish or edition not confirmed")
    if fam and not confirmed:
        open_reasons.append(f"{len(fam)} other printing{'s' if len(fam) != 1 else ''} of this card exist as separate products")
    exact = product_known and bool(printing) and (confirmed or not fam)
    all_tags = sorted({t for o in options for t in o["tags"]} | set(tags(product, printing)))
    values = [x for o in options for x in (o.get("price"), o.get("price_max")) if x is not None]
    return {"product_identified": product_known, "exact_printing_identified": exact, "printing": printing,
            "identity_confirmed": confirmed, "open": open_reasons, "options": options[:16],
            "premium_tags": all_tags, "premium_labels": [LABELS.get(t, t) for t in all_tags],
            "value_ceiling": max(values) if values else None,
            "note": "Reference values from the catalog, not proceeds. Foil, texture and patterns are not "
                    "detected from scans; tags come from catalog metadata."}


def potentially_valuable(status: dict, threshold_usd: float) -> bool:
    """An unresolved card one of whose plausible printings is premium or worth the threshold."""
    if status["exact_printing_identified"]:
        return False
    v = status.get("value_ceiling")
    premium = set(status.get("premium_tags") or []) - {"reverse_holo", "textured_rarity"}
    return bool((v is not None and v >= threshold_usd) or premium)
