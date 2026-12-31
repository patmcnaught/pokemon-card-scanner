"""
Single source of truth for whether a card may be approved and published.

Used by the approval endpoint and again by the publisher immediately before
any eBay call, so a card that changed after approval is still refused.
"""

from __future__ import annotations

from pathlib import Path

from app.models.card import Card, CardStatus, Condition

LISTED_STATES = {"published", "publishing", "sold", "ended"}


def listing_problems(card: Card) -> list[str]:
    p: list[str] = []
    if card.status != CardStatus.MATCHED or not card.identification or not card.catalog_entry:
        p.append("not matched to a catalog entry")
    if not card.price_cents or card.price_cents <= 0:
        p.append("no price")
    if card.pair_status != "paired":
        p.append(f"front/back pairing is {card.pair_status}")
    if not card.path or not Path(card.path).exists():
        p.append("front image missing")
    if not card.back_path or not Path(card.back_path).exists():
        p.append("back image missing")
    if {"finish", "printing"} & set((card.details or {}).get("needs") or []):
        p.append("finish/printing not confirmed (holo, reverse holo, edition)")
    if not (card.details or {}).get("condition_reviewed"):
        p.append("condition not reviewed (no condition is assumed from a scan)")
    if card.condition == Condition.DMG:
        p.append("damaged cards have no valid ungraded eBay card-condition value; list manually")
    if ((card.details or {}).get("route") or {}).get("route") == "detailed_review" and \
            not (card.details or {}).get("identity_confirmed"):
        p.append("high value: confirm identity and printing in detailed review")
    if (card.details or {}).get("bulk_route"):
        p.append((card.details or {})["bulk_route"])
    if _reserved(card):
        p.append("reserved for grading: release it in Grading Candidates before listing raw")
    if card.ebay_listing_id or card.ebay_status in LISTED_STATES:
        p.append(f"already listed ({card.ebay_status})")
    return p


def _reserved(card: Card) -> bool:
    """Reservations live in their own table (never in the card row), read fresh on every check.
    If the check itself fails the card is treated as reserved: publishing must not proceed on an
    unreadable safeguard."""
    try:
        from app.services.database import get_database
        return get_database().get_reservation(card.id) is not None
    except Exception:
        return True


def publish_problems(card: Card) -> list[str]:
    p = listing_problems(card)
    if not card.approved:
        p.append("not approved")
    return p
