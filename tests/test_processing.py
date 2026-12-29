"""Background processing end to end: queue + ingest + identify + price + draft + backup (simulated)."""
import asyncio
import time
from pathlib import Path

import pytest

import app.services.database as dbmod
from app.models import CardStatus
from app.services.card_visual import BackLibrary
from app.services.catalog_index import Product
from app.services.database import DatabaseService
from app.services.identify_pipeline import IdResult
from app.services.jobs import JobQueue, Runner
from app.services.processing import Processing
from tests.fixtures import BatchWriter, sheet_pages


class FakePipeline:
    """Identifies card i as product 100+i; card 2 goes to review; delays vary so jobs finish out of order."""
    def __init__(self, fail_first=()):
        self.calls, self.fail_first = [], set(fail_first)

    def identify(self, path, key):
        self.calls.append(key)
        idx = int(key.rsplit("-", 1)[1])
        time.sleep(0.02 * ((7 - idx) % 4))
        if key in self.fail_first:
            self.fail_first.discard(key)
            raise RuntimeError("model hiccup")
        if idx == 2:
            return IdResult("review", evidence=["several catalog entries match equally"])
        p = Product(100 + idx, 3, "English", 1, "SV01: Scarlet & Violet Base Set", "SVI", f"Mon{idx}",
                    f"{idx:03d}/198", str(idx), "198", "Rare", "Pokemon", None,
                    {"Normal": {"market": 0.5 + idx * 3}})
        return IdResult("matched", product=p, printing="Normal", price_printing="Normal", confidence=0.95,
                        readers=["ocr"], evidence=["ocr: number matches"])


class FakeCatalog:
    def get(self, pid):
        return None
    def built_at(self):
        return "2026-12-28T00:00:00+00:00"


def batch(root, n=6, drop=(), bid="batch-20261228-100000"):
    bw = BatchWriter(root, bid, duplex=True)
    for i in range(n):
        f, b = sheet_pages(i)
        bw.add_page(f, driver_document=i + 1)
        if (i, "b") not in drop:
            bw.add_page(b, driver_document=i + 1)
    bw.finish()
    return bw.dir


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = DatabaseService(tmp_path / "scanner.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    q = JobQueue(db.db_path, base_backoff=0.0)
    return db, q, tmp_path


def run(q, proc, seconds=20, stop_after=None):
    async def main():
        r = Runner(q, proc.handlers(), {"identify": 3, "price": 2, "draft": 2, "ingest": 1, "backup": 1,
                                        "transfer": 1}, poll=0.01, after=proc.after_job)   # as wired in app.main
        r.start()
        if stop_after:
            await asyncio.sleep(stop_after)
        else:
            await r.drain(seconds)
        await r.stop()
    asyncio.run(main())


def test_ingest_to_draft_preserves_order_and_slots(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 6, drop={(3, "b")})          # card 4's back never delivered
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    q.enqueue("ingest", str(d))
    run(q, proc)
    s = db.get_session(d.name)
    cards = sorted(s.cards, key=lambda c: c.scan_seq)
    assert [c.scan_seq for c in cards] == list(range(6))
    assert [c.sku for c in cards] == [f"PKM-B001-R01-{i:04d}" for i in range(1, 7)]   # quarantined sheet keeps its slot
    assert cards[3].status == CardStatus.QUARANTINED and cards[3].sku == "PKM-B001-R01-0004"
    assert cards[2].status == CardStatus.REVIEW and cards[2].price_cents is None
    ok = [c for c in cards if c.status == CardStatus.MATCHED]
    assert len(ok) == 4 and len({c.inventory_uuid for c in cards}) == 6
    for c in ok:
        assert c.price_cents and c.details["pricing"]["source"] == "tcgcsv market"
        draft = c.details["listing_draft"]
        assert draft["sku"] == c.sku and not draft["ready"]          # condition not reviewed yet
        assert "condition not reviewed (no condition is assumed)" in draft["problems"]
        assert Path(c.details["derivatives"]["listing_front"]).exists()
        assert Path(c.details["derivatives"]["listing_back"]).exists()
    assert not db.get_session(d.name).cards[0].approved


def test_restart_mid_processing_recovers(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 8)
    pipe = FakePipeline()
    proc = Processing(db, q, pipe, FakeCatalog(), None, tmp, None, BackLibrary())
    q.enqueue("ingest", str(d))
    run(q, proc, stop_after=0.15)                              # "crash" part-way
    q2 = JobQueue(db.db_path, base_backoff=0.0)                # restart
    run(q2, Processing(db, q2, pipe, FakeCatalog(), None, tmp, None, BackLibrary()))
    cards = db.get_session(d.name).cards
    assert len(cards) == 8 and sum(c.status == CardStatus.MATCHED for c in cards) == 7
    assert len({c.sku for c in cards}) == 8                    # ingest not repeated, no duplicate slots
    assert q2.stats()["by_kind"]["ingest"] == {"done": 1}


def test_ingest_twice_is_noop(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 3)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    assert proc.ingest(str(d))["sheets"] == 3
    assert proc.ingest(str(d))["skipped"] == "already ingested"


def test_identify_error_retried(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 3)
    proc = Processing(db, q, FakePipeline(fail_first={f"{d.name}-0001"}), FakeCatalog(), None, tmp, None, BackLibrary())
    q.enqueue("ingest", str(d))
    run(q, proc)
    assert db.get_card(f"{d.name}-0001").status == CardStatus.MATCHED


def test_nas_offline_then_back(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 2)
    nas = tmp / "nas"
    q = JobQueue(db.db_path, base_backoff=0.02, max_backoff=0.05)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, nas, BackLibrary())
    q.enqueue("backup", str(d), max_attempts=10)

    async def main():
        r = Runner(q, {"backup": proc.backup}, {"backup": 1}, poll=0.01)
        r.start()
        await asyncio.sleep(0.2)                                # NAS missing: transient retries
        # still pending (queued between retries, or running a retry at this instant: sampling
        # "queued" alone was the second intermittent failure), never done or failed, and retried
        st = q.stats()["by_kind"]["backup"]
        assert st.get("queued", 0) + st.get("running", 0) == 1 and not st.get("done") and not st.get("failed")
        import sqlite3 as _sq
        with _sq.connect(db.db_path) as con:
            assert con.execute("SELECT attempts FROM jobs WHERE kind='backup'").fetchone()[0] >= 2
        nas.mkdir()                                             # NAS comes back
        await r.drain(10)
        await r.stop()
    asyncio.run(main())
    copied = sorted(p.name for p in (nas / d.name).iterdir())
    assert copied == sorted(p.name for p in d.iterdir())


