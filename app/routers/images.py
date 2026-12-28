"""
Images API endpoints.

Handles browsing images from the NAS folder, tracking processed status,
and managing the file watcher queue.
"""

import asyncio
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional
from collections import defaultdict

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, FileResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.services.database import get_database
from app.services.image_processing import process_card_image
from app.services.watcher import register_new_file_callback
from app.models.card import Card, CardStatus
from app.models.session import Session, BulkSettings


router = APIRouter(prefix="/api/images", tags=["images"])

# Default NAS mount path - can be configured
NAS_SCAN_PATH = Path(os.environ.get("NAS_SCAN_PATH", "/mnt/192.168.1.186/card-scans"))

# Whether to rotate images 180 degrees (set to False for VueScan)
ROTATE_IMAGES = os.environ.get("ROTATE_IMAGES", "false").lower() == "true"


class ImageInfo(BaseModel):
    """Information about a single image."""
    filename: str
    path: str
    date: str  # YYYY-MM-DD
    sequence: int  # Sequence number from filename
    processed: bool
    session_id: Optional[str] = None  # If processed, which session


class DateGroup(BaseModel):
    """Group of images by date."""
    date: str
    count: int
    processed_count: int
    images: list[ImageInfo]


class ImagesResponse(BaseModel):
    """Response for image listing."""
    groups: list[DateGroup]
    total: int
    total_processed: int
    total_new: int


def parse_filename(filename: str) -> tuple[str, int]:
    """
    Parse date and sequence from filename like '2026-04-11-0001.jpg'.

    Returns (date_str, sequence_num) or ('unknown', 0) if parsing fails.
    """
    # Pattern: YYYY-MM-DD-NNNN.ext
    match = re.match(r'(\d{4}-\d{2}-\d{2})-(\d+)\.(jpg|jpeg|png)$', filename, re.IGNORECASE)
    if match:
        return match.group(1), int(match.group(2))

    # Fallback: try to extract any date-like pattern
    date_match = re.search(r'(\d{4}-\d{2}-\d{2})', filename)
    if date_match:
        return date_match.group(1), 0

    return 'unknown', 0


@router.get("", response_model=ImagesResponse)
async def list_images(
    date: Optional[str] = Query(None, description="Filter by date (YYYY-MM-DD)"),
    show_processed: bool = Query(True, description="Include processed images"),
    show_new: bool = Query(True, description="Include new/unprocessed images"),
):
    """
    List all images from the NAS folder, grouped by date.

    Images are parsed from filenames like '2026-04-11-0001.jpg'.
    """
    if not NAS_SCAN_PATH.exists():
        raise HTTPException(503, f"NAS path not accessible: {NAS_SCAN_PATH}")

    db = get_database()

    # Get all processed image paths from database
    processed_paths = db.get_processed_image_paths()

    # Find all images in NAS folder
    images_by_date: dict[str, list[ImageInfo]] = defaultdict(list)

    for ext in ['*.jpg', '*.jpeg', '*.png', '*.JPG', '*.JPEG', '*.PNG']:
        for img_path in NAS_SCAN_PATH.glob(ext):
            # Skip macOS resource forks and back images
            if img_path.name.startswith('._'):
                continue
            if '-back' in img_path.stem.lower():
                continue

            img_date, sequence = parse_filename(img_path.name)

            # Filter by date if specified
            if date and img_date != date:
                continue

            is_processed = str(img_path) in processed_paths
            session_id = processed_paths.get(str(img_path))

            # Filter by processed status
            if is_processed and not show_processed:
                continue
            if not is_processed and not show_new:
                continue

            images_by_date[img_date].append(ImageInfo(
                filename=img_path.name,
                path=str(img_path),
                date=img_date,
                sequence=sequence,
                processed=is_processed,
                session_id=session_id,
            ))

    # Sort images within each date by sequence
    for img_date in images_by_date:
        images_by_date[img_date].sort(key=lambda x: x.sequence)

    # Build response groups
    groups = []
    total = 0
    total_processed = 0

    for img_date in sorted(images_by_date.keys(), reverse=True):
        images = images_by_date[img_date]
        processed_count = sum(1 for img in images if img.processed)

        groups.append(DateGroup(
            date=img_date,
            count=len(images),
            processed_count=processed_count,
            images=images,
        ))

        total += len(images)
        total_processed += processed_count

    return ImagesResponse(
        groups=groups,
        total=total,
        total_processed=total_processed,
        total_new=total - total_processed,
    )


