"""Image derivatives and DPI-aware cropping (simulated: synthetic scans drawn here).
Physical overscan regression: tests/test_physical_fixtures.py (private)."""

import hashlib
import json

import cv2
import numpy as np
import pytest

from app.services import card_visual as cv
from app.services.card_visual import crop_card_checked, customer_crop, valid_dpi

DPI = 300
CARD_W, CARD_H = int(2.5 * DPI), int(3.5 * DPI)        # 750 x 1050 px
M = int(5 / 25.4 * DPI)                                  # 5 mm overscan margin


def _navy_back() -> np.ndarray:
    """A card back with a wide dark navy border and busy swirl artwork inside (like the
    English back), rounded corners."""
    rng = np.random.default_rng(3)
    card = np.zeros((CARD_H, CARD_W, 3), np.uint8)
    card[:] = (95, 25, 15)                                           # dark navy (BGR)
    inner = card[60:-60, 60:-60]
    y, x = np.mgrid[0:inner.shape[0], 0:inner.shape[1]]
    inner[..., 0] = (150 + 80 * np.sin(np.hypot(x - 315, y - 465) / 25)).astype(np.uint8)
    inner[..., 1] = (120 + 60 * np.cos(x / 40)).astype(np.uint8)
    inner[..., 2] = (90 + 50 * np.sin(y / 33)).astype(np.uint8)
    for _ in range(60):
        cv2.circle(inner, (int(rng.integers(0, 630)), int(rng.integers(0, 930))), int(rng.integers(8, 40)),
                   tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
    return card


def _on_black(card: np.ndarray, streak_col=None) -> np.ndarray:
    """The card on a black scanner background with rounded corners (background shows in the
    corners), optionally with a thin red scanner streak that must survive untouched."""
    canvas = np.zeros((CARD_H + 2 * M, CARD_W + 2 * M, 3), np.uint8)
    mask = np.zeros((CARD_H, CARD_W), np.uint8)
    r = 24
    cv2.rectangle(mask, (r, 0), (CARD_W - 1 - r, CARD_H - 1), 255, -1)
    cv2.rectangle(mask, (0, r), (CARD_W - 1, CARD_H - 1 - r), 255, -1)
    for cx, cy in ((r, r), (CARD_W - 1 - r, r), (r, CARD_H - 1 - r), (CARD_W - 1 - r, CARD_H - 1 - r)):
        cv2.circle(mask, (cx, cy), r, 255, -1)
    region = canvas[M:M + CARD_H, M:M + CARD_W]
    region[mask > 0] = card[mask > 0]
    if streak_col is not None:
        canvas[:, streak_col:streak_col + 3, 2] = np.maximum(canvas[:, streak_col:streak_col + 3, 2], 50)
    return canvas


def _front() -> np.ndarray:
    rng = np.random.default_rng(9)
    card = np.full((CARD_H, CARD_W, 3), 200, np.uint8)               # silver border
    card[40:-40, 40:-40] = (110, 90, 40)
    card[100:500, 60:-60] = rng.integers(0, 255, (400, CARD_W - 120, 3), dtype=np.uint8)
    return card


def _contains_card(crop_info, scan_shape) -> bool:
    return crop_info["cropped"] and all(v >= 3.0 for v in crop_info["margins_mm"].values())


# ---------------------------------------------------------------- DPI validation


@pytest.mark.parametrize("dpi,ok", [(600, True), ("600", True), (300.0, True), (None, False), (0, False),
                                    ("abc", False), (-5, False), (100, False), (5000, False)])
def test_dpi_validation(dpi, ok):
    assert (valid_dpi(dpi)[0] is not None) == ok


def test_dpi_inconsistent_with_image_size_is_ignored():
    d, why = valid_dpi(600, (900, 700))
    assert d is None and "smaller than a card" in why
    assert valid_dpi(300, (1155, 870))[0] == 300


# ---------------------------------------------------------------- dark navy border on black


def test_dark_navy_back_on_black_is_cropped_to_the_whole_card_with_dpi():
    scan = _on_black(_navy_back(), streak_col=600)
    view, info = customer_crop(scan, DPI)
    assert _contains_card(info, scan.shape), info
    for v in info["margins_mm"].values():
        assert 3.5 <= v <= 4.5                                        # about 4 mm of real background
    x0 = M - round(4 / 25.4 * DPI)
    assert np.array_equal(view, scan[x0:x0 + view.shape[0], x0:x0 + view.shape[1]])   # pure pixel crop
    rec, how = crop_card_checked(scan, DPI)
    assert how.startswith("detected") and rec.shape[0] > rec.shape[1]
    assert abs(rec.shape[0] / rec.shape[1] - CARD_H / CARD_W) < 0.05
    assert view[:, :, 2].max() >= 50                                  # the streak is still there


def test_dark_navy_back_on_black_without_dpi_is_never_an_inner_region():
    scan = _on_black(_navy_back())
    view, info = customer_crop(scan, None)
    if info["cropped"]:
        assert _contains_card(info, scan.shape)
    else:
        assert np.array_equal(view, scan)                             # original, unchanged
    rec, how = crop_card_checked(scan, None)
    assert rec.shape[0] * rec.shape[1] >= 0.8 * CARD_W * CARD_H, how


def test_landscape_outline_in_a_portrait_scan_is_rejected(monkeypatch):
    """Physical overscan regression: the contour finder returned a landscape piece of the back
    artwork (1296 x 879 px) inside a portrait scan."""
    scan = _on_black(_navy_back())
    land = np.array([[200, 400], [800, 400], [800, 820], [200, 820]], np.float32)   # card-shaped, landscape
    monkeypatch.setattr(cv, "measure_geometry", lambda im: (cv.Geometry(0.0, 0.5, 0.5, True), land))
    _, how = crop_card_checked(scan, None)
    assert how.startswith("rejected") and "landscape outline" in how
    _, how = crop_card_checked(scan, DPI)                              # colour detector finds the card
    assert how.startswith("detected outline (background colour)")


def test_invalid_dpi_falls_back_to_the_conservative_path():
    scan = _on_black(_navy_back())
    for bad in ("abc", -1, 5000):
        view, info = customer_crop(scan, bad)
        assert "scan DPI ignored" in info["how"]
        assert not info["cropped"] or _contains_card(info, scan.shape)


def test_front_on_black_keeps_edges_and_corners():
    scan = _on_black(_front())
    view, info = customer_crop(scan, DPI)
    assert _contains_card(info, scan.shape)
    bx0, by0, bx1, by1 = info["card_box"]
    assert 0 < bx0 < 0.1 and 0.9 < bx1 < 1 and 0 < by0 < 0.1 and 0.9 < by1 < 1


def test_hardware_cropped_scan_is_left_whole():
    card = _front()
    view, info = customer_crop(card, DPI)
    assert not info["cropped"] and np.array_equal(view, card) and info["card_box"] == [0, 0, 1, 1]


# ---------------------------------------------------------------- derivatives in processing


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_processing_derivatives_keep_the_original_and_the_whole_card(tmp_path):
    from app.services.processing import Processing
    proc = Processing(db=None, queue=None, data_dir=tmp_path / "data")
    src = tmp_path / "scan.png"
    cv2.imwrite(str(src), _on_black(_navy_back(), streak_col=500))
    before = _sha(src)
    out = proc._derivatives(str(src), "c1", "back", DPI)
    assert _sha(src) == before and out["original_back"] == str(src)
    cond = cv2.imread(out["condition_back"]); lst = cv2.imread(out["listing_back"]); th = cv2.imread(out["thumb_back"])
    assert cond.shape == lst.shape and max(th.shape[:2]) == 480
    assert cond.shape[0] >= CARD_H and cond.shape[1] >= CARD_W          # never smaller than the card
    assert out["_info"]["cropped"] and out["_info"]["dpi"] == DPI
    scan = cv2.imread(str(src))
    x0 = M - round(4 / 25.4 * DPI)
    assert np.array_equal(cond, scan[x0:x0 + cond.shape[0], x0:x0 + cond.shape[1]])   # lossless, untouched


def test_hardware_cropped_jpeg_listing_is_the_original_bytes(tmp_path):
    from app.services.processing import Processing
    proc = Processing(db=None, queue=None, data_dir=tmp_path / "data")
    src = tmp_path / "scan.jpg"
    cv2.imwrite(str(src), _front())
    out = proc._derivatives(str(src), "c2", "front", DPI)
    assert _sha(out["listing_front"]) == _sha(src) and not out["_info"]["cropped"]


def test_manifest_dpi_reaches_the_card_record(tmp_path):
    from app.services.processing import _manifest_dpi
    (tmp_path / "manifest.json").write_text(json.dumps({"dpi": 600}))
    assert _manifest_dpi(tmp_path) == 600
    assert _manifest_dpi(tmp_path / "missing") is None


def test_image_endpoint_variants(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.services.database as dbmod
    from app.models import Card, Session
    from app.services.database import DatabaseService
    from app.main import app
    db = DatabaseService(tmp_path / "s.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    orig = tmp_path / "o.png"; cv2.imwrite(str(orig), _on_black(_front()))
    cond = tmp_path / "c.png"; cv2.imwrite(str(cond), _front())
    card = Card(id="v1", filename="o.png", path=str(orig), batch_id="b", details={
        "derivatives": {"condition_front": str(cond), "crop": {"front": {"card_box": [0.1, 0.1, 0.9, 0.9]}}}})
    db.create_session(Session(id="b", folder=str(tmp_path), cards=[card]))
    c = TestClient(app)
    assert c.get("/api/cards/v1/image/front?variant=condition").content == cond.read_bytes()
    assert c.get("/api/cards/v1/image/front?variant=original").content == orig.read_bytes()
    assert c.get("/api/cards/v1/image/front?raw=true").content == orig.read_bytes()
    assert c.get("/api/cards/v1/image/front").content == orig.read_bytes()   # no listing yet: the original
    assert c.get("/api/cards/v1/image/front?variant=bogus").status_code == 400
