"""
Session API endpoints.

Handles card scanning sessions: create, process, review, export.
"""

import asyncio
import json
import shutil
import uuid
import csv
import io
from functools import partial
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException, BackgroundTasks, Query
from fastapi.responses import StreamingResponse, FileResponse, Response
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.models import Card, CardStatus, Session, BulkSettings, Condition, CatalogEntry
from app.services.catalog import TCGCatalog
from app.services.identifier import HybridIdentifier
from app.services.database import get_database


router = APIRouter(prefix="/api/sessions", tags=["sessions"])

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


class SessionSummary(BaseModel):
    """Summary of a session for list views."""
    id: str
    folder: Optional[str]
    total_scanned: int
    total_identified: int
    total_matched: int
    total_errors: int


@router.get("", response_model=list[SessionSummary])
async def list_sessions(limit: int = 50, offset: int = 0):
    """List all sessions, most recent first."""
    db = get_database()
    sessions = db.list_sessions(limit=limit, offset=offset)
    return [
        SessionSummary(
            id=s.id,
            folder=s.folder,
            total_scanned=s.total_scanned,
            total_identified=s.total_identified,
            total_matched=s.total_matched,
            total_errors=s.total_errors,
        )
        for s in sessions
    ]


@router.post("", response_model=CreateSessionResponse)
async def create_session(request: CreateSessionRequest):
    """Create a new scanning session."""
    db = get_database()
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

        # Find front images (skip -back files and macOS resource forks)
        images = []
        for ext in ['*.jpg', '*.jpeg', '*.png', '*.JPG', '*.JPEG', '*.PNG']:
            for img in folder.glob(ext):
                # Skip hidden files and macOS resource forks (._*)
                if img.name.startswith('.'):
                    continue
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

    # Save to database
    db.create_session(session)

    return CreateSessionResponse(
        session_id=session_id,
        total=len(session.cards),
    )


@router.get("/{session_id}")
async def get_session(session_id: str):
    """Get session state."""
    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    return session


@router.delete("/{session_id}")
async def delete_session(session_id: str):
    """Delete a session and all its cards."""
    db = get_database()
    if not db.delete_session(session_id):
        raise HTTPException(404, "Session not found")
    return {"deleted": session_id}


@router.delete("/{session_id}/cards/{card_id}")
async def delete_card(session_id: str, card_id: str):
    """
    Delete a card from a session.

    This marks the image as unprocessed so it can be re-scanned.
    """
    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    if not db.delete_card(card_id):
        raise HTTPException(404, "Card not found")

    return {"deleted": card_id}


@router.post("/{session_id}/cards/{card_id}/confirm")
async def confirm_card(session_id: str, card_id: str):
    """
    Confirm a card identification is correct.

    Only confirmed cards are marked as "processed" in the image browser.
    Also stores the image hash for future automatic identification.
    Moves the source image to a 'processed/' subfolder.
    """
    from app.services.image_processing import compute_image_hash

    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    card = db.get_card(card_id)
    if not card:
        raise HTTPException(404, "Card not found")

    if not db.confirm_card(card_id):
        raise HTTPException(404, "Card not found")

    # Store image hash for future lookups
    if card.identification:
        try:
            image_hash = compute_image_hash(Path(card.path))
            db.store_image_hash(
                image_hash,
                card.identification,
                card.catalog_entry,
                card_id
            )
        except Exception:
            pass  # Hash storage failure shouldn't block confirmation

    # Move image to processed/ subfolder
    original_path = card.path
    try:
        source_path = Path(card.path)
        if source_path.exists():
            processed_dir = source_path.parent / "processed"
            processed_dir.mkdir(exist_ok=True)
            dest_path = processed_dir / source_path.name

            # Handle filename conflicts
            counter = 1
            while dest_path.exists():
                stem = source_path.stem
                suffix = source_path.suffix
                dest_path = processed_dir / f"{stem}_{counter}{suffix}"
                counter += 1

            shutil.move(str(source_path), str(dest_path))

            # Update card path in database
            card.path = str(dest_path)
            db.update_card(card)

            # Remove from queue table if it was queued
            db.remove_queued_image(original_path)
    except Exception as e:
        # Log but don't fail - image move is best-effort
        print(f"Warning: Failed to move image to processed: {e}")

    return {"confirmed": card_id}


