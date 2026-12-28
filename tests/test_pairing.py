import json
import random

import pytest

from app.services.card_visual import BackLibrary, classify_pages, features
from app.services.pairing import pair_folder, MANIFEST_NAME
from tests.fixtures import (
    BatchWriter, back_bytes, blank_bytes, front_bytes, sheet_pages,
    write_legacy_all_front, write_named,
)

class Batch:
    """Feed physical cards through a simulated scanner into a BatchWriter.

    Each physical card i has front and back pages. `drop` removes pages BEFORE
    they reach the writer (the driver never delivered them), so the manifest
    does not know they existed. `truth` maps file name -> physical card index.
    """

    def __init__(self, root, n, drop=(), driver=False, expected=None, designs=None, kinds=None,
                 reversed_cards=(), extra=None, bid="batch-20261228-000000"):
        self.bw = BatchWriter(root, bid, duplex=True, expected_sheets=expected)
        self.truth = {}
        seq = 0
        for i in range(n):
            design = (designs or {}).get(i, "en")
            kind = (kinds or {}).get(i, "normal")
            f, b = sheet_pages(i, design, kind)
            sides = [("f", f), ("b", b)] if i not in reversed_cards else [("b", b), ("f", f)]
            for j, (face, data) in enumerate(sides):
                seq += 1
                if (i, face) in drop:
                    continue
                page = self.bw.add_page(data, driver_document=(i + 1) if driver else None,
                                        sheet_side=("top" if j == 0 else "bottom") if driver else None)
                self.truth[page["file"]] = (i, face)
                if extra and (i, face) in extra:
                    page = self.bw.add_page(extra[(i, face)], driver_document=(i + 1) if driver else None)
                    self.truth[page["file"]] = (i, "extra")
        self.bw.finish("complete")
        self.dir = self.bw.dir

    def pair(self, library=None, **kw):
        kw.setdefault("first_side", "front")  # loading orientation known (set at the physical test)
        return pair_folder(self.dir, library=library if library is not None else BackLibrary(), **kw)

    def card(self, path):
        return self.truth[path.name][0]


def _no_mispair(batch, res, statuses=("paired",)):
    for p in res.pairs:
        if p.status in statuses:
            assert batch.card(p.front) == batch.card(p.back), f"{p.key} mixes two physical cards"
            assert batch.truth[p.front.name][1] == "f" and batch.truth[p.back.name][1] == "b"


def _accounted(folder, res):
    files = sorted(p for p in folder.iterdir() if p.suffix == ".jpg")
    seen = sorted([f for p in res.pairs for f in (p.front, p.back)] + [f for q in res.quarantined for f in q.files])
    assert seen == files, "every image must be paired or quarantined exactly once"


def _keys(res, status=None):
    return [p.key for p in res.pairs if status is None or p.status == status]


# ---------------------------------------------------------------- visual classifier

def test_classifier_front_back_and_designs(tmp_path):
    pages = []
    for i in range(8):
        f, b = sheet_pages(i, "en")
        pages += [("front", f), ("back", b)]
    for i in range(3):
        pages.append(("front", sheet_pages(50 + i, "en", "bluish")[0]))
    feats = []
    for k, (_, data) in enumerate(pages):
        path = tmp_path / f"{k}.jpg"; path.write_bytes(data); feats.append(features(path))
    vis = classify_pages(feats, BackLibrary())
    assert [v.cls for v in vis] == [want for want, _ in pages]


def test_classifier_identical_fronts_without_library_is_uncertain(tmp_path):
    feats = []
    for i in range(8):
        f, b = sheet_pages(i, "en", "energy")
        for k, d in enumerate((f, b)):
            path = tmp_path / f"{i}-{k}.jpg"; path.write_bytes(d); feats.append(features(path))
    vis = classify_pages(feats, BackLibrary())
    assert {v.cls for v in vis} == {"uncertain"}  # cannot tell backs from repeated fronts


def test_learned_library_resolves_identical_fronts_and_japanese(tmp_path):
    lib = BackLibrary(tmp_path / "lib.npz")
    en = Batch(tmp_path / "a", 12, bid="batch-20261228-000001")
    assert en.pair(lib, learn=True).pairs
    jp = Batch(tmp_path / "b", 12, designs={i: "jp" for i in range(12)}, bid="batch-20261228-000002")
    assert len(jp.pair(lib, learn=True).pairs) == 12
    lib2 = BackLibrary(tmp_path / "lib.npz")  # persisted
    assert len(lib2.signatures) == 2
    energy = Batch(tmp_path / "c", 10, kinds={i: "energy" for i in range(10)}, bid="batch-20261228-000003")
    res = energy.pair(lib2)
    assert len(res.pairs) == 10 and not res.quarantined
    mixed = Batch(tmp_path / "d", 10, designs={3: "jp", 7: "jp"}, bid="batch-20261228-000004")
    assert len(mixed.pair(lib2).pairs) == 10


