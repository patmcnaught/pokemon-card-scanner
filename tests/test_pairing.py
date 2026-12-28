import json
import random

import pytest

from app.services.pairing import pair_folder, MANIFEST_NAME
from tests.fixtures import (
    BatchWriter, back_bytes, blank_bytes, front_bytes,
    write_legacy_all_front, write_manifest_batch, write_named,
)


def _sheet_of(path):
    # batch-test-s0003-front-p00005.jpg -> 3
    return int(path.name.split("-s")[1][:4])


def _invariants(folder, res):
    files = [p for p in folder.iterdir() if p.suffix == ".jpg"]
    seen = [f for p in res.pairs for f in (p.front, p.back)] + [f for q in res.quarantined for f in q.files]
    assert sorted(seen) == sorted(files), "every image must be paired or quarantined exactly once"
    for p in res.pairs:
        assert p.front != p.back


# ---------------------------------------------------------------- manifest

def test_manifest_complete_batch(tmp_path):
    d = write_manifest_batch(tmp_path, 25)
    res = pair_folder(d)
    assert res.method == "manifest"
    assert len(res.pairs) == 25 and not res.quarantined
    assert [p.order for p in res.pairs] == list(range(25))
    for p in res.pairs:
        assert "-front-" in p.front.name and "-back-" in p.back.name
        assert _sheet_of(p.front) == _sheet_of(p.back)
    _invariants(d, res)


def test_manifest_missing_back_mid_batch_does_not_shift(tmp_path):
    d = write_manifest_batch(tmp_path, 6)
    victim = next(d.glob("*-s0003-back-*.jpg"))
    victim.unlink()
    res = pair_folder(d)
    assert [p.key for p in res.pairs] == ["sheet-0001", "sheet-0002", "sheet-0004", "sheet-0005", "sheet-0006"]
    for p in res.pairs:
        assert _sheet_of(p.front) == _sheet_of(p.back)
    assert len(res.quarantined) == 1 and "missing file" in res.quarantined[0].reason
    _invariants(d, res)


def test_manifest_missing_front(tmp_path):
    d = write_manifest_batch(tmp_path, 3)
    next(d.glob("*-s0001-front-*.jpg")).unlink()
    res = pair_folder(d)
    assert [p.key for p in res.pairs] == ["sheet-0002", "sheet-0003"]
    assert res.quarantined[0].key == "sheet-0001"


def test_manifest_checksum_mismatch_quarantines(tmp_path):
    d = write_manifest_batch(tmp_path, 3)
    f = next(d.glob("*-s0002-front-*.jpg"))
    f.write_bytes(f.read_bytes()[: len(f.read_bytes()) // 2])  # interrupted transfer
    res = pair_folder(d)
    assert [p.key for p in res.pairs] == ["sheet-0001", "sheet-0003"]
    assert "checksum" in res.quarantined[0].reason


def test_manifest_duplicate_page_quarantines_both(tmp_path):
    bw = BatchWriter(tmp_path, "b", duplex=True)
    bw.add_page(front_bytes(1)); bw.add_page(back_bytes(1))
    bw.add_page(front_bytes(1)); bw.add_page(back_bytes(2))  # same front delivered twice
    bw.finish()
    res = pair_folder(bw.dir)
    assert not res.pairs
    assert all("identical" in q.reason for q in res.quarantined)


def test_manifest_blank_back(tmp_path):
    bw = BatchWriter(tmp_path, "b", duplex=True)
    bw.add_page(front_bytes(1)); bw.add_page(blank_bytes())
    bw.add_page(front_bytes(2)); bw.add_page(back_bytes(2))
    bw.finish()
    res = pair_folder(bw.dir)
    assert [p.key for p in res.pairs] == ["sheet-0002"]
    assert "blank" in res.quarantined[0].reason


def test_manifest_corrupt_image(tmp_path):
    bw = BatchWriter(tmp_path, "b", duplex=True)
    bw.add_page(b"not a jpeg at all"); bw.add_page(back_bytes(1))
    bw.add_page(front_bytes(2)); bw.add_page(back_bytes(2))
    bw.finish()
    res = pair_folder(bw.dir)
    assert [p.key for p in res.pairs] == ["sheet-0002"]
    assert "corrupt" in res.quarantined[0].reason


def test_manifest_unlisted_file_quarantined(tmp_path):
    d = write_manifest_batch(tmp_path, 2)
    (d / "stray.jpg").write_bytes(front_bytes(99))
    res = pair_folder(d)
    assert len(res.pairs) == 2
    assert res.quarantined[-1].reason == "image not listed in manifest"
    _invariants(d, res)


def test_interrupted_scan_last_sheet_front_only(tmp_path):
    bw = BatchWriter(tmp_path, "b", duplex=True)
    for i in range(3):
        bw.add_page(front_bytes(i)); bw.add_page(back_bytes(i))
    bw.add_page(front_bytes(3))  # jam before the back
    bw.finish("stopped", "paper jam")
    res = pair_folder(bw.dir)
    assert len(res.pairs) == 3
    assert res.quarantined[0].key == "sheet-0004"
    assert any("paper jam" in w for w in res.warnings)


def test_unreadable_manifest(tmp_path):
    d = write_manifest_batch(tmp_path, 2)
    (d / MANIFEST_NAME).write_text("{broken")
    res = pair_folder(d)
    assert not res.pairs and len(res.quarantined[0].files) == 4


@pytest.mark.parametrize("seed", range(8))
def test_random_loss_never_mispairs(tmp_path, seed):
    d = write_manifest_batch(tmp_path, 12)
    rnd = random.Random(seed)
    for f in rnd.sample(sorted(d.glob("*.jpg")), 3):
        f.unlink()
    res = pair_folder(d)
    for p in res.pairs:
        assert _sheet_of(p.front) == _sheet_of(p.back)
    _invariants(d, res)


# ---------------------------------------------------------------- batch writer

def test_batch_writer_driver_side_back_without_front_gets_own_sheet(tmp_path):
    bw = BatchWriter(tmp_path, "b", duplex=True)
    bw.add_page(front_bytes(1), driver_side="front")
    bw.add_page(back_bytes(1), driver_side="back")
    bw.add_page(back_bytes(2), driver_side="back")   # front lost by driver
    bw.add_page(front_bytes(3), driver_side="front")
    bw.add_page(back_bytes(3), driver_side="back")
    bw.finish()
    sheets = [(p["sheet"], p["side"]) for p in bw.pages]
    assert sheets == [(1, "front"), (1, "back"), (2, "back"), (3, "front"), (3, "back")]
    res = pair_folder(bw.dir)
    assert [p.key for p in res.pairs] == ["sheet-0001", "sheet-0003"]


def test_batch_writer_never_reuses_folder(tmp_path):
    BatchWriter(tmp_path, "b")
    with pytest.raises(FileExistsError):
        BatchWriter(tmp_path, "b")


def test_batch_writer_manifest_current_after_each_page(tmp_path):
    bw = BatchWriter(tmp_path, "b")
    bw.add_page(front_bytes(1))
    m = json.loads((bw.dir / MANIFEST_NAME).read_text())
    assert m["status"] == "scanning" and len(m["pages"]) == 1
    assert not list(bw.dir.glob("*.part"))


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
