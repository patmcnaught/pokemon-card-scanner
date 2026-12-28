"""Synthetic scan fixtures (simulated, not physical scans)."""

import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "windows-scanner"))
from batch_writer import BatchWriter  # noqa: E402

W, H = 126, 176  # small card-shaped images keep tests fast

_BACK_BASE = None


def _jpeg(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr.astype(np.uint8)).save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def front_bytes(i: int) -> bytes:
    rng = np.random.default_rng(1000 + i)
    base = rng.integers(0, 255, size=(4, 4, 3)).astype(np.float32)
    img = np.kron(base, np.ones((H // 4 + 1, W // 4 + 1, 1)))[:H, :W]
    img += rng.normal(0, 12, img.shape)
    return _jpeg(np.clip(img, 0, 255))


def back_bytes(i: int) -> bytes:
    global _BACK_BASE
    if _BACK_BASE is None:
        y, x = np.mgrid[0:H, 0:W]
        r = np.hypot(x - W / 2, y - H / 2)
        b = np.zeros((H, W, 3), np.float32)
        b[..., 2] = 150 + 60 * np.cos(r / 9)
        b[..., 0] = 30 + 20 * np.sin(r / 13)
        b[..., 1] = 60
        _BACK_BASE = b
    rng = np.random.default_rng(5000 + i)
    return _jpeg(np.clip(_BACK_BASE + rng.normal(0, 6, _BACK_BASE.shape), 0, 255))


def blank_bytes() -> bytes:
    return _jpeg(np.full((H, W, 3), 250, np.float32))


def write_manifest_batch(root: Path, n: int, batch_id: str = "batch-test") -> Path:
    bw = BatchWriter(root, batch_id, duplex=True)
    for i in range(n):
        bw.add_page(front_bytes(i))
        bw.add_page(back_bytes(i))
    bw.finish("complete")
    return bw.dir


def write_named(folder: Path, n: int, prefix: str = "card") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(1, n + 1):
        (folder / f"{prefix}-{i:03d}-front.jpg").write_bytes(front_bytes(i))
        (folder / f"{prefix}-{i:03d}-back.jpg").write_bytes(back_bytes(i))
    return folder


def write_legacy_all_front(folder: Path, n_cards: int) -> Path:
    """Old scan_server.py output: every page called -front, fronts and backs alternate."""
    folder.mkdir(parents=True, exist_ok=True)
    k = 1
    for i in range(n_cards):
        (folder / f"scan-20260101-000000-{k:03d}-front.jpg").write_bytes(front_bytes(i)); k += 1
        (folder / f"scan-20260101-000000-{k:03d}-front.jpg").write_bytes(back_bytes(i)); k += 1
    return folder
