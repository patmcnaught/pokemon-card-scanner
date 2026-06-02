"""
Windows Scanner Server

A FastAPI server that runs on Windows and controls the Fujitsu FI-7160
scanner via TWAIN. Exposes REST API endpoints for the Linux backend to call.

Run: python scan_server.py
"""

import asyncio
import base64
import io
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from queue import Queue, Empty
from typing import Optional, List

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import uvicorn

# TWAIN import - Windows only
try:
    import twain
    TWAIN_AVAILABLE = True
except ImportError:
    TWAIN_AVAILABLE = False
    twain = None


app = FastAPI(title="Pokemon Card Scanner - Windows TWAIN Server")

# Allow cross-origin requests from the Linux server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Thread pool for scanner operations (TWAIN is not thread-safe)
_scanner_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scanner")

# Output directory for scanned images
OUTPUT_DIR = Path(tempfile.gettempdir()) / "pokemon-scans"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class ScannerStatus(BaseModel):
    available: bool
    device: Optional[str] = None
    ready: bool = False
    error: Optional[str] = None


class ScannedImage(BaseModel):
    index: int
    filename: str
    data: str  # Base64 encoded JPEG


class ScanResult(BaseModel):
    success: bool
    images: List[ScannedImage] = []
    total: int = 0
    error: Optional[str] = None
    batch_id: Optional[str] = None


class TwainScanner:
    """TWAIN-based scanner control for Fujitsu FI-7160."""

    SUPPORTED_MODELS = [
        "fujitsu",
        "fi-7160",
        "fi-7180",
        "fi-7260",
        "fi-7280",
        "paperstream",
    ]

    def __init__(self):
        self._sm: Optional[twain.SourceManager] = None
        self._source: Optional[twain.Source] = None

    def initialize(self) -> bool:
        """Initialize TWAIN Source Manager."""
        if not TWAIN_AVAILABLE:
            return False
        try:
            self._sm = twain.SourceManager(0)
            return True
        except Exception as e:
            print(f"Failed to initialize TWAIN: {e}")
            return False

    def find_scanner(self) -> Optional[str]:
        """Find a compatible scanner."""
        if not self._sm:
            if not self.initialize():
                return None

        try:
            sources = self._sm.GetSourceList()
            for source_name in sources:
                name_lower = source_name.lower()
                for model in self.SUPPORTED_MODELS:
                    if model in name_lower:
                        return source_name
            # If no specific match, return first available
            if sources:
                return sources[0]
        except Exception as e:
            print(f"Error finding scanner: {e}")
        return None

    def open(self, source_name: Optional[str] = None) -> bool:
        """Open connection to scanner."""
        if not self._sm:
            if not self.initialize():
                return False

        try:
            if source_name:
                self._source = self._sm.OpenSource(source_name)
            else:
                # Try to find a compatible scanner
                name = self.find_scanner()
                if name:
                    self._source = self._sm.OpenSource(name)
                else:
                    return False

            if self._source:
                self._configure_for_cards()
                return True
        except Exception as e:
            print(f"Error opening scanner: {e}")
        return False

    def _configure_for_cards(self):
        """Configure scanner settings for Pokemon cards."""
        if not self._source:
            return

        try:
            # Set color mode
            self._source.SetCapability(
                twain.ICAP_PIXELTYPE,
                twain.TWTY_UINT16,
                twain.TWPT_RGB
            )

            # Set resolution to 300 DPI
            self._source.SetCapability(
                twain.ICAP_XRESOLUTION,
                twain.TWTY_FIX32,
                300.0
            )
            self._source.SetCapability(
                twain.ICAP_YRESOLUTION,
                twain.TWTY_FIX32,
                300.0
            )

            # Enable ADF (automatic document feeder)
            try:
                self._source.SetCapability(
                    twain.CAP_FEEDERENABLED,
                    twain.TWTY_BOOL,
                    True
                )
            except:
                pass

            # Set page size for cards (approximately 2.75" x 3.75")
            try:
                # Units in inches
                self._source.SetCapability(
                    twain.ICAP_UNITS,
                    twain.TWTY_UINT16,
                    twain.TWUN_INCHES
                )
            except:
                pass

        except Exception as e:
            print(f"Warning: Could not set all scanner options: {e}")

    def close(self):
        """Close scanner connection."""
        if self._source:
            try:
                self._source.destroy()
            except:
                pass
            self._source = None
        if self._sm:
            try:
                self._sm.destroy()
            except:
                pass
            self._sm = None

    def scan_batch(self) -> List[bytes]:
        """Scan all cards in the ADF. Returns list of JPEG bytes."""
        if not self._source:
            if not self.open():
                raise Exception("Failed to open scanner")

        images = []

        try:
            # Request native transfer
            self._source.RequestAcquire(0, 0)  # 0, 0 = don't show UI

            while True:
                try:
                    # Acquire image
                    rv = self._source.XferImageNatively()
                    if rv:
                        handle, count = rv
                        # Convert to PIL Image
                        bmp = twain.DIBToBMFile(handle)
                        twain.GlobalHandleFree(handle)

                        # Convert BMP to JPEG
                        from PIL import Image
                        img = Image.open(io.BytesIO(bmp))

                        # Convert to RGB if needed
                        if img.mode != 'RGB':
                            img = img.convert('RGB')

                        # Save as JPEG
                        jpeg_buffer = io.BytesIO()
                        img.save(jpeg_buffer, format='JPEG', quality=95)
                        images.append(jpeg_buffer.getvalue())

                    # Check for more pages
                    state = self._source.GetXferStatus()
                    if state != twain.TWXF_PENDING:
                        break

                except twain.excDSTransferCancelled:
                    break
                except Exception as e:
                    err_str = str(e).lower()
                    if "no document" in err_str or "empty" in err_str or "feeder" in err_str:
                        break
                    raise

        except Exception as e:
            if not images:
                raise
            # If we got some images, continue with what we have
            print(f"Scan batch ended with: {e}")

        return images

    def get_status(self) -> dict:
        """Get scanner status."""
        if not TWAIN_AVAILABLE:
            return {
                "available": False,
                "error": "TWAIN not available",
            }

        try:
            if not self._sm:
                self.initialize()

            device = self.find_scanner()
            if device:
                return {
                    "available": True,
                    "device": device,
                    "ready": True,
                }
            else:
                return {
                    "available": True,
                    "device": None,
                    "ready": False,
                    "error": "No scanner found",
                }
        except Exception as e:
            return {
                "available": False,
                "error": str(e),
            }


