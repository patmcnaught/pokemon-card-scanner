"""
Local eBay listing drafts. No eBay call, no credentials needed.

Limits checked against eBay's Inventory API contract (2026-12-28):
title <= 80 characters, description <= 4000, up to 24 images.
Trading-card condition: USED_VERY_GOOD + descriptor 40001 (verified IDs, see
ebay_mapping.py). Item specifics below are the common ones for category 183454
and have NOT been checked against the Taxonomy API (needs credentials).

A draft never claims a finish (holo, reverse holo, 1st edition) unless the
printing is known, and never claims a condition the reviewer has not set.
"""

from __future__ import annotations

from html import escape
from typing import Optional

TITLE_MAX, DESCRIPTION_MAX, IMAGES_MAX = 80, 4000, 24
CONDITION_TEXT = {"NM": "Near Mint or better", "LP": "Lightly Played", "MP": "Moderately Played",
                  "HP": "Heavily Played", "DMG": "Damaged"}
FINISH_WORDS = {"Holofoil": "Holo", "Reverse Holofoil": "Reverse Holo", "1st Edition": "1st Edition",
                "1st Edition Holofoil": "1st Edition Holo", "Unlimited Holofoil": "Holo"}


def build_title(name: str, number: str, set_name: str, language: str, printing: Optional[str],
                condition: Optional[str]) -> str:
    parts = ["Pokemon", name, number, set_name]
    if printing and printing in FINISH_WORDS:
        parts.append(FINISH_WORDS[printing])
    if language and language != "English":
        parts.append(language)
    if condition:
        parts.append(condition)
    title = " ".join(p for p in parts if p)
    if len(title) > TITLE_MAX:   # drop the least important words first
        for drop in (condition, language if language != "English" else None, "Pokemon"):
            if drop and len(title) > TITLE_MAX:
                title = " ".join(p for p in title.split(" ") if p != drop)
        title = title[:TITLE_MAX].rstrip()
    return title


def build_draft(card, product, sku: str, environment: str = "sandbox") -> dict:
    """card: Card; product: catalog_index.Product (may be None)."""
    d = card.details or {}
    problems, warnings = [], []
    printing = d.get("printing")              # set only when certain
    reviewed = bool(d.get("condition_reviewed"))
    cond = card.condition.value if card.condition else None
    if not product:
        problems.append("card not identified")
    if not reviewed:
        problems.append("condition not reviewed (no condition is assumed)")
    pricing = d.get("pricing") or {}
    price = card.price_cents / 100 if card.price_cents else pricing.get("suggested_price")
    if not price or price <= 0:
        problems.append("no price")
    images = [p for p in (d.get("derivatives", {}).get("listing_front"), d.get("derivatives", {}).get("listing_back")) if p]
    if len(images) < 2:
        problems.append("front and back listing photos required")
    if {"finish", "printing"} & set(d.get("needs") or []):
        problems.append("finish/printing not confirmed")
    if card.pair_status != "paired":
        problems.append(f"front/back pairing is {card.pair_status}")
    if pricing.get("recommendation") in ("lot", "bulk"):
        warnings.append(f"pricing recommends selling as {pricing['recommendation']}, not individually")
    if not d.get("printing") and product and len(product.printings) > 1:
        warnings.append("printing (holo/reverse/edition) not determined; title and specifics do not claim one")

    name = product.name.split(" - ")[0] if product else (card.identification.name if card.identification else "")
    title = build_title(name, product.number if product else "", product.set_name if product else "",
                        product.language if product else "English", printing,
                        CONDITION_TEXT.get(cond) if reviewed else None)
    desc = "".join([
        f"<p>{escape(name)} {escape(product.number if product else '')} from {escape(product.set_name if product else '')}.</p>",
        f"<p>Condition: {escape(CONDITION_TEXT.get(cond, cond or ''))} (seller assessment from scans; "
        "see photos of the actual card, front and back).</p>" if reviewed else "",
        f"<p>Finish: {escape(printing)}.</p>" if printing else "",
        "<p>Ships in a sleeve and toploader.</p>",
        f"<p>SKU {escape(sku)}</p>",
    ])
    aspects = {"Game": ["Pokémon TCG"], "Card Name": [name]}
    if product:
        aspects.update({"Set": [product.set_name], "Card Number": [product.number],
                        "Language": [product.language], "Manufacturer": ["The Pokémon Company"]})
        if product.rarity:
            aspects["Rarity"] = [product.rarity]
    if printing in FINISH_WORDS:
        aspects["Finish"] = [FINISH_WORDS[printing]]
    aspects["Graded"] = ["No"]
    if len(title) > TITLE_MAX:
        problems.append("title too long")
    if len(desc) > DESCRIPTION_MAX:
        problems.append("description too long")
    return {
        "sku": sku, "environment": environment, "title": title, "description_html": desc,
        "category_id": "183454", "aspects": aspects, "aspects_verified": False,
        "condition": "USED_VERY_GOOD" if reviewed else None,
        "condition_descriptor": {"name": "40001", "value_for": cond} if reviewed else None,
        "price": price, "currency": "USD", "quantity": 1, "format": "FIXED_PRICE",
        "images_local": images[:IMAGES_MAX], "best_offer": False,
        "problems": problems, "warnings": warnings, "ready": not problems,
    }
