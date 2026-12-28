"""Synthetic scan fixtures (simulated, not physical scans)."""

import io
import sys
from pathlib import Path

import cv2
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


# ---------------------------------------------------------------- realistic scans
# Card art is drawn at CW x CH, then placed on a light "scanner bed" canvas
# with skew and offset, like a real ADF scan.

CW, CH = 252, 352


def _card_back(design: str, i: int) -> np.ndarray:
    y, x = np.mgrid[0:CH, 0:CW]
    rng = np.random.default_rng(7000 + i)
    if design == "en":     # blue swirl with a centred ball
        r = np.hypot(x - CW / 2, y - CH / 2)
        b = np.zeros((CH, CW, 3), np.float32)
        b[..., 2] = 140 + 70 * np.cos(r / 11 + np.arctan2(y - CH / 2, x - CW / 2) * 3)
        b[..., 1] = 70 + 20 * np.sin(r / 17)
        b[..., 0] = 30
        ball = r < 46
        b[ball] = [235, 40, 40]
        b[ball & (y > CH / 2)] = [240, 240, 240]
        b[:30, :120] = [250, 210, 40]      # logo block, top left (not 180 symmetric)
    elif design == "jp":   # different palette and layout
        b = np.zeros((CH, CW, 3), np.float32)
        b[..., 0] = 200 + 40 * np.sin(x / 9)
        b[..., 1] = 120 + 60 * np.cos(y / 13)
        b[..., 2] = 40
        b[CH // 3: 2 * CH // 3, CW // 4: 3 * CW // 4] = [250, 250, 250]
    else:                  # "old" design: banded
        b = np.zeros((CH, CW, 3), np.float32)
        b[..., 2] = 90 + 80 * ((y // 22) % 2)
        b[..., 0] = 60 + 60 * ((x // 30) % 2)
        b[..., 1] = 90
    return np.clip(b + rng.normal(0, 5, b.shape), 0, 255)


def _card_front(i: int, kind: str = "normal") -> np.ndarray:
    rng = np.random.default_rng(100 + i if kind != "energy" else 42)
    f = np.full((CH, CW, 3), 235.0)
    f[8:-8, 8:-8] = rng.integers(150, 255, 3)            # frame colour
    art = rng.integers(0, 255, size=(5, 6, 3)).astype(np.float32)
    art = cv2.resize(art, (CW - 40, 140), interpolation=cv2.INTER_NEAREST)
    if kind == "bluish":   # art dominated by back-like blues
        art[..., 0] *= 0.2; art[..., 1] *= 0.5; art[..., 2] = 140 + art[..., 2] * 0.4
        f[8:-8, 8:-8] = [40, 70, 170]
    f[40:180, 20:CW - 20] = art
    for k in range(6):                                    # text lines
        yy = 200 + k * 22
        f[yy:yy + 6, 24:24 + int(rng.integers(80, 200))] = 30
    if kind == "energy":   # identical artwork every time, only sensor noise differs
        rng = np.random.default_rng(9000 + i)
    return np.clip(f + rng.normal(0, 4, f.shape), 0, 255)


def scan_page(card: np.ndarray, angle: float = 0.0, dx: int = 0, dy: int = 0, mirror: bool = False) -> bytes:
    bg = 244.0
    canvas = np.full((CH + 120, CW + 100, 3), bg, np.float32)
    if mirror:
        card = card[:, ::-1]
    y0, x0 = 60 + dy, 50 + dx
    canvas[y0:y0 + CH, x0:x0 + CW] = card
    M = cv2.getRotationMatrix2D((x0 + CW / 2, y0 + CH / 2), angle, 1.0)
    rot = cv2.warpAffine(canvas, M, (canvas.shape[1], canvas.shape[0]), borderValue=(bg, bg, bg))
    return _jpeg(np.clip(rot, 0, 255))


def sheet_pages(i: int, design: str = "en", kind: str = "normal", rng=None):
    """Front and back scans of one physical sheet (same skew/offset, back mirrored)."""
    rng = rng or np.random.default_rng(i)
    angle = float(rng.uniform(-2.5, 2.5)); dx = int(rng.integers(-25, 25)); dy = int(rng.integers(-25, 25))
    front = scan_page(_card_front(i, kind), angle, dx, dy)
    back = scan_page(_card_back(design, i), -angle, -dx, dy, mirror=False)
    return front, back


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
