"""
Remote Scanner Service

Controls the Fujitsu FI-7160 via a Windows VM running the TWAIN scan server.
Falls back to SANE if configured, or gracefully degrades if neither is available.
"""

import base64
import os
import tempfile
from pathlib import Path
from typing import Optional, Generator
from datetime import datetime

import httpx


def _auth_headers() -> dict:
    """Shared secret for the Windows scan server (SCANNER_TOKEN in .env)."""
    return {"X-Scanner-Token": os.environ.get("SCANNER_TOKEN", "")}


class ScannerNotFoundError(Exception):
    """Raised when no compatible scanner is found."""
    pass


class RemoteScannerService:
    """
    Remote scanner control via Windows VM.

    Connects to the TWAIN scan server running on a Windows machine
    with USB passthrough for the scanner.
    """

    def __init__(
        self,
        host: str = "192.168.1.185",
        port: int = 8080,
        output_dir: Optional[Path] = None,
        timeout: float = 120.0,
    ):
        self._host = host
        self._port = port
        self._base_url = f"http://{host}:{port}"
        self._base_output_dir = output_dir or Path(tempfile.gettempdir()) / "pokemon-scans"
        self._base_output_dir.mkdir(parents=True, exist_ok=True)
        self._current_batch_dir: Optional[Path] = None
        self._timeout = timeout

    @property
    def output_dir(self) -> Path:
        """Get current batch output directory."""
        return self._current_batch_dir or self._base_output_dir

    def _create_batch_dir(self) -> Path:
        """Create a new timestamped batch directory."""
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        batch_dir = self._base_output_dir / f"batch-{timestamp}"
        batch_dir.mkdir(parents=True, exist_ok=True)
        self._current_batch_dir = batch_dir
        return batch_dir

    @property
    def available(self) -> bool:
        """Check if remote scanner server is reachable."""
        try:
            with httpx.Client(headers=_auth_headers(), timeout=5.0) as client:
                response = client.get(f"{self._base_url}/")
                return response.status_code == 200
        except Exception:
            return False

    def open(self) -> None:
        """Verify connection to remote scanner server."""
        if not self.available:
            raise ScannerNotFoundError(
                f"Cannot connect to scanner server at {self._base_url}. "
                f"Ensure the Windows VM is running and the scan server is started."
            )

    def close(self) -> None:
        """No-op for remote scanner (HTTP is stateless)."""
        pass

    def scan_batch(self) -> Generator[Path, None, None]:
        """
        Scan all cards in the ADF.

        Yields paths to scanned images as they're downloaded.
        Each batch goes to its own timestamped subfolder.
        """
        batch_dir = self._create_batch_dir()

        # Call the Windows scan server
        try:
            with httpx.Client(headers=_auth_headers(), timeout=self._timeout) as client:
                response = client.post(f"{self._base_url}/scan")
                response.raise_for_status()

                result = response.json()

                if not result.get("success"):
                    error = result.get("error", "Unknown error")
                    raise ScannerNotFoundError(f"Scan failed: {error}")

                # Process each image
                for img in result.get("images", []):
                    filename = img["filename"]
                    b64_data = img["data"]

                    # Decode and save
                    jpeg_data = base64.b64decode(b64_data)
                    filepath = batch_dir / filename
                    with open(filepath, "wb") as f:
                        f.write(jpeg_data)

                    yield filepath

        except httpx.HTTPError as e:
            raise ScannerNotFoundError(f"HTTP error communicating with scanner: {e}")

    def scan_batch_streaming(self) -> Generator[Path, None, None]:
        """
        Scan all cards with streaming response.

        Uses NDJSON streaming endpoint for real-time progress.
        """
        batch_dir = self._create_batch_dir()

        try:
            with httpx.Client(headers=_auth_headers(), timeout=self._timeout) as client:
                with client.stream("GET", f"{self._base_url}/scan/stream") as response:
                    response.raise_for_status()

                    for line in response.iter_lines():
                        if not line:
                            continue

                        import json
                        event = json.loads(line)

                        if event.get("event") == "error":
                            raise ScannerNotFoundError(f"Scan failed: {event.get('error')}")

                        if event.get("event") == "scanned":
                            filename = event["filename"]
                            b64_data = event["data"]

                            # Decode and save
                            jpeg_data = base64.b64decode(b64_data)
                            filepath = batch_dir / filename
                            with open(filepath, "wb") as f:
                                f.write(jpeg_data)

                            yield filepath

                        if event.get("event") == "complete":
                            break

        except httpx.HTTPError as e:
            raise ScannerNotFoundError(f"HTTP error communicating with scanner: {e}")

    def scan_single(self) -> Optional[Path]:
        """Scan a single card."""
        for path in self.scan_batch():
            return path
        return None

    def get_status(self) -> dict:
        """Get scanner status from remote server."""
        try:
            with httpx.Client(headers=_auth_headers(), timeout=5.0) as client:
                response = client.get(f"{self._base_url}/status")
                response.raise_for_status()
                return response.json()
        except httpx.ConnectError:
            return {
                "available": False,
                "error": f"Cannot connect to scanner server at {self._base_url}",
            }
        except httpx.HTTPError as e:
            return {
                "available": False,
                "error": f"HTTP error: {e}",
            }
        except Exception as e:
            return {
                "available": False,
                "error": str(e),
            }

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# Legacy SANE support (optional fallback)
try:
    import sane
    SANE_AVAILABLE = True
except ImportError:
    SANE_AVAILABLE = False
    sane = None


class ScannerService(RemoteScannerService):
    """
    Scanner service that uses the remote Windows VM.

    This is the main scanner service class. It inherits from RemoteScannerService
    and can be configured via environment variables.
    """

    def __init__(self, output_dir: Optional[Path] = None):
        # Get config from environment
        host = os.environ.get("SCANNER_HOST", "192.168.1.148")
        port = int(os.environ.get("SCANNER_PORT", "8080"))
        timeout = float(os.environ.get("SCANNER_TIMEOUT", "120"))

        super().__init__(
            host=host,
            port=port,
            output_dir=output_dir,
            timeout=timeout,
        )


# Singleton instance for the app
_scanner_service: Optional[ScannerService] = None


def get_scanner_service(output_dir: Optional[Path] = None) -> ScannerService:
    """Get or create the scanner service singleton."""
    global _scanner_service
    if _scanner_service is None:
        _scanner_service = ScannerService(output_dir)
    return _scanner_service