@router.post("/{session_id}/confirm-all")
async def confirm_all_cards(session_id: str):
    """
    Confirm all cards in a session.

    Marks all cards as processed, stores image hashes, and moves images
    to processed/ subfolder.
    """
    from app.services.image_processing import compute_image_hash

    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    # Store hashes and move files for all cards with identifications
    hashed = 0
    moved = 0
    for card in session.cards:
        if card.identification and not card.confirmed:
            try:
                image_hash = compute_image_hash(Path(card.path))
                db.store_image_hash(
                    image_hash,
                    card.identification,
                    card.catalog_entry,
                    card.id
                )
                hashed += 1
            except Exception:
                pass

        # Move image to processed/ subfolder
        if not card.confirmed:
            original_path = card.path
            try:
                source_path = Path(card.path)
                if source_path.exists():
                    processed_dir = source_path.parent / "processed"
                    processed_dir.mkdir(exist_ok=True)
                    dest_path = processed_dir / source_path.name

                    # Handle filename conflicts
                    counter = 1
                    while dest_path.exists():
                        stem = source_path.stem
                        suffix = source_path.suffix
                        dest_path = processed_dir / f"{stem}_{counter}{suffix}"
                        counter += 1

                    shutil.move(str(source_path), str(dest_path))
                    card.path = str(dest_path)
                    db.update_card(card)
                    db.remove_queued_image(original_path)
                    moved += 1
            except Exception:
                pass

    count = db.confirm_all_cards(session_id)
    return {"confirmed_count": count, "hashed_count": hashed, "moved_count": moved}


@router.get("/{session_id}/events")
async def session_events(session_id: str):
    """SSE stream of processing events."""
    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    async def event_generator():
        for card in session.cards:
            if card.status == CardStatus.PENDING:
                yield {
                    "event": "processing",
                    "data": json.dumps({"card_id": card.id, "filename": card.filename})
                }

                # Process the card
                await process_card(session, card)

                # Save card to database after processing
                db.update_card(card)

                yield {
                    "event": "complete",
                    "data": json.dumps({
                        "card_id": card.id,
                        "status": card.status.value,
                        "identification": card.identification.model_dump() if card.identification else None,
                        "catalog": card.catalog_entry.model_dump() if card.catalog_entry else None,
                        "error": card.error,
                    })
                }

        # Update session totals
        db.update_session(session)

        yield {"event": "done", "data": json.dumps({"session_id": session_id})}

    return EventSourceResponse(event_generator())


