"""
Scanner API endpoints.

Controls the SANE scanner for direct card scanning.
"""

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.services.scanner import get_scanner_service, ScannerNotFoundError


router = APIRouter(prefix="/api/scanner", tags=["scanner"])


class ScannerStatus(BaseModel):
    available: bool
    device: Optional[str] = None
    ready: bool = False
    error: Optional[str] = None


@router.get("/status", response_model=ScannerStatus)
async def get_status():
    """Get scanner status."""
    scanner = get_scanner_service()
    status = scanner.get_status()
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
            "Scanner not available. Ensure python-sane and libsane-dev are installed."
        )

    async def scan_events():
        try:
            scanner.open()

            index = 0
            for image_path in scanner.scan_batch():
                index += 1
                yield {
                    "event": "scanned",
                    "data": {
                        "index": index,
                        "path": str(image_path),
                        "filename": image_path.name,
                    }
                }

            yield {
                "event": "complete",
                "data": {"total": index}
            }

        except ScannerNotFoundError as e:
            yield {
                "event": "error",
                "data": {"error": str(e)}
            }

        except Exception as e:
            yield {
                "event": "error",
                "data": {"error": f"Scan failed: {str(e)}"}
            }

        finally:
            scanner.close()

    return EventSourceResponse(scan_events())


@router.get("/output-dir")
async def get_output_dir():
    """Get the scanner output directory."""
    scanner = get_scanner_service()
    return {"output_dir": str(scanner.output_dir)}
