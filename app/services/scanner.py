"""
SANE Scanner Service

Controls the Fujitsu FI-7160 document scanner via SANE (Scanner Access Now Easy).
Requires: libsane-dev, sane-utils system packages + python-sane pip package

Note: This module will gracefully degrade if SANE is not available,
allowing the app to work with pre-scanned images.
"""

import os
import tempfile
from pathlib import Path
from typing import Optional, Generator
from datetime import datetime

try:
    import sane
    SANE_AVAILABLE = True
except ImportError:
    SANE_AVAILABLE = False
    sane = None


class ScannerNotFoundError(Exception):
    """Raised when no compatible scanner is found."""
    pass


class ScannerService:
    """
    SANE-based scanner control.

    Supports the Fujitsu FI-7160 auto-document feeder.
    """

    SUPPORTED_MODELS = [
        "fujitsu",
        "fi-7160",
        "fi-7180",
        "fi-7260",
        "fi-7280",
    ]

    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or Path(tempfile.gettempdir()) / "pokemon-scans"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._device = None
        self._initialized = False

    @property
    def available(self) -> bool:
        """Check if SANE is available."""
        return SANE_AVAILABLE

    def initialize(self) -> None:
        """Initialize SANE and find the scanner."""
        if not SANE_AVAILABLE:
            raise ImportError(
                "python-sane not installed. Run: pip install python-sane\n"
                "Also ensure libsane-dev is installed: sudo apt install libsane-dev sane-utils"
            )

        if self._initialized:
            return

        sane.init()
        self._initialized = True

    def find_scanner(self) -> Optional[str]:
        """
        Find a compatible scanner.

        Returns device name or None if not found.
        """
        self.initialize()

        devices = sane.get_devices()
        for device in devices:
            name, vendor, model, dev_type = device
            # Check if it's a supported model
            model_lower = model.lower() if model else ""
            vendor_lower = vendor.lower() if vendor else ""

            for supported in self.SUPPORTED_MODELS:
                if supported in model_lower or supported in vendor_lower:
                    return name

        return None

    def open(self) -> None:
        """Open connection to the scanner."""
        device_name = self.find_scanner()
        if not device_name:
            raise ScannerNotFoundError(
                "No compatible scanner found. Ensure the Fujitsu FI-7160 is connected "
                "and USB passthrough is configured in Proxmox."
            )

        self._device = sane.open(device_name)

        # Configure for Pokemon cards (2.5" x 3.5" at 300 DPI)
        # These settings may need adjustment based on actual scanner capabilities
        try:
            self._device.mode = 'color'
            self._device.resolution = 300

            # Card dimensions in mm (approximate)
            # 2.5" x 3.5" = 63.5mm x 88.9mm
            # Add some margin for the scanner
            self._device.br_x = 70  # Bottom-right X (width)
            self._device.br_y = 95  # Bottom-right Y (height)

            # Enable duplex if available (for front/back)
            if hasattr(self._device, 'source'):
                # Try to set ADF duplex mode
                try:
                    self._device.source = 'ADF Duplex'
                except Exception:
                    try:
                        self._device.source = 'ADF'
                    except Exception:
                        pass

        except Exception as e:
            print(f"Warning: Could not configure all scanner options: {e}")

    def close(self) -> None:
        """Close the scanner connection."""
        if self._device:
            self._device.close()
            self._device = None

    def scan_batch(self) -> Generator[Path, None, None]:
        """
        Scan all cards in the ADF.

        Yields paths to scanned images as they complete.
        Uses naming convention: scan-{timestamp}-{index}-front.jpg
        """
        if not self._device:
            self.open()

        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        index = 1

        try:
            while True:
                try:
                    # Scan one page
                    image = self._device.snap()

                    # Save as JPEG
                    filename = f"scan-{timestamp}-{index:03d}-front.jpg"
                    filepath = self.output_dir / filename
                    image.save(str(filepath), "JPEG", quality=95)

                    yield filepath
                    index += 1

                except Exception as e:
                    # End of pages in ADF
                    if "no document" in str(e).lower() or "empty" in str(e).lower():
                        break
                    raise

        finally:
            pass  # Keep device open for potential next batch

    def scan_single(self) -> Optional[Path]:
        """Scan a single card."""
        for path in self.scan_batch():
            return path
        return None

    def get_status(self) -> dict:
        """Get scanner status."""
        if not SANE_AVAILABLE:
            return {
                "available": False,
                "error": "SANE not installed",
            }

        try:
            device_name = self.find_scanner()
            if device_name:
                return {
                    "available": True,
                    "device": device_name,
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
                "available": True,
                "error": str(e),
            }

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# Singleton instance for the app
_scanner_service: Optional[ScannerService] = None


def get_scanner_service(output_dir: Optional[Path] = None) -> ScannerService:
    """Get or create the scanner service singleton."""
    global _scanner_service
    if _scanner_service is None:
        _scanner_service = ScannerService(output_dir)
    return _scanner_service