async def process_card(session: Session, card: Card):
    """Process a single card (identify + catalog lookup + centering)."""
    from app.models.card import CenteringAnalysis
    from app.services.image_processing import analyze_centering_from_path, compute_image_hash

    card.status = CardStatus.IDENTIFYING
    db = get_database()

    try:
        if not identifier:
            raise RuntimeError("Identifier not initialized")

        image_path = Path(card.path)
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {card.path}")

        loop = asyncio.get_event_loop()

        # Check hash cache first for previously confirmed identification
        try:
            image_hash = await loop.run_in_executor(executor, compute_image_hash, image_path)
            cached = db.get_identification_by_hash(image_hash)
            if cached:
                identification, catalog_entry = cached
                card.identification = identification
                card.catalog_entry = catalog_entry
                if catalog_entry:
                    card.status = CardStatus.MATCHED
                    session.total_matched += 1
                    # Auto-price
                    if catalog_entry.market_price and session.bulk_settings.price_percent:
                        price = catalog_entry.market_price * session.bulk_settings.price_percent / 100
                        card.price_cents = int(price * 100)
                else:
                    card.status = CardStatus.REVIEW
                session.total_identified += 1
                return  # Skip Claude, use cached result
        except Exception:
            pass  # Hash lookup failed, continue with normal identification

        # Run identification in thread pool (recognizer is sync)
        use_grading = session.bulk_settings.grading_enabled
        rotation = getattr(card, 'rotation_angle', 0) or 0
        identification, grading = await loop.run_in_executor(
            executor,
            identifier.identify_sync,
            image_path,
            use_grading,
            rotation,
        )

        card.identification = identification
        card.grading_assessment = grading

        # Run centering analysis (OpenCV-based, fast)
        try:
            centering_data = await loop.run_in_executor(
                executor,
                partial(analyze_centering_from_path, image_path, rotate=False),
            )
            card.centering = CenteringAnalysis(**centering_data)
        except Exception as e:
            # Centering analysis failure shouldn't block the card
            pass

        # Look up in catalog
        if catalog:
            entry = catalog.find(
                identification.set_name,
                identification.number,
                identification.variant.value,
                identification.name,  # Pass card name to verify match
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
    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    # Process in background
    async def process_all():
        for card in session.cards:
            if card.status == CardStatus.PENDING:
                await process_card(session, card)
                db.update_card(card)
        db.update_session(session)

    background_tasks.add_task(process_all)

    return {"status": "processing", "total": len(session.cards)}


from app.services.image_processing import process_card_image


@router.get("/{session_id}/cards/{card_id}/image")
async def get_card_image(
    session_id: str,
    card_id: str,
    raw: bool = Query(False, description="Return raw unprocessed image"),
):
    """Serve card image, auto-rotated and cropped for presentation."""
    db = get_database()
    card = db.get_card(card_id)
    if not card:
        raise HTTPException(404, "Card not found")

    if raw:
        return FileResponse(card.path)

    # Process image for presentation (no rotation - images come in right-side up)
    loop = asyncio.get_event_loop()
    image_data = await loop.run_in_executor(
        executor,
        partial(process_card_image, Path(card.path), rotate=False),
    )

    return Response(content=image_data, media_type="image/jpeg")


@router.patch("/{session_id}/cards/{card_id}")
async def update_card(session_id: str, card_id: str, update: CardUpdate):
    """Update card details (condition, quantity, price, manual ID)."""
    from app.models.card import Identification, Variant, Confidence

    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    card = db.get_card(card_id)
    if not card:
        raise HTTPException(404, "Card not found")

    if update.condition is not None:
        card.condition = update.condition
    if update.quantity is not None:
        card.quantity = update.quantity
    if update.price_cents is not None:
        card.price_cents = update.price_cents

    # Manual ID override by product_id
    if update.product_id is not None and catalog:
        entry = catalog.get_by_product_id(update.product_id)
        if entry:
            card.catalog_entry = entry

            # Create/update identification from catalog entry
            # Try to infer variant from product name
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
            if card.status != CardStatus.MATCHED:
                card.status = CardStatus.MATCHED
                session.total_matched += 1
                if card.status == CardStatus.ERROR:
                    session.total_errors -= 1
                db.update_session(session)

            # Auto-price based on session settings
            if entry.market_price and session.bulk_settings.price_percent:
                price = entry.market_price * session.bulk_settings.price_percent / 100
                card.price_cents = int(price * 100)

    db.update_card(card)
    return card


class ReprocessRequest(BaseModel):
    rotation_angle: int = 0  # 0, 90, 180, or 270 degrees


@router.post("/{session_id}/cards/{card_id}/reprocess")
async def reprocess_card(session_id: str, card_id: str, request: ReprocessRequest):
    """Reprocess a card with a specific rotation angle."""
    from app.models.card import CenteringAnalysis
    from app.services.image_processing import analyze_centering_from_path

    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    card = db.get_card(card_id)
    if not card:
        raise HTTPException(404, "Card not found")

    if not identifier:
        raise HTTPException(500, "Identifier not initialized")

    # Validate rotation angle
    if request.rotation_angle not in [0, 90, 180, 270]:
        raise HTTPException(400, "Rotation angle must be 0, 90, 180, or 270")

    image_path = Path(card.path)
    if not image_path.exists():
        raise HTTPException(404, f"Image not found: {card.path}")

    loop = asyncio.get_event_loop()

    # Re-identify with rotation
    use_grading = session.bulk_settings.grading_enabled
    identification, grading = await loop.run_in_executor(
        executor,
        identifier.identify_sync,
        image_path,
        use_grading,
        request.rotation_angle,
    )

    card.identification = identification
    card.grading_assessment = grading
    card.error = None

    # Re-run centering analysis
    try:
        centering_data = await loop.run_in_executor(
            executor,
            partial(analyze_centering_from_path, image_path, rotate=False),
        )
        card.centering = CenteringAnalysis(**centering_data)
    except Exception:
        pass

    # Look up in catalog
    if catalog:
        entry = catalog.find(
            identification.set_name,
            identification.number,
            identification.variant.value,
            identification.name,
        )
        if entry:
            card.catalog_entry = entry
            card.status = CardStatus.MATCHED

            # Auto-price based on settings
            if entry.market_price and session.bulk_settings.price_percent:
                price = entry.market_price * session.bulk_settings.price_percent / 100
                card.price_cents = int(price * 100)
        else:
            card.status = CardStatus.REVIEW
    else:
        card.status = CardStatus.REVIEW

    db.update_card(card)
    return card


@router.post("/{session_id}/bulk")
async def bulk_update(session_id: str, update: BulkUpdateRequest):
    """Apply bulk settings to all cards."""
    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    updated = 0

    if update.condition is not None:
        session.bulk_settings.condition = update.condition
        for card in session.cards:
            card.condition = update.condition
            db.update_card(card)
            updated += 1

    if update.price_percent is not None:
        session.bulk_settings.price_percent = update.price_percent
        for card in session.cards:
            if card.catalog_entry and card.catalog_entry.market_price:
                price = card.catalog_entry.market_price * update.price_percent / 100
                card.price_cents = int(price * 100)
                db.update_card(card)
                updated += 1

    db.update_session(session)
    return {"updated": updated}


@router.post("/{session_id}/merge-duplicates")
async def merge_duplicates(session_id: str):
    """Merge duplicate cards (same set/number/variant/condition)."""
    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    # Group by (product_id, condition)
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
                db.delete_card(other.id)
                merged_count += 1
            db.update_card(first)

    return {"merged": merged_count, "remaining": len(session.cards) - merged_count}


@router.post("/{session_id}/export")
async def export_csv(session_id: str):
    """Export session to TCGPlayer bulk CSV."""
    db = get_database()
    session = db.get_session(session_id)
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

    for card in session.cards:
        if card.status != CardStatus.MATCHED or not card.catalog_entry:
            continue

        # Get language from identification, default to English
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

    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=tcgplayer-{session_id}.csv"
        }
    )