def test_session_events_are_read_only(env, monkeypatch):
    db, q, tmp = env
    from fastapi.testclient import TestClient
    from app.main import app
    from app.routers import pipeline as pr
    d = batch(tmp / "scans", 4)
    Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary()).ingest(str(d))
    pr.set_services(q, tmp / "scans")
    client = TestClient(app)
    before = q.stats()["by_kind"]
    with client.stream("GET", f"/api/sessions/{d.name}/events") as r:
        next(r.iter_lines())
    assert q.stats()["by_kind"] == before and db.get_card(f"{d.name}-0000").status == CardStatus.PENDING
    r = client.post(f"/api/sessions/{d.name}/process")
    assert r.json()["queued"] == 0                              # already queued at ingest: no duplicates


def test_tiny_first_batch_without_library_is_quarantined_not_guessed(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 2)
    Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary()).ingest(str(d))
    assert {c.status for c in db.get_session(d.name).cards} == {CardStatus.QUARANTINED}


def test_concurrent_detail_writes_are_not_lost(env):
    """Regression for the intermittent test_ingest_to_draft_preserves_order_and_slots failure:
    the condition job saved a stale copy of the card and erased the draft written meanwhile.
    Background jobs now change only their own keys, atomically."""
    import threading
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    proc.ingest(str(d))
    cid = sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)[0].id

    def writer(k):
        for i in range(40):
            db.merge_details(cid, {f"k{k}": i})
    ts = [threading.Thread(target=writer, args=(k,)) for k in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    det = db.get_card(cid).details
    assert all(det.get(f"k{k}") == 39 for k in range(6))
    # guard: a condition set by a person meanwhile is not overwritten by a suggestion
    db.merge_details(cid, {"condition_reviewed": True})
    assert db.merge_details(cid, {"condition_assessment": {}}, guard=lambda cur: not cur.get("condition_reviewed")) is None
    assert "condition_assessment" not in db.get_card(cid).details