# Global scanner instance
_scanner = TwainScanner()


@app.get("/status", response_model=ScannerStatus)
async def get_status():
    """Get scanner status."""
    loop = asyncio.get_event_loop()
    status = await loop.run_in_executor(_scanner_executor, _scanner.get_status)
    return ScannerStatus(**status)


@app.post("/scan", response_model=ScanResult)
async def scan_batch():
    """
    Scan all cards in the ADF.

    Returns all scanned images as base64-encoded JPEGs.
    """
    def do_scan():
        scanner = TwainScanner()
        try:
            scanner.open()
            images = scanner.scan_batch()
            return images
        finally:
            scanner.close()

    try:
        loop = asyncio.get_event_loop()
        images = await loop.run_in_executor(_scanner_executor, do_scan)

        # Create batch directory
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        batch_id = f"batch-{timestamp}"
        batch_dir = OUTPUT_DIR / batch_id
        batch_dir.mkdir(parents=True, exist_ok=True)

        # Save and encode images
        scanned_images = []
        for i, jpeg_data in enumerate(images, 1):
            filename = f"scan-{timestamp}-{i:03d}-front.jpg"

            # Save locally
            filepath = batch_dir / filename
            with open(filepath, 'wb') as f:
                f.write(jpeg_data)

            # Encode for response
            b64_data = base64.b64encode(jpeg_data).decode('utf-8')
            scanned_images.append(ScannedImage(
                index=i,
                filename=filename,
                data=b64_data,
            ))

        return ScanResult(
            success=True,
            images=scanned_images,
            total=len(scanned_images),
            batch_id=batch_id,
        )

    except Exception as e:
        return ScanResult(
            success=False,
            error=str(e),
        )


@app.get("/scan/stream")
async def scan_batch_stream():
    """
    Scan all cards in the ADF with streaming response.

    Returns NDJSON stream of scanned images as they complete.
    """
    result_queue: Queue = Queue()

    def do_scan():
        scanner = TwainScanner()
        try:
            scanner.open()

            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            batch_id = f"batch-{timestamp}"
            batch_dir = OUTPUT_DIR / batch_id
            batch_dir.mkdir(parents=True, exist_ok=True)

            # Put batch info first
            result_queue.put({
                "event": "started",
                "batch_id": batch_id,
            })

            images = scanner.scan_batch()

            for i, jpeg_data in enumerate(images, 1):
                filename = f"scan-{timestamp}-{i:03d}-front.jpg"

                # Save locally
                filepath = batch_dir / filename
                with open(filepath, 'wb') as f:
                    f.write(jpeg_data)

                # Encode and queue
                b64_data = base64.b64encode(jpeg_data).decode('utf-8')
                result_queue.put({
                    "event": "scanned",
                    "index": i,
                    "filename": filename,
                    "data": b64_data,
                })

            result_queue.put({
                "event": "complete",
                "total": len(images),
                "batch_id": batch_id,
            })

        except Exception as e:
            result_queue.put({
                "event": "error",
                "error": str(e),
            })
        finally:
            scanner.close()
            result_queue.put(None)

    async def generate():
        loop = asyncio.get_event_loop()
        scan_future = loop.run_in_executor(_scanner_executor, do_scan)

        while True:
            try:
                result = await loop.run_in_executor(
                    None, lambda: result_queue.get(timeout=0.1)
                )
                if result is None:
                    break
                yield json.dumps(result) + "\n"
            except Empty:
                if scan_future.done():
                    while True:
                        try:
                            result = result_queue.get_nowait()
                            if result is None:
                                break
                            yield json.dumps(result) + "\n"
                        except Empty:
                            break
                    break
                continue

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
    )


@app.get("/")
async def root():
    """Health check endpoint."""
    return {
        "service": "Pokemon Card Scanner - Windows TWAIN Server",
        "twain_available": TWAIN_AVAILABLE,
        "output_dir": str(OUTPUT_DIR),
    }


if __name__ == "__main__":
    print(f"Starting Windows Scanner Server...")
    print(f"TWAIN available: {TWAIN_AVAILABLE}")
    print(f"Output directory: {OUTPUT_DIR}")
    uvicorn.run(app, host="0.0.0.0", port=8080)