def test_mixed_back_design_without_library_is_quarantined_not_guessed(tmp_path):
    b = Batch(tmp_path, 10, designs={4: "jp"})
    res = b.pair()
    _no_mispair(b, res)
    assert "sheet-0005" not in _keys(res)


# ---------------------------------------------------------------- clean batches

def test_clean_batch_25_cards(tmp_path):
    b = Batch(tmp_path, 25)
    res = b.pair()
    assert len(res.pairs) == 25 and not res.quarantined
    assert [p.order for p in res.pairs] == list(range(25))
    assert all(p.status == "paired" and not p.provisional_location for p in res.pairs)
    assert [s.status for s in res.sheets] == ["paired"] * 25
    _no_mispair(b, res); _accounted(b.dir, res)


def test_upside_down_back_is_still_a_back(tmp_path):
    import cv2, numpy as np
    b = Batch(tmp_path, 6)
    victim = b.bw.pages[5]["file"]  # back of card 2
    img = cv2.imread(str(b.dir / victim)); cv2.imwrite(str(b.dir / victim), cv2.rotate(img, cv2.ROTATE_180))
    m = json.loads((b.dir / MANIFEST_NAME).read_text())
    import hashlib
    m["pages"][5]["sha256"] = hashlib.sha256((b.dir / victim).read_bytes()).hexdigest()
    (b.dir / MANIFEST_NAME).write_text(json.dumps(m))
    assert len(b.pair().pairs) == 6


# ---------------------------------------------------------------- dropped BEFORE the manifest (duplex order)

@pytest.mark.parametrize("drop", [{(2, "b")}, {(2, "f")}, {(0, "f")}, {(0, "b")}, {(7, "b")}, {(7, "f")}])
def test_single_dropped_page_never_mispairs(tmp_path, drop):
    b = Batch(tmp_path, 8, drop=drop)
    res = b.pair()
    _no_mispair(b, res, statuses=("paired", "uncertain"))
    _accounted(b.dir, res)


def test_last_back_dropped_keeps_earlier_cards(tmp_path):
    b = Batch(tmp_path, 8, drop={(7, "b")})
    res = b.pair()
    assert len(_keys(res, "paired")) == 7 and res.quarantined[0].key == "sheet-0008"


def test_auto_orientation_odd_count_downgrades_everything(tmp_path):
    b = Batch(tmp_path, 8, drop={(0, "f")})
    res = b.pair(first_side="auto")
    assert all(p.status == "uncertain" and p.provisional_location for p in res.pairs)
    _no_mispair(b, res)  # nothing mispaired is marked certain


def test_dropped_back_quarantines_rest_of_batch(tmp_path):
    b = Batch(tmp_path, 8, drop={(2, "b")})
    res = b.pair()
    assert _keys(res) == ["sheet-0001", "sheet-0002"]
    assert all("sequence anomaly" in q.reason or "expected one front" in q.reason for q in res.quarantined)


def test_dropped_front_is_caught_by_order_flip(tmp_path):
    b = Batch(tmp_path, 8, drop={(3, "f")})
    res = b.pair()
    assert _keys(res) == ["sheet-0001", "sheet-0002", "sheet-0003"]
    assert "order reversed" in res.quarantined[0].reason


def test_multiple_nonconsecutive_drops(tmp_path):
    b = Batch(tmp_path, 10, drop={(2, "b"), (6, "f"), (8, "b")})
    res = b.pair()
    _no_mispair(b, res, statuses=("paired", "uncertain"))
    assert _keys(res) == ["sheet-0001", "sheet-0002"]
    _accounted(b.dir, res)


def test_whole_sheet_dropped_caught_by_expected_count(tmp_path):
    b = Batch(tmp_path, 8, drop={(3, "f"), (3, "b")}, expected=8)
    res = b.pair()
    _no_mispair(b, res, statuses=("paired", "uncertain"))  # pairs are correct...
    assert all(p.status == "uncertain" and p.provisional_location for p in res.pairs)  # ...but positions shifted
    assert any("expected 8 sheets" in w for w in res.warnings)


def test_consecutive_back_then_front_drop_caught_by_expected_count(tmp_path):
    b = Batch(tmp_path, 8, drop={(2, "b"), (3, "f")}, expected=8)
    res = b.pair()
    assert all(p.status == "uncertain" for p in res.pairs)
    _no_mispair(b, res)  # nothing mispaired is marked certain