@router.get("/dates")
async def list_dates():
    """
    Get summary of images by date (without full image list).

    Useful for navigation/overview.
    """
    if not NAS_SCAN_PATH.exists():
        raise HTTPException(503, f"NAS path not accessible: {NAS_SCAN_PATH}")

    db = get_database()
    processed_paths = db.get_processed_image_paths()

    # Count images by date
    date_counts: dict[str, dict] = defaultdict(lambda: {"total": 0, "processed": 0})

    for ext in ['*.jpg', '*.jpeg', '*.png', '*.JPG', '*.JPEG', '*.PNG']:
        for img_path in NAS_SCAN_PATH.glob(ext):
            # Skip macOS resource forks and back images
            if img_path.name.startswith('._'):
                continue
            if '-back' in img_path.stem.lower():
                continue

            img_date, _ = parse_filename(img_path.name)
            date_counts[img_date]["total"] += 1

            if str(img_path) in processed_paths:
                date_counts[img_date]["processed"] += 1

    # Build response
    dates = []
    for img_date in sorted(date_counts.keys(), reverse=True):
        counts = date_counts[img_date]
        dates.append({
            "date": img_date,
            "total": counts["total"],
            "processed": counts["processed"],
            "new": counts["total"] - counts["processed"],
        })

    return {
        "dates": dates,
        "total": sum(d["total"] for d in dates),
        "total_processed": sum(d["processed"] for d in dates),
        "total_new": sum(d["new"] for d in dates),
    }


@router.get("/view/{filename:path}")
async def get_image(
    filename: str,
    raw: bool = Query(False, description="Return raw unprocessed image"),
    rotate: Optional[bool] = Query(None, description="Override rotation setting"),
):
    """
    Serve an image from the NAS folder, optionally processed.
    """
    # Handle both just filename and full path
    if filename.startswith("/"):
        image_path = Path(filename)
    else:
        image_path = NAS_SCAN_PATH / filename

    if not image_path.exists():
        raise HTTPException(404, f"Image not found: {filename}")

    if raw:
        return FileResponse(str(image_path))

    # Determine rotation setting
    should_rotate = rotate if rotate is not None else ROTATE_IMAGES

    # Process image
    image_data = process_card_image(
        image_path,
        rotate=should_rotate,
        crop=True,
        enhance=True,
    )

    return Response(content=image_data, media_type="image/jpeg")


@router.get("/thumbnail/{filename:path}")
async def get_thumbnail(
    filename: str,
    size: int = Query(200, description="Thumbnail width in pixels"),
    rotate: Optional[bool] = Query(None, description="Override rotation setting"),
):
    """
    Serve a thumbnail of an image.
    """
    if filename.startswith("/"):
        image_path = Path(filename)
    else:
        image_path = NAS_SCAN_PATH / filename

    if not image_path.exists():
        raise HTTPException(404, f"Image not found: {filename}")

    should_rotate = rotate if rotate is not None else ROTATE_IMAGES

    # Process with target width for thumbnail
    image_data = process_card_image(
        image_path,
        rotate=should_rotate,
        crop=True,
        enhance=False,  # Skip enhancement for thumbnails
        target_width=size,
    )

    return Response(content=image_data, media_type="image/jpeg")


@router.delete("/delete/{filename:path}")
async def delete_image(filename: str):
    """Delete an image from the NAS folder."""
    if filename.startswith("/"):
        image_path = Path(filename)
    else:
        image_path = NAS_SCAN_PATH / filename

    if not image_path.exists():
        raise HTTPException(404, f"Image not found: {filename}")

    # Safety check - only allow deleting from NAS scan path
    try:
        image_path.resolve().relative_to(NAS_SCAN_PATH.resolve())
    except ValueError:
        raise HTTPException(403, "Cannot delete files outside scan folder")

    image_path.unlink()
    return {"deleted": filename}


@router.post("/delete-multiple")
async def delete_multiple_images(filenames: list[str]):
    """Delete multiple images from the NAS folder."""
    deleted = []
    errors = []

    for filename in filenames:
        if filename.startswith("/"):
            image_path = Path(filename)
        else:
            image_path = NAS_SCAN_PATH / filename

        if not image_path.exists():
            errors.append({"filename": filename, "error": "Not found"})
            continue

        # Safety check
        try:
            image_path.resolve().relative_to(NAS_SCAN_PATH.resolve())
        except ValueError:
            errors.append({"filename": filename, "error": "Outside scan folder"})
            continue

        try:
            image_path.unlink()
            deleted.append(filename)
        except Exception as e:
            errors.append({"filename": filename, "error": str(e)})

    return {"deleted": deleted, "errors": errors}


@router.get("/config")
async def get_config():
    """Get image processing configuration."""
    return {
        "nas_path": str(NAS_SCAN_PATH),
        "nas_accessible": NAS_SCAN_PATH.exists(),
        "rotate_images": ROTATE_IMAGES,
    }


@router.post("/config")
async def update_config(rotate: Optional[bool] = None):
    """
    Update image processing configuration.

    Note: This only affects runtime. For persistence, set environment variables.
    """
    global ROTATE_IMAGES

    if rotate is not None:
        ROTATE_IMAGES = rotate

    return {
        "rotate_images": ROTATE_IMAGES,
    }


