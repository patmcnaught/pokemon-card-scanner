"""Back classification from owner-confirmed back templates, scanner side metadata and crop
validation (simulated: synthetic images drawn here, no card artwork). The physical fi-7160
regression fixtures are in tests/test_physical_fixtures.py (private, skipped when absent)."""

import cv2
import numpy as np
import pytest

from app.services import card_visual as cv
from app.services.card_visual import BackLibrary, crop_card_checked
from app.services.pairing import pair_folder
from tests.fixtures import BatchWriter

CW, CH = 500, 700


def _textured(seed: int, palette) -> np.ndarray:
    """A detailed card-sized design (many local features, like printed card art)."""
    rng = np.random.default_rng(seed)
    img = np.zeros((CH, CW, 3), np.uint8)
    img[:] = palette[0]
    for _ in range(140):
        c = tuple(int(v) for v in rng.integers(0, 255, 3))
        x, y = int(rng.integers(0, CW)), int(rng.integers(0, CH))
        if rng.random() < 0.5:
            cv2.circle(img, (x, y), int(rng.integers(5, 40)), c, -1 if rng.random() < 0.5 else 3)
        else:
            cv2.putText(img, "".join(chr(int(rng.integers(65, 90))) for _ in range(5)), (x, y),
                        cv2.FONT_HERSHEY_SIMPLEX, float(rng.uniform(0.6, 1.6)), c, 2)
    cv2.rectangle(img, (0, 0), (CW - 1, CH - 1), palette[1], 18)     # dark border like a card back
    return img


BACK = _textured(1, ((120, 60, 20), (60, 20, 10)))


def _front(i: int) -> np.ndarray:
    return _textured(100 + i, ((200, 200, 200), (180, 180, 40)))


def _hardware_crop(img, rng, rotate180=False, trim=0.05, scale=(0.9, 1.1)):
    """Like the fi-7160 auto-crop: a few percent of edge lost, differently on every page."""
    h, w = img.shape[:2]
    l, r, t, b = (rng.uniform(0, trim, 4) * [w, w, h, h]).astype(int)
    out = img[t:h - b, l:w - r]
    s = rng.uniform(*scale)
    out = cv2.resize(out, None, fx=s, fy=s)
    if rotate180:
        out = cv2.rotate(out, cv2.ROTATE_180)
    ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


@pytest.fixture
def templates(tmp_path):
    d = tmp_path / "back_templates"
    d.mkdir()
    cv2.imwrite(str(d / "english_standard.jpg"), BACK)
    return d


def _page_features(img):
    return cv.PageFeatures(None, None, None, cv.match_gray(cv.crop_card(img)))


def test_back_matches_despite_cropping_scale_and_rotation(templates):
    lib = BackLibrary(None, templates)
    rng = np.random.default_rng(0)
    for k in range(8):
        m = cv.best_template_match(_page_features(_hardware_crop(BACK, rng, rotate180=k % 2 == 1)), lib.templates)
        assert m.verdict == "back", m.describe()
        assert m.inliers >= cv.BACK_MIN_INLIERS and m.ncc >= cv.BACK_MIN_NCC


def test_fronts_are_not_backs(templates):
    lib = BackLibrary(None, templates)
    rng = np.random.default_rng(1)
    for i in range(6):
        m = cv.best_template_match(_page_features(_hardware_crop(_front(i), rng)), lib.templates)
        assert m.verdict == "not_back", m.describe()


def test_implausible_transform_is_not_a_back(templates):
    """Many matches through a degenerate transform (scale far from 1) must not count."""
    lib = BackLibrary(None, templates)
    tiny = cv2.resize(BACK, None, fx=0.35, fy=0.35)                  # a third of the size
    canvas = np.full((CH, CW, 3), 30, np.uint8)
    canvas[:tiny.shape[0], :tiny.shape[1]] = tiny
    f = cv.PageFeatures(None, None, None, cv.match_gray(canvas))      # no crop: scale stays ~3x
    m = cv.best_template_match(f, lib.templates)
    assert m.verdict == "not_back" and (m.scale is None or m.scale > 1.25 or m.scale < 0.8)