def test_consecutive_back_then_front_drop_caught_by_geometry(tmp_path):
    # Geometry is probabilistic: two neighbouring cards can happen to share skew and
    # position (cards 2 and 3 in these fixtures do). Cards 3 and 4 differ.
    b = Batch(tmp_path, 8, drop={(3, "b"), (4, "f")})
    res = b.pair(geometry_mode="mirror")
    _no_mispair(b, res, statuses=("paired", "uncertain"))
    assert _keys(res) == ["sheet-0001", "sheet-0002", "sheet-0003"]


def test_limitation_consecutive_drop_undetectable_without_count_driver_or_geometry(tmp_path):
    """Documented limitation (DECISIONS.md): back of card k and front of card k+1 both lost,
    no driver sheet numbers, no expected count, geometry check off. Every sheet still
    looks valid, so one card's front is paired with the next card's back."""
    b = Batch(tmp_path, 8, drop={(2, "b"), (3, "f")})
    res = b.pair()
    fronts_backs = [(b.card(p.front), b.card(p.back)) for p in res.pairs]
    assert (2, 3) in fronts_backs


def test_extra_duplicate_page_cascades(tmp_path):
    f, bk = sheet_pages(3, "en")
    b = Batch(tmp_path, 8, extra={(3, "f"): f})
    res = b.pair()
    _no_mispair(b, res, statuses=("paired", "uncertain"))
    assert _keys(res) == ["sheet-0001", "sheet-0002", "sheet-0003"]


def test_extra_blank_page_cascades(tmp_path):
    b = Batch(tmp_path, 8, extra={(4, "b"): blank_bytes()})
    res = b.pair()
    _no_mispair(b, res, statuses=("paired", "uncertain"))
    assert len(_keys(res)) == 5


def test_reversed_card_in_duplex_order_is_quarantined_with_rest(tmp_path):
    b = Batch(tmp_path, 8, reversed_cards={4})
    res = b.pair()
    _no_mispair(b, res)
    assert _keys(res) == ["sheet-0001", "sheet-0002", "sheet-0003", "sheet-0004"]


def test_resync_mode_marks_later_pairs_uncertain(tmp_path):
    b = Batch(tmp_path, 8, drop={(2, "b"), (2, "f")}, expected=8)
    res = b.pair(after_anomaly="resync")
    assert all(p.status == "uncertain" for p in res.pairs)


@pytest.mark.parametrize("seed", range(10))
def test_random_drops_duplex_order_never_certain_mispair(tmp_path, seed):
    rnd = random.Random(seed)
    n = 12
    drop = set(rnd.sample([(i, f) for i in range(n) for f in "fb"], rnd.randint(1, 4)))
    b = Batch(tmp_path, n, drop=drop, expected=n)
    res = b.pair()
    _no_mispair(b, res)
    _accounted(b.dir, res)


# ---------------------------------------------------------------- driver document numbers

def test_driver_numbers_isolate_each_drop(tmp_path):
    b = Batch(tmp_path, 10, drop={(2, "b"), (3, "f"), (6, "b")}, driver=True)
    res = b.pair()
    assert res.method == "manifest:driver_document"
    assert _keys(res, "paired") == [f"sheet-{n:04d}" for n in (1, 2, 5, 6, 8, 9, 10)]
    _no_mispair(b, res); _accounted(b.dir, res)


def test_driver_numbers_whole_sheet_missing_keeps_its_slot(tmp_path):
    b = Batch(tmp_path, 6, drop={(2, "f"), (2, "b")}, driver=True)
    res = b.pair()
    assert [s.status for s in res.sheets] == ["paired", "paired", "missing", "paired", "paired", "paired"]
    assert [s.order for s in res.sheets] == list(range(6))
    assert any("missing: [3]" in w for w in res.warnings)


def test_driver_numbers_reversed_card_is_fine(tmp_path):
    b = Batch(tmp_path, 6, reversed_cards={2, 4}, driver=True)
    res = b.pair()
    assert len(res.pairs) == 6
    _no_mispair(b, res)


@pytest.mark.parametrize("seed", range(10))
def test_random_drops_with_driver_numbers_never_mispair(tmp_path, seed):
    rnd = random.Random(seed)
    drop = set(rnd.sample([(i, f) for i in range(12) for f in "fb"], rnd.randint(1, 6)))
    b = Batch(tmp_path, 12, drop=drop, driver=True)
    res = b.pair()
    _no_mispair(b, res, statuses=("paired", "uncertain"))
    _accounted(b.dir, res)
    lost = {i for i, _ in drop}
    assert {int(p.key[-4:]) - 1 for p in res.pairs} == set(range(12)) - lost


