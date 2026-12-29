"""Physically verified regression fixtures: real fi-7160 scans with owner/Codex-confirmed
truth. The scans and truth live outside Git (PHYSICAL_FIXTURES_DIR, default
~/pcs-private/physical, see its README); these tests skip when the folder is absent.
Identities come from truth.json, never from this file or the application code."""

import hashlib
import json
import os
import shutil
from pathlib import Path

import cv2
import pytest

FIX = Path(os.getenv("PHYSICAL_FIXTURES_DIR", str(Path.home() / "pcs-private" / "physical")))
TEMPLATES = Path(os.getenv("PHYSICAL_BACK_TEMPLATES", str(FIX.parent / "back_templates")))
pytestmark = pytest.mark.skipif(not (FIX / "truth.json").exists(), reason="private physical fixtures not present")


def _truth():
    return json.loads((FIX / "truth.json").read_text())["batches"]


def _batches():
    return list(_truth()) if (FIX / "truth.json").exists() else []


@pytest.mark.parametrize("batch", _batches())
def test_checksums_match_the_scanner_manifest(batch):
    m = json.loads((FIX / batch / "manifest.json").read_text())
    for p in m["pages"]:
        assert hashlib.sha256((FIX / batch / p["file"]).read_bytes()).hexdigest() == p["sha256"]


def _library_without(tmp_path, exclude_files):
    """Back library from the confirmed back templates, leaving out the batch's own backs
    when they are the template source (each back must be recognised by a different scan)."""
    from app.services.card_visual import BackLibrary
    d = tmp_path / "tmpl"
    d.mkdir(parents=True)
    excl = {hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in exclude_files}
    for t in TEMPLATES.glob("*.jp*g"):
        if hashlib.sha256(t.read_bytes()).hexdigest() not in excl:
            shutil.copy(t, d / t.name)
    return BackLibrary(None, d), len(list(d.iterdir()))


@pytest.mark.parametrize("batch", _batches())
def test_front_back_pairing_matches_truth(batch, tmp_path):
    from app.services.pairing import pair_folder
    pages = _truth()[batch]["pages"]
    backs = [FIX / batch / f for f, t in pages.items() if t["role"] == "back"]
    tmpl = {hashlib.sha256(t.read_bytes()).hexdigest() for t in TEMPLATES.glob("*.jp*g")}
    # every back recognised from the other confirmed back(s) only; backs that are not
    # templates themselves need a single run with the full library
    runs = [[b] for b in backs if hashlib.sha256(b.read_bytes()).hexdigest() in tmpl] or [[]]
    for leave_out in runs:
        lib, n = _library_without(tmp_path / (leave_out[0].stem if leave_out else "all"), leave_out)
        if n == 0:
            pytest.skip("need a back template other than the batch's own back")
        res = pair_folder(FIX / batch, library=lib, learn=False)
        assert not res.quarantined, [q.reason for q in res.quarantined]
        got = {(p.front.name, p.back.name) for p in res.pairs}
        want = {}
        for f, t in pages.items():
            want.setdefault(t["sheet"], {})[t["role"]] = f
        assert got == {(v["front"], v["back"]) for v in want.values()}
        assert all(p.status == "paired" for p in res.pairs)


@pytest.mark.parametrize("batch", _batches())
def test_crops_keep_the_whole_card(batch):
    """With the manifest DPI: customer images (condition, listing) contain the whole card plus
    at least 3 mm of real background where the scan shows the edge (overscan), and are the
    untouched original where it does not (hardware crop); the recognition crop is never an
    inner region."""
    import numpy as np
    from app.services.card_visual import CARD_INCHES, crop_card_checked, customer_crop
    dpi = json.loads((FIX / batch / "manifest.json").read_text()).get("dpi")
    for f, t in _truth()[batch]["pages"].items():
        img = cv2.imread(str(FIX / batch / f))
        view, info = customer_crop(img, dpi)
        if t.get("full_edge"):
            assert info["cropped"], (f, info["how"])
            assert all(v >= 3.0 for v in info["margins_mm"].values()), (f, info)
            assert view.shape[0] <= img.shape[0] and view.shape[1] <= img.shape[1]
        else:
            assert not info["cropped"] and np.array_equal(view, img), (f, info["how"])
        rec, how = crop_card_checked(img, dpi)
        card_area = (CARD_INCHES[0] * dpi) * (CARD_INCHES[1] * dpi)
        assert rec.shape[0] > rec.shape[1] and rec.shape[0] * rec.shape[1] >= 0.8 * card_area, (f, how, rec.shape)


ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("batch", _batches())
def test_fronts_identified_as_the_confirmed_product(batch, tmp_path):
    """Real OCR (Apple Vision), real catalog and visual matching, no language model (fast
    path): every confirmed front must be matched to its confirmed product, never another."""
    from app.services import ocr
    if not (ROOT / "data" / "catalog.db").exists() or not ocr.available():
        pytest.skip("catalog index or OCR not available on this machine")
    from app.services.catalog_index import CatalogIndex
    from app.services.recognizer import Config, Recognizer
    from app.services.visual_match import VisualMatcher
    from app.services.stamps import StampDetector
    from app.services.energy_symbol import EnergySymbolClassifier
    stamps = StampDetector(ROOT / "data" / "stamp_templates")
    energy = EnergySymbolClassifier(ROOT / "data" / "energy_glyphs.npz")
    if not energy.available:
        pytest.skip("Basic Energy reference glyphs not built (scripts/build_energy_glyphs.py)")
    rec = Recognizer(CatalogIndex(ROOT / "data" / "catalog.db"), ocr=ocr.read_lines, visual=VisualMatcher(), stamps=stamps,
                     energy=energy, llm=None, derivatives_dir=tmp_path, config=Config())
    for f, t in _truth()[batch]["pages"].items():
        if t["role"] != "front" or not t.get("product_id"):
            continue
        dpi = json.loads((FIX / batch / "manifest.json").read_text()).get("dpi")
        r = rec.identify(FIX / batch / f, key=Path(f).stem, mode="fast", dpi=dpi)
        assert r.product is not None and r.product.product_id == t["product_id"], (f, r.status, r.evidence)
        assert r.status == "matched", (f, r.evidence)