def _write_batch(root, pages, bid="batch-20261229-000001", page_side=True):
    bw = BatchWriter(root, bid, duplex=True, expected_sheets=len(pages) // 2, dpi=600)
    for j, img in enumerate(pages):
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        bw.add_page(enc.tobytes(), sheet_side=("top" if j % 2 == 0 else "bottom") if page_side else None)
    bw.finish("complete")
    return bw.dir


@pytest.mark.parametrize("n", [1, 2])
def test_one_and_two_card_batches_pair_with_a_confirmed_back(tmp_path, templates, n):
    rng = np.random.default_rng(2)
    pages = []
    for i in range(n):
        pages += [_hardware_crop(_front(i), rng), _hardware_crop(BACK, rng)]
    res = pair_folder(_write_batch(tmp_path, pages), library=BackLibrary(None, templates), first_side="front")
    assert [p.status for p in res.pairs] == ["paired"] * n and not res.quarantined
    assert all(p.front.name < p.back.name for p in res.pairs)       # front first, back second


def test_without_a_back_reference_small_batches_stay_quarantined(tmp_path):
    rng = np.random.default_rng(3)
    pages = [_hardware_crop(_front(0), rng), _hardware_crop(BACK, rng)]
    res = pair_folder(_write_batch(tmp_path, pages), library=BackLibrary(), first_side="front")
    assert not res.pairs and res.quarantined


def test_unknown_back_design_is_an_anomaly_not_a_guess(tmp_path, templates):
    """A back that matches no confirmed template (e.g. a Japanese back) next to a front:
    both look like fronts, so the sheet is quarantined."""
    rng = np.random.default_rng(4)
    other_back = _textured(55, ((20, 120, 200), (10, 60, 120)))
    pages = [_hardware_crop(_front(0), rng), _hardware_crop(other_back, rng)]
    res = pair_folder(_write_batch(tmp_path, pages), library=BackLibrary(None, templates), first_side="front")
    assert not res.pairs and res.quarantined


def test_back_delivered_on_the_front_side_is_quarantined(tmp_path, templates):
    """Loaded the other way up: the confirmed back arrives first (top). Never paired silently."""
    rng = np.random.default_rng(5)
    pages = [_hardware_crop(BACK, rng), _hardware_crop(_front(0), rng),
             _hardware_crop(_front(1), rng), _hardware_crop(BACK, rng)]
    res = pair_folder(_write_batch(tmp_path, pages), library=BackLibrary(None, templates), first_side="front")
    assert not res.pairs
    assert any("reversed" in q.reason or "expected" in q.reason for q in res.quarantined)


def test_side_metadata_must_alternate(tmp_path, templates):
    rng = np.random.default_rng(6)
    bw = BatchWriter(tmp_path, "batch-20261229-000002", duplex=True, expected_sheets=1, dpi=600)
    for img, side in ((_hardware_crop(_front(0), rng), "top"), (_hardware_crop(BACK, rng), "top")):
        ok, enc = cv2.imencode(".jpg", img)
        bw.add_page(enc.tobytes(), sheet_side=side)
    bw.finish("complete")
    res = pair_folder(bw.dir, library=BackLibrary(None, templates), first_side="front")
    assert not res.pairs and res.quarantined


# ---------------------------------------------------------------- crop validation


def test_dark_bordered_back_is_never_cropped_to_its_artwork(monkeypatch):
    """Regression (physical scan 2026-12-29): a hardware-cropped back with a dark border looked
    like it had a background, and the contour detector returned a rotated card-shaped piece of
    the artwork (41% of the image). The crop guard must reject it and keep the original."""
    img = BACK.copy()
    cv2.rectangle(img, (0, 0), (CW - 1, CH - 1), (15, 10, 5), 24)      # uniform dark edge
    assert cv.has_background(img)
    inner = np.array([[140, 180], [360, 180], [360, 488], [140, 488]], np.float32)   # card aspect, art around it
    monkeypatch.setattr(cv, "measure_geometry", lambda im: (cv.Geometry(0.0, 0.5, 0.48, True), inner))
    card, how = crop_card_checked(img)
    assert card.shape == img.shape and np.array_equal(card, img)
    assert how.startswith("rejected") and "scanner background" in how


def test_scan_with_background_is_still_cropped_to_the_card():
    canvas = np.full((CH + 200, CW + 160, 3), 244, np.uint8)
    canvas[100:100 + CH, 80:80 + CW] = _front(0)
    card, how = crop_card_checked(canvas)
    assert how == "detected outline"
    assert abs(card.shape[0] / card.shape[1] - CH / CW) < 0.06


def test_crop_with_wrong_aspect_or_physical_size_is_rejected():
    canvas = np.full((900, 900, 3), 244, np.uint8)
    canvas[200:700, 200:700] = _front(1)[:500, :500]                    # square: not a card
    assert crop_card_checked(canvas)[1].startswith("rejected")
    canvas = np.full((2600, 2000, 3), 244, np.uint8)
    canvas[900:900 + CH, 700:700 + CW] = _front(2)
    # a 500 x 700 px outline on a page scanned at 600 DPI is 0.83 x 1.17 in: not a real card
    assert crop_card_checked(canvas, dpi=600)[1].startswith("rejected")
    assert crop_card_checked(canvas, dpi=200)[1].startswith("detected outline")   # 2.5 x 3.5 in at 200 DPI
