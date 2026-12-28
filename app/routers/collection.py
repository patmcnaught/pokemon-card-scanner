"""
Collection API endpoints.

Browse and manage all processed cards across sessions.
"""

import csv
import io
from typing import Optional

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel

from app.models import Card, CardStatus, Condition
from app.services.database import get_database
from app.services.catalog import TCGCatalog
from app.services.image_processing import process_card_image


router = APIRouter(prefix="/api/collection", tags=["collection"])

# Catalog service (set from main.py)
catalog: Optional[TCGCatalog] = None


def set_catalog(cat: TCGCatalog):
    """Set catalog instance (called from main.py)."""
    global catalog
    catalog = cat


class CollectionStats(BaseModel):
    """Statistics for the collection."""
    total: int
    matched: int
    review: int
    error: int
    total_value_cents: int


class CardListResponse(BaseModel):
    """Paginated card list response."""
    cards: list[Card]
    total: int
    limit: int
    offset: int


@router.get("/stats", response_model=CollectionStats)
async def get_stats():
    """Get collection statistics."""
    db = get_database()
    stats = db.get_collection_stats()
    return CollectionStats(**stats)


@router.get("/cards", response_model=CardListResponse)
async def list_cards(
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """
    List all cards in the collection.

    Supports filtering by status and pagination.
    """
    db = get_database()

    cards = db.get_all_cards(status=status, limit=limit, offset=offset)
    total = db.get_card_count(status=status)

    return CardListResponse(
        cards=cards,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/cards/{card_id}")
async def get_card(card_id: str):
    """Get a single card by ID."""
    db = get_database()
    card = db.get_card(card_id)

    if not card:
        raise HTTPException(404, "Card not found")

    return card


@router.get("/cards/{card_id}/image")
async def get_card_image(card_id: str):
    """Get the image for a collection card."""
    db = get_database()
    card = db.get_card(card_id)

    if not card:
        raise HTTPException(404, "Card not found")

    image_path = Path(card.path)

    # Check if file exists at original path
    if not image_path.exists():
        # Try the processed/ subfolder as fallback
        processed_path = image_path.parent / "processed" / image_path.name
        if processed_path.exists():
            image_path = processed_path
        else:
            raise HTTPException(404, f"Image file not found: {card.path}")

    # Process image for display (no rotation)
    image_data = process_card_image(image_path, rotate=False)

    return Response(content=image_data, media_type="image/jpeg")


class CardUpdate(BaseModel):
    """Card update request."""
    condition: Optional[Condition] = None
    quantity: Optional[int] = None
    price_cents: Optional[int] = None
    product_id: Optional[int] = None  # Manual catalog match
    printing: Optional[str] = None  # confirms finish/edition (must be one of the product printings)


@router.patch("/cards/{card_id}")
async def update_card(card_id: str, update: CardUpdate):
    """Update a card in the collection."""
    from app.models.card import Identification, Variant, Confidence

    db = get_database()
    card = db.get_card(card_id)

    if not card:
        raise HTTPException(404, "Card not found")

    if update.condition is not None:
        card.condition = update.condition
        card.details = {**(card.details or {}), "condition_reviewed": True}

    if update.printing is not None:
        d = dict(card.details or {})
        allowed = (d.get("candidates") or [{}])[0].get("printings") or []
        if allowed and update.printing not in allowed:
            raise HTTPException(400, f"printing must be one of {allowed}")
        d["printing"] = update.printing
        d["price_printing"] = update.printing
        d["needs"] = [n for n in (d.get("needs") or []) if n != "finish"]
        card.details = d
    if update.quantity is not None:
        card.quantity = update.quantity

    if update.price_cents is not None:
        card.price_cents = update.price_cents
        card.details = {**(card.details or {}), "price_manual": True}

    # Manual catalog match
    if update.product_id is not None and catalog:
        entry = catalog.get_by_product_id(update.product_id)
        if entry:
            card.catalog_entry = entry

            # Infer variant from product name
            product_name_lower = entry.product_name.lower()
            if "reverse" in product_name_lower:
                variant = Variant.REVERSE_HOLO
            elif "holo" in product_name_lower:
                variant = Variant.HOLO
            else:
                variant = Variant.NORMAL

            card.identification = Identification(
                name=entry.product_name.split(" - ")[0] if " - " in entry.product_name else entry.product_name,
                set_name=entry.set_name,
                number=entry.number,
                variant=variant,
                confidence=Confidence.HIGH,
                source="manual",
            )

            # Update status to matched
            card.status = CardStatus.MATCHED

            # Auto-price at 90% of market
            if entry.market_price:
                card.price_cents = int(entry.market_price * 90)

    if any(v is not None for v in (update.condition, update.quantity, update.price_cents, update.product_id, update.printing)):
        card.approved = False  # listing data changed: approval must be given again
    db.update_card(card)
    return card


@router.delete("/cards/{card_id}")
async def delete_card(card_id: str):
    """Delete a card from the collection."""
    db = get_database()

    if not db.delete_card(card_id):
        raise HTTPException(404, "Card not found")

    return {"deleted": card_id}


# Deprecated: TCGplayer is not a selling channel (eBay only, 2026-12-28).
@router.get("/export", deprecated=True)
async def export_csv(
    status: Optional[str] = Query("matched", description="Filter by status"),
):
    """
    Export cards to TCGPlayer bulk CSV format.

    By default exports only matched cards.
    """
    db = get_database()

    # Get all cards with the specified status
    cards = db.get_all_cards(status=status, limit=10000, offset=0)

    # TCGPlayer CSV columns
    columns = [
        "TCGplayer Id",
        "Product Line",
        "Set Name",
        "Product Name",
        "Title",
        "Number",
        "Rarity",
        "Condition",
        "Language",
        "TCG Market Price",
        "TCG Direct Low",
        "TCG Low Price With Shipping",
        "TCG Low Price",
        "Total Quantity",
        "Add to Quantity",
        "TCG Marketplace Price",
        "Photo URL",
    ]

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()

    exported_count = 0
    for card in cards:
        if not card.catalog_entry:
            continue

        # Get language
        language = "English"
        if card.identification and card.identification.language:
            language = card.identification.language.to_tcgplayer()

        row = {
            "TCGplayer Id": card.catalog_entry.product_id,
            "Product Line": "Pokemon",
            "Set Name": card.catalog_entry.set_name,
            "Product Name": card.catalog_entry.product_name,
            "Title": "",
            "Number": card.catalog_entry.number,
            "Rarity": card.catalog_entry.rarity or "",
            "Condition": card.condition.to_tcgplayer(),
            "Language": language,
            "TCG Market Price": f"{card.catalog_entry.market_price:.2f}" if card.catalog_entry.market_price else "",
            "TCG Direct Low": "",
            "TCG Low Price With Shipping": "",
            "TCG Low Price": "",
            "Total Quantity": 0,
            "Add to Quantity": card.quantity,
            "TCG Marketplace Price": f"{card.price_cents / 100:.2f}" if card.price_cents else "",
            "Photo URL": "",
        }
        writer.writerow(row)
        exported_count += 1

    output.seek(0)

    from datetime import datetime
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=tcgplayer-collection-{timestamp}.csv"
        }
    )
