"""
Scanner API endpoints.

Controls the SANE scanner for direct card scanning.
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue, Empty
from typing import Optional
from threading import Thread

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.services.scanner import get_scanner_service, ScannerNotFoundError


router = APIRouter(prefix="/api/scanner", tags=["scanner"])

# Thread pool for scanner operations (SANE is not thread-safe, use single thread)
_scanner_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scanner")


class ScannerStatus(BaseModel):
    available: bool
    device: Optional[str] = None
    ready: bool = False
    error: Optional[str] = None


@router.get("/status", response_model=ScannerStatus)
async def get_status():
    """Get scanner status."""
    scanner = get_scanner_service()
    # Run in thread pool since SANE operations can block
    loop = asyncio.get_event_loop()
    status = await loop.run_in_executor(_scanner_executor, scanner.get_status)
    return ScannerStatus(**status)


@router.get("/scan")
async def scan_batch():
    """
    Scan all cards in the ADF.

    Returns SSE stream of scan events as cards are processed.
    """
    scanner = get_scanner_service()

    if not scanner.available:
        raise HTTPException(
            503,
            "Scanner not available. Ensure the Windows scan server is running at the configured address."
        )

    # Use a queue to communicate between scanner thread and async generator
    result_queue: Queue = Queue()

    def run_scan():
        """Run the scan in a separate thread."""
        try:
            scanner.open()
            index = 0
            for image_path in scanner.scan_batch():
                index += 1
                result_queue.put({
                    "event": "scanned",
                    "data": json.dumps({
                        "index": index,
                        "path": str(image_path),
                        "filename": image_path.name,
                    })
                })
            result_queue.put({
                "event": "complete",
                "data": json.dumps({"total": index})
            })
        except ScannerNotFoundError as e:
            result_queue.put({
                "event": "error",
                "data": json.dumps({"error": str(e)})
            })
        except Exception as e:
            result_queue.put({
                "event": "error",
                "data": json.dumps({"error": f"Scan failed: {str(e)}"})
            })
        finally:
            scanner.close()
            result_queue.put(None)  # Signal completion

    async def scan_events():
        # Start scanner in thread pool
        loop = asyncio.get_event_loop()
        scan_future = loop.run_in_executor(_scanner_executor, run_scan)

        # Yield results as they come in
        while True:
            # Poll queue with small timeout to stay async-friendly
            try:
                result = await loop.run_in_executor(
                    None, lambda: result_queue.get(timeout=0.1)
                )
                if result is None:
                    break
                yield result
            except Empty:
                # Check if scan thread is still running
                if scan_future.done():
                    # Drain any remaining items
                    while True:
                        try:
                            result = result_queue.get_nowait()
                            if result is None:
                                break
                            yield result
                        except Empty:
                            break
                    break
                continue

    return EventSourceResponse(scan_events())


@router.get("/output-dir")
async def get_output_dir():
    """Get the scanner output directory."""
    scanner = get_scanner_service()
    return {"output_dir": str(scanner.output_dir)}


@router.get("/batches")
async def list_batches():
    """
    List all past scan batches.

    Returns batches sorted by date (newest first) with image counts.
    """
    scanner = get_scanner_service()
    base_dir = scanner._base_output_dir

    batches = []

    # Find batch directories
    if base_dir.exists():
        for item in sorted(base_dir.iterdir(), reverse=True):
            if item.is_dir() and item.name.startswith("batch-"):
                # Count images in batch
                images = list(item.glob("*.jpg")) + list(item.glob("*.jpeg")) + list(item.glob("*.png"))
                images = [img for img in images if "-back" not in img.stem.lower()]

                if images:
                    # Parse timestamp from batch name (batch-YYYYMMDD-HHMMSS)
                    try:
                        timestamp = item.name.replace("batch-", "")
                        date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
                        time_str = f"{timestamp[9:11]}:{timestamp[11:13]}:{timestamp[13:15]}"
                    except (IndexError, ValueError):
                        date_str = "Unknown"
                        time_str = ""

                    batches.append({
                        "id": item.name,
                        "path": str(item),
                        "date": date_str,
                        "time": time_str,
                        "count": len(images),
                        "images": [
                            {
                                "filename": img.name,
                                "path": str(img),
                            }
                            for img in sorted(images)
                        ]
                    })

        # Also check for loose images in base directory (old scans)
        loose_images = list(base_dir.glob("scan-*.jpg")) + list(base_dir.glob("scan-*.jpeg"))
        loose_images = [img for img in loose_images if "-back" not in img.stem.lower()]

        if loose_images:
            batches.append({
                "id": "unsorted",
                "path": str(base_dir),
                "date": "Previous",
                "time": "",
                "count": len(loose_images),
                "images": [
                    {
                        "filename": img.name,
                        "path": str(img),
                    }
                    for img in sorted(loose_images)
                ]
            })

    return {"batches": batches, "total": sum(b["count"] for b in batches)}


@router.delete("/batches/{batch_id}")
async def delete_batch(batch_id: str):
    """Delete an entire batch and all its images."""
    import shutil

    scanner = get_scanner_service()
    base_dir = scanner._base_output_dir

    if batch_id == "unsorted":
        # Delete loose images in base directory
        deleted = 0
        for img in list(base_dir.glob("scan-*.jpg")) + list(base_dir.glob("scan-*.jpeg")):
            img.unlink()
            deleted += 1
        return {"deleted": deleted, "batch_id": batch_id}

    batch_dir = base_dir / batch_id
    if not batch_dir.exists():
        raise HTTPException(404, "Batch not found")

    # Count images before deletion
    images = list(batch_dir.glob("*.jpg")) + list(batch_dir.glob("*.jpeg"))
    count = len(images)

    # Delete the entire batch directory
    shutil.rmtree(batch_dir)

    return {"deleted": count, "batch_id": batch_id}


@router.delete("/batches/{batch_id}/images/{filename}")
async def delete_batch_image(batch_id: str, filename: str):
    """Delete a single image from a batch."""
    scanner = get_scanner_service()
    base_dir = scanner._base_output_dir

    if batch_id == "unsorted":
        image_path = base_dir / filename
    else:
        image_path = base_dir / batch_id / filename

    if not image_path.exists():
        raise HTTPException(404, "Image not found")

    image_path.unlink()

    # If batch directory is now empty, remove it
    if batch_id != "unsorted":
        batch_dir = base_dir / batch_id
        remaining = list(batch_dir.glob("*.jpg")) + list(batch_dir.glob("*.jpeg"))
        if not remaining:
            batch_dir.rmdir()

    return {"deleted": filename, "batch_id": batch_id}


@router.get("/batches/{batch_id}/images/{filename}")
async def get_batch_image(batch_id: str, filename: str, raw: bool = False):
    """Serve a processed image from a batch."""
    from fastapi.responses import Response, FileResponse
    from app.services.image_processing import process_card_image

    scanner = get_scanner_service()
    base_dir = scanner._base_output_dir

    if batch_id == "unsorted":
        image_path = base_dir / filename
    else:
        image_path = base_dir / batch_id / filename

    if not image_path.exists():
        raise HTTPException(404, "Image not found")

    if raw:
        return FileResponse(str(image_path))

    # Process image with OpenCV card detection
    image_data = process_card_image(image_path, rotate=True, crop=True)

    return Response(content=image_data, media_type="image/jpeg")