# ============================================================================
# Queue API - File Watcher Integration
# ============================================================================

# SSE connections for broadcasting new file notifications
_sse_queues: list[asyncio.Queue] = []


def _broadcast_new_file(path: str, batch_hint: str):
    """Broadcast new file notification to all SSE connections."""
    event_data = json.dumps({
        "path": path,
        "filename": Path(path).name,
        "batch_hint": batch_hint,
    })
    for q in _sse_queues:
        try:
            q.put_nowait({"event": "new_image", "data": event_data})
        except asyncio.QueueFull:
            pass


# Register callback with watcher
register_new_file_callback(_broadcast_new_file)


class QueuedImageInfo(BaseModel):
    """Information about a queued image."""
    id: str
    filename: str
    path: str
    detected_at: str
    batch_hint: Optional[str]
    status: str


class QueueBatch(BaseModel):
    """Group of queued images by batch hint."""
    hint: str
    images: list[QueuedImageInfo]


class QueueResponse(BaseModel):
    """Response for queue listing."""
    batches: list[QueueBatch]
    total: int


class ImageWithRotation(BaseModel):
    """Image path with optional rotation."""
    path: str
    rotation_angle: int = 0  # 0, 90, 180, or 270


class CreateSessionRequest(BaseModel):
    """Request to create a session from queued images."""
    image_paths: list[str] = []  # Legacy: simple path list
    images: list[ImageWithRotation] = []  # New: paths with rotation info


@router.get("/queue", response_model=QueueResponse)
async def get_queue():
    """Get all queued images grouped by batch hint."""
    db = get_database()
    images = db.get_queued_images(status='queued')

    # Group by batch_hint
    batches_dict: dict[str, list[QueuedImageInfo]] = defaultdict(list)
    for img in images:
        hint = img.get('batch_hint') or 'unknown'
        batches_dict[hint].append(QueuedImageInfo(
            id=img['id'],
            filename=img['filename'],
            path=img['path'],
            detected_at=img['detected_at'],
            batch_hint=img.get('batch_hint'),
            status=img['status'],
        ))

    # Sort batches by hint (most recent first)
    batches = [
        QueueBatch(hint=hint, images=imgs)
        for hint, imgs in sorted(batches_dict.items(), reverse=True)
    ]

    return QueueResponse(
        batches=batches,
        total=len(images),
    )


@router.get("/queue/events")
async def queue_events():
    """SSE stream of queue updates (new files detected)."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    _sse_queues.append(queue)

    async def event_generator():
        try:
            # Send initial count
            db = get_database()
            count = db.get_queued_count()
            yield {
                "event": "init",
                "data": json.dumps({"queued_count": count})
            }

            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=30)
                    yield event
                except asyncio.TimeoutError:
                    # Send keepalive ping
                    yield {"event": "ping", "data": "{}"}
        finally:
            _sse_queues.remove(queue)

    return EventSourceResponse(event_generator())


@router.post("/queue/create-session")
async def create_session_from_queue(request: CreateSessionRequest):
    """Create a session from selected queued images."""
    db = get_database()
    session_id = str(uuid.uuid4())[:8]

    # Create session
    session = Session(
        id=session_id,
        folder=None,  # Queue-based session
        cards=[],
        bulk_settings=BulkSettings(),
    )

    # Build image list from either format
    # New format: images with rotation info
    # Legacy format: just paths
    image_list: list[tuple[str, int]] = []
    if request.images:
        image_list = [(img.path, img.rotation_angle) for img in request.images]
    else:
        image_list = [(path, 0) for path in request.image_paths]

    from app.services.ingest import attach_back
    pair_cache: dict = {}

    # Add cards from selected images
    for idx, (path, rotation) in enumerate(image_list):
        img_path = Path(path)
        card = Card(
            id=f"{session_id}-{idx:04d}",
            filename=img_path.name,
            path=path,
            status=CardStatus.PENDING,
            rotation_angle=rotation,
        )
        attach_back(card, pair_cache)  # missing_back cards cannot be approved or published
        session.cards.append(card)

        # Update queue status
        db.update_queued_status(path, 'processing')

    session.total_scanned = len(session.cards)
    db.create_session(session)

    return {"session_id": session_id, "total": len(session.cards)}


@router.post("/queue/{image_id}/ignore")
async def ignore_queued_image(image_id: str):
    """Mark a queued image as ignored (won't appear in queue)."""
    db = get_database()

    # Get the image to find its path
    images = db.get_queued_images(status='queued')
    target = next((img for img in images if img['id'] == image_id), None)

    if not target:
        raise HTTPException(404, "Queued image not found")

    db.update_queued_status(target['path'], 'ignored')
    return {"ignored": image_id}
