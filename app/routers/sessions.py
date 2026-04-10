"""
Session API endpoints.

Handles card scanning sessions: create, process, review, export.
"""

import asyncio
import uuid
import csv
import io
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException, BackgroundTasks
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.models import Card, CardStatus, Session, BulkSettings, Condition, CatalogEntry
from app.services.catalog import TCGCatalog
from app.services.identifier import HybridIdentifier
from app.services.claude_vision import ClaudeVisionService


router = APIRouter(prefix="/api/sessions", tags=["sessions"])

# In-memory session store
sessions: dict[str, Session] = {}

# Thread pool for sync operations
executor = ThreadPoolExecutor(max_workers=4)

# Services (initialized in main.py)
catalog: Optional[TCGCatalog] = None
identifier: Optional[HybridIdentifier] = None


def set_services(cat: TCGCatalog, ident: HybridIdentifier):
    """Set service instances (called from main.py)."""
    global catalog, identifier
    catalog = cat
    identifier = ident


class CreateSessionRequest(BaseModel):
    folder: Optional[str] = None  # Path to folder with scans
    use_scanner: bool = False  # If true, use direct scanning


class CreateSessionResponse(BaseModel):
    session_id: str
    total: int


class CardUpdate(BaseModel):
    condition: Optional[Condition] = None
    quantity: Optional[int] = None
    price_cents: Optional[int] = None
    # Manual identification override
    name: Optional[str] = None
    set_name: Optional[str] = None
    number: Optional[str] = None
    product_id: Optional[int] = None


class BulkUpdateRequest(BaseModel):
    condition: Optional[Condition] = None
    price_percent: Optional[int] = None  # % of market price


@router.post("", response_model=CreateSessionResponse)
async def create_session(request: CreateSessionRequest):
    """Create a new scanning session."""
    session_id = str(uuid.uuid4())[:8]

    session = Session(
        id=session_id,
        folder=request.folder,
        cards=[],
    )

    if request.folder:
        # Load images from folder
        folder = Path(request.folder)
        if not folder.exists():
            raise HTTPException(404, f"Folder not found: {request.folder}")

        # Find front images (skip -back files)
        images = []
        for ext in ['*.jpg', '*.jpeg', '*.png', '*.JPG', '*.JPEG', '*.PNG']:
            for img in folder.glob(ext):
                if '-back' not in img.stem.lower():
                    images.append(img)

        images.sort()

        for idx, img_path in enumerate(images):
            card = Card(
                id=f"{session_id}-{idx:04d}",
                filename=img_path.name,
                path=str(img_path),
                status=CardStatus.PENDING,
            )
            session.cards.append(card)

        session.total_scanned = len(images)

    sessions[session_id] = session

    return CreateSessionResponse(
        session_id=session_id,
        total=len(session.cards),
    )


@router.get("/{session_id}")
async def get_session(session_id: str):
    """Get session state."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    return session


@router.get("/{session_id}/events")
async def session_events(session_id: str):
    """SSE stream of processing events."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    async def event_generator():
        for card in session.cards:
            if card.status == CardStatus.PENDING:
                yield {
                    "event": "processing",
                    "data": {"card_id": card.id, "filename": card.filename}
                }

                # Process the card
                await process_card(session, card)

                yield {
                    "event": "complete",
                    "data": {
                        "card_id": card.id,
                        "status": card.status.value,
                        "identification": card.identification.model_dump() if card.identification else None,
                        "catalog": card.catalog_entry.model_dump() if card.catalog_entry else None,
                        "error": card.error,
                    }
                }

        yield {"event": "done", "data": {"session_id": session_id}}

    return EventSourceResponse(event_generator())