# ---------------------------------------------------------------- lost AFTER the manifest (transfer)

def test_missing_file_after_transfer_does_not_cascade(tmp_path):
    b = Batch(tmp_path, 6)
    (b.dir / b.bw.pages[5]["file"]).unlink()   # back of card 2 lost on Sol
    res = b.pair()
    assert _keys(res) == ["sheet-0001", "sheet-0002", "sheet-0004", "sheet-0005", "sheet-0006"]
    assert "missing file" in res.quarantined[0].reason


def test_checksum_mismatch_does_not_cascade(tmp_path):
    b = Batch(tmp_path, 4)
    f = b.dir / b.bw.pages[2]["file"]
    f.write_bytes(f.read_bytes()[: len(f.read_bytes()) // 2])
    res = b.pair()
    assert _keys(res) == ["sheet-0001", "sheet-0003", "sheet-0004"]


def test_unlisted_file_quarantined(tmp_path):
    b = Batch(tmp_path, 3)
    (b.dir / "stray.jpg").write_bytes(front_bytes(99))
    res = b.pair()
    assert len(res.pairs) == 3 and res.quarantined[-1].reason == "image not listed in manifest"
    _accounted(b.dir, res)


def test_interrupted_scan_warning(tmp_path):
    bw = BatchWriter(tmp_path, "b", duplex=True)
    for i in range(3):
        f, bk = sheet_pages(i); bw.add_page(f); bw.add_page(bk)
    bw.add_page(sheet_pages(3)[0])
    bw.finish("stopped", "paper jam")
    res = pair_folder(bw.dir, library=BackLibrary())
    assert any("paper jam" in w for w in res.warnings)
    assert res.quarantined[0].key == "sheet-0004"


def test_unreadable_manifest(tmp_path):
    b = Batch(tmp_path, 2)
    (b.dir / MANIFEST_NAME).write_text("{broken")
    res = b.pair()
    assert not res.pairs and len(res.quarantined[0].files) == 4


def test_batch_writer_never_reuses_folder(tmp_path):
    BatchWriter(tmp_path, "b")
    with pytest.raises(FileExistsError):
        BatchWriter(tmp_path, "b")


def test_batch_writer_manifest_current_after_each_page(tmp_path):
    bw = BatchWriter(tmp_path, "b")
    bw.add_page(front_bytes(1), driver_document=1)
    m = json.loads((bw.dir / MANIFEST_NAME).read_text())
    assert m["version"] == 2 and m["status"] == "scanning" and len(m["pages"]) == 1
    assert m["driver_metadata"]["document_number"] is True
    assert not list(bw.dir.glob("*.part"))


_invariants = _accounted


# ---------------------------------------------------------------- filename mode

def test_filename_pairs_by_number_not_order(tmp_path):
    d = write_named(tmp_path / "f", 5)
    (d / "card-003-back.jpg").unlink()
    res = pair_folder(d)
    assert res.method == "filename"
    assert [p.key for p in res.pairs] == ["card-001", "card-002", "card-004", "card-005"]
    for p in res.pairs:
        assert p.front.name[:8] == p.back.name[:8]
    assert res.quarantined[0].key == "card-003"
    _invariants(d, res)


# ---------------------------------------------------------------- legacy / alternating

def test_legacy_all_front_quarantined_by_default(tmp_path):
    d = write_legacy_all_front(tmp_path / "l", 4)
    res = pair_folder(d)
    assert not res.pairs
    assert "side unknown" in res.quarantined[0].reason
    _invariants(d, res)


def test_legacy_alternating_validated(tmp_path):
    d = write_legacy_all_front(tmp_path / "l", 6)
    res = pair_folder(d, allow_alternating=True)
    assert len(res.pairs) == 6 and not res.quarantined
    assert all(p.method == "alternating_validated" and p.warnings for p in res.pairs)


def test_alternating_missing_image_stops_instead_of_shifting(tmp_path):
    d = write_legacy_all_front(tmp_path / "l", 6)
    files = sorted(d.glob("*.jpg"))
    files[5].unlink()  # back of card 3 lost: every later pair would shift
    res = pair_folder(d, allow_alternating=True)
    assert len(res.pairs) == 2
    assert len(res.quarantined) == 1 and "sequence shifted" in res.quarantined[0].reason
    assert len(res.quarantined[0].files) == 7
    _invariants(d, res)


def test_alternating_odd_count(tmp_path):
    d = write_legacy_all_front(tmp_path / "l", 3)
    (d / "scan-20260101-000000-999-front.jpg").write_bytes(front_bytes(42))
    res = pair_folder(d, allow_alternating=True)
    assert len(res.pairs) == 3
    assert "odd image count" in res.quarantined[0].reason
