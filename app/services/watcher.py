"""
File Watcher Service

Monitors the NAS scan folder for new card images using watchfiles.
"""

import asyncio
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from watchfiles import awatch, Change

from app.services.database import get_database


class FileWatcherService:
    """Watches NAS folder for new card scan images."""

    def __init__(
        self,
        watch_path: Path,
        on_new_file: Optional[Callable[[str, str], None]] = None,
        batch_gap_minutes: int = 5,
    ):
        self.watch_path = watch_path
        self.on_new_file = on_new_file
        self.batch_gap_minutes = batch_gap_minutes
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._last_detection_time: Optional[datetime] = None
        self._current_batch_hint: Optional[str] = None

    async def start(self):
        """Start watching for file changes."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._watch_loop())
        print(f"File watcher started for {self.watch_path}")

    async def stop(self):
        """Stop the watcher."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        print("File watcher stopped")

    def _is_card_image(self, path: Path) -> bool:
        """Check if file is a valid card image."""
        if path.suffix.lower() not in {'.jpg', '.jpeg', '.png'}:
            return False
        if path.name.startswith('._'):  # macOS resource fork
            return False
        if path.name.startswith('.'):  # Hidden file
            return False
        if '-back' in path.stem.lower():  # Back of card
            return False
        return True

    def _get_batch_hint(self) -> str:
        """Generate batch hint based on time gaps."""
        now = datetime.now()

        if self._last_detection_time is None:
            # First detection, create new batch
            self._current_batch_hint = now.strftime("%Y%m%d-%H%M")
        elif now - self._last_detection_time > timedelta(minutes=self.batch_gap_minutes):
            # Gap detected, create new batch
            self._current_batch_hint = now.strftime("%Y%m%d-%H%M")

        self._last_detection_time = now
        return self._current_batch_hint or now.strftime("%Y%m%d-%H%M")

    async def _watch_loop(self):
        """Main watch loop."""
        db = get_database()

        try:
            async for changes in awatch(self.watch_path, recursive=False):
                if not self._running:
                    break

                for change_type, path_str in changes:
                    if change_type != Change.added:
                        continue

                    path = Path(path_str)
                    if not self._is_card_image(path):
                        continue

                    # Check if already queued or processed
                    if db.is_image_queued_or_processed(str(path)):
                        continue

                    # Add to queue
                    batch_hint = self._get_batch_hint()
                    image_id = db.add_queued_image(
                        path=str(path),
                        filename=path.name,
                        batch_hint=batch_hint,
                    )

                    if image_id:
                        print(f"Queued new image: {path.name} (batch: {batch_hint})")

                        # Notify callback
                        if self.on_new_file:
                            self.on_new_file(str(path), batch_hint)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"File watcher error: {e}")

    async def scan_existing(self):
        """Scan for existing unprocessed images on startup."""
        db = get_database()

        if not self.watch_path.exists():
            print(f"Watch path does not exist: {self.watch_path}")
            return

        count = 0
        for ext in ['*.jpg', '*.jpeg', '*.png', '*.JPG', '*.JPEG', '*.PNG']:
            for img_path in self.watch_path.glob(ext):
                if not self._is_card_image(img_path):
                    continue

                if db.is_image_queued_or_processed(str(img_path)):
                    continue

                # Add to queue (all existing get "startup" batch hint)
                image_id = db.add_queued_image(
                    path=str(img_path),
                    filename=img_path.name,
                    batch_hint="startup",
                )
                if image_id:
                    count += 1

        if count > 0:
            print(f"Queued {count} existing images from {self.watch_path}")


# Singleton and callbacks
_watcher: Optional[FileWatcherService] = None
_new_file_callbacks: list[Callable[[str, str], None]] = []


def get_watcher() -> Optional[FileWatcherService]:
    """Get the file watcher instance."""
    return _watcher


def set_watcher(watcher: FileWatcherService):
    """Set the file watcher instance."""
    global _watcher
    _watcher = watcher


def register_new_file_callback(callback: Callable[[str, str], None]):
    """Register a callback for new file notifications."""
    _new_file_callbacks.append(callback)


def notify_new_file(path: str, batch_hint: str):
    """Notify all registered callbacks of a new file."""
    for cb in _new_file_callbacks:
        try:
            cb(path, batch_hint)
        except Exception as e:
            print(f"Callback error: {e}")
