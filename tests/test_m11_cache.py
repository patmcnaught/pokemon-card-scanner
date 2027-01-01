"""Milestone 11 caches: a result is reused until the inventory changes (triggers raise a counter
even within one second); overview pages refresh in the background after a change."""
import time

from app.services import doc_cache
from app.services.database import DatabaseService
from app.models import Card, CardStatus, Session


def _db(tmp_path):
    db = DatabaseService(tmp_path / "s.db")
    db.create_session(Session(id="b1", folder=str(tmp_path), cards=[
        Card(id="b1-0000", filename="f", path="", status=CardStatus.REVIEW, batch_id="b1", scan_seq=0, sku="S1",
             box=1, row=1, position=1, divider=1, details={})]))
    return db


def test_change_counter_moves_on_every_update_within_one_second(tmp_path):
    db = _db(tmp_path)
    v0 = db.cards_version()
    revs0 = dict(db.card_revisions())
    for i in range(3):
        db.merge_details("b1-0000", {"k": i})
    assert db.cards_version() == v0 + 3 and dict(db.card_revisions())["b1-0000"] == revs0["b1-0000"] + 3


def test_strict_cache_recomputes_after_a_change(tmp_path):
    db = _db(tmp_path)
    doc_cache.clear()
    calls = []
    f = lambda: calls.append(1) or len(calls)  # noqa: E731
    assert doc_cache.get("t", db, f) == 1 and doc_cache.get("t", db, f) == 1
    db.merge_details("b1-0000", {"x": 1})
    assert doc_cache.get("t", db, f) == 2


def test_overview_cache_serves_the_last_result_and_refreshes_in_the_background(tmp_path):
    db = _db(tmp_path)
    doc_cache.clear()
    calls = []

    def slow():
        calls.append(1)
        time.sleep(0.2)
        return len(calls)
    assert doc_cache.get("o", db, slow, background=True) == 1          # first computation: synchronous
    db.merge_details("b1-0000", {"x": 2})
    t0 = time.time()
    assert doc_cache.get("o", db, slow, background=True) == 1          # stale result at once
    assert time.time() - t0 < 0.1
    time.sleep(0.4)
    assert doc_cache.get("o", db, slow, background=True) == 2          # refreshed
