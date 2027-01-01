"""Milestone 11 reliability and recovery (isolated, simulated): duplicate batch delivery, corrupted
image files, missing identification pipeline or catalog, database contention, duplicate job
requests, and calibration batches failing closed even when the calibration folder is gone."""
import shutil
import threading

import pytest

from app.models import CardStatus
from app.services import calscan
from app.services.card_visual import BackLibrary
from app.services.jobs import JobQueue
from app.services.processing import Processing
from tests.test_processing import FakeCatalog, FakePipeline, batch, env, run  # noqa: F401


def _skus(db):
    return [c.sku for s in db.list_sessions(1000, 0) for c in db.get_session_cards(s.id)]


def test_duplicate_batch_delivery_to_another_folder_is_not_ingested_twice(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 3)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    assert proc.ingest(str(d))["sheets"] == 3
    again = tmp / "scans-redelivered" / d.name
    shutil.copytree(d, again)
    assert proc.ingest(str(again))["skipped"] == "already ingested"
    skus = _skus(db)
    assert len(skus) == 3 and len(set(skus)) == 3


def test_corrupted_image_does_not_stop_the_batch_or_duplicate_anything(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    victim = sorted(p for p in d.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff"))[2]
    victim.write_bytes(b"\x89PNG\r\n\x1a\n this is not an image")
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    q.enqueue("ingest", str(d))
    run(q, proc)
    cards = db.get_session(d.name).cards
    skus = [c.sku for c in cards]
    assert len(skus) == len(set(skus))                  # no duplicate slots
    assert all(c.status != CardStatus.MATCHED or c.path != str(victim) for c in cards)
    assert sum(c.status == CardStatus.MATCHED for c in cards) >= 2    # the rest of the batch went on
    st = q.stats()["by_kind"]["ingest"]
    assert st == {"done": 1}


def test_missing_pipeline_holds_cards_and_never_routes_them(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 2)
    q2 = JobQueue(db.db_path, base_backoff=0.01, max_backoff=0.02)
    proc = Processing(db, q2, None, FakeCatalog(), None, tmp, None, BackLibrary())
    q2.enqueue("ingest", str(d))
    run(q2, proc, stop_after=0.5)
    cards = db.get_session(d.name).cards
    assert cards and all(c.status != CardStatus.MATCHED for c in cards)
    assert all(((c.details or {}).get("route") or {}).get("route") not in ("bulk", "lot") for c in cards)
    st = q2.stats()["by_kind"].get("identify", {})
    assert not st.get("done")                           # retried later, never silently completed


def test_repeated_job_requests_never_create_duplicate_jobs(tmp_path):
    q = JobQueue(tmp_path / "jobs.db")
    assert q.enqueue("ebay_publish", "card-1") is True
    for _ in range(5):
        assert q.enqueue("ebay_publish", "card-1") is False
    assert q.stats()["by_kind"]["ebay_publish"] == {"queued": 1}


def test_concurrent_card_updates_are_not_lost_or_locked(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 6)
    Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary()).ingest(str(d))
    ids = [c.id for c in db.get_session(d.name).cards]
    errors = []

    def worker(k):
        try:
            for i in range(25):
                db.merge_details(ids[k % len(ids)], {f"t{k}": i})
        except Exception as e:      # pragma: no cover - the assertion reports it
            errors.append(repr(e))
    ts = [threading.Thread(target=worker, args=(k,)) for k in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    for k in range(12):
        assert (db.get_card(ids[k % len(ids)]).details or {}).get(f"t{k}") == 24


def test_calibration_batch_fails_closed_even_if_the_calibration_folder_is_gone(env, monkeypatch):
    db, q, tmp = env
    monkeypatch.setenv("CALIBRATION_DIR", str(tmp / "calibration"))
    calscan._store = None
    d = batch(tmp / "scans", 3, bid="batch-20261231-150000")
    calscan.get_store().register_batch(d.name, 1)
    assert db.is_calibration_batch(d.name)
    shutil.rmtree(tmp / "calibration")                  # the calibration folder disappears
    calscan._store = None
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    assert proc.ingest(str(d))["skipped"].startswith("calibration scan")
    from app.models import Session
    with pytest.raises(calscan.CalibrationIsolationError):
        db.create_session(Session(id=d.name, folder=str(d), cards=[]))
    assert db.get_session(d.name) is None and _skus(db) == []