async def process_card(session: Session, card: Card):
    """Process a single card (identify + catalog lookup)."""
    card.status = CardStatus.IDENTIFYING

    try:
        if not identifier:
            raise RuntimeError("Identifier not initialized")

        image_path = Path(card.path)
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {card.path}")

        # Run identification in thread pool (recognizer is sync)
        loop = asyncio.get_event_loop()
        use_grading = session.bulk_settings.grading_enabled
        identification, grading = await loop.run_in_executor(
            executor,
            identifier.identify_sync,
            image_path,
            use_grading,
        )

        card.identification = identification
        card.grading_assessment = grading

        # Look up in catalog
        if catalog:
            entry = catalog.find(
                identification.set_name,
                identification.number,
                identification.variant.value,
            )
            if entry:
                card.catalog_entry = entry
                card.status = CardStatus.MATCHED
                session.total_matched += 1

                # Auto-price based on settings
                if entry.market_price and session.bulk_settings.price_percent:
                    price = entry.market_price * session.bulk_settings.price_percent / 100
                    card.price_cents = int(price * 100)
            else:
                card.status = CardStatus.REVIEW
        else:
            card.status = CardStatus.REVIEW

        session.total_identified += 1

    except Exception as e:
        card.status = CardStatus.ERROR
        card.error = str(e)
        session.total_errors += 1


@router.post("/{session_id}/process")
async def process_session(session_id: str, background_tasks: BackgroundTasks):
    """Start processing all pending cards."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    # Process in background
    async def process_all():
        for card in session.cards:
            if card.status == CardStatus.PENDING:
                await process_card(session, card)

    background_tasks.add_task(process_all)

    return {"status": "processing", "total": len(session.cards)}


@router.get("/{session_id}/cards/{card_id}/image")
async def get_card_image(session_id: str, card_id: str):
    """Serve original card image."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    card = next((c for c in session.cards if c.id == card_id), None)
    if not card:
        raise HTTPException(404, "Card not found")

    return FileResponse(card.path)


@router.patch("/{session_id}/cards/{card_id}")
async def update_card(session_id: str, card_id: str, update: CardUpdate):
    """Update card details (condition, quantity, price, manual ID)."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    card = next((c for c in session.cards if c.id == card_id), None)
    if not card:
        raise HTTPException(404, "Card not found")

    if update.condition is not None:
        card.condition = update.condition
    if update.quantity is not None:
        card.quantity = update.quantity
    if update.price_cents is not None:
        card.price_cents = update.price_cents

    # Manual ID override
    if update.product_id is not None and catalog:
        # TODO: Look up by product ID directly
        pass

    return card


@router.post("/{session_id}/bulk")
async def bulk_update(session_id: str, update: BulkUpdateRequest):
    """Apply bulk settings to all cards."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    if update.condition is not None:
        session.bulk_settings.condition = update.condition
        for card in session.cards:
            card.condition = update.condition

    if update.price_percent is not None:
        session.bulk_settings.price_percent = update.price_percent
        for card in session.cards:
            if card.catalog_entry and card.catalog_entry.market_price:
                price = card.catalog_entry.market_price * update.price_percent / 100
                card.price_cents = int(price * 100)

    return {"updated": len(session.cards)}


@router.post("/{session_id}/merge-duplicates")
async def merge_duplicates(session_id: str):
    """Merge duplicate cards (same set/number/variant/condition)."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    # Group by (set, number, variant, condition)
    groups: dict[tuple, list[Card]] = {}
    for card in session.cards:
        if card.catalog_entry and card.status == CardStatus.MATCHED:
            key = (
                card.catalog_entry.product_id,
                card.condition.value,
            )
            if key not in groups:
                groups[key] = []
            groups[key].append(card)

    # Merge groups with multiple cards
    merged_count = 0
    for key, cards in groups.items():
        if len(cards) > 1:
            # Keep first, sum quantities
            first = cards[0]
            for other in cards[1:]:
                first.quantity += other.quantity
                session.cards.remove(other)
                merged_count += 1

    return {"merged": merged_count, "remaining": len(session.cards)}


@router.post("/{session_id}/export")
async def export_csv(session_id: str):
    """Export session to TCGPlayer bulk CSV."""
    session = sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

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

    for card in session.cards:
        if card.status != CardStatus.MATCHED or not card.catalog_entry:
            continue

        row = {
            "TCGplayer Id": card.catalog_entry.product_id,
            "Product Line": "Pokemon",
            "Set Name": card.catalog_entry.set_name,
            "Product Name": card.catalog_entry.product_name,
            "Title": "",
            "Number": card.catalog_entry.number,
            "Rarity": card.catalog_entry.rarity or "",
            "Condition": card.condition.to_tcgplayer(),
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

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=tcgplayer-{session_id}.csv"
        }
    )
