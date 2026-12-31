"""Unattended operation (simulated): notifications, batch progress and completion, blocked
reasons, quarantine resolution, pairing correction, reprocessing, reverse holo routing,
unattended deep passes, disk space, scanner outages, watchdog and the operations API."""

import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.services.database as dbmod
from app.models import CardStatus
from app.services import operations as ops
from app.services.card_visual import BackLibrary
from app.services.catalog_index import Product
from app.services.identify_pipeline import IdResult
from app.services.jobs import JobQueue, TransientError
from app.services.notifications import Notifier, add_sink, _sinks
from app.services.processing import Processing
from tests.test_processing import FakeCatalog, FakePipeline, batch, env, run  # noqa: F401


def product(pid, printings=None):
    return Product(pid, 3, "English", 1, "SV01: Scarlet & Violet Base Set", "SVI", f"Mon{pid}", "001/198", "1", "198",
                   "Rare", "Pokemon", None, printings or {"Normal": {"market": 2.0}, "Reverse Holofoil": {"market": 3.0}})


# ---------------------------------------------------------------- notifications


def test_notifications_deduplicate_resolve_and_call_sinks(tmp_path):
    n = Notifier(tmp_path / "n.db")
    seen = []
    add_sink(seen.append)
    try:
        a = n.notify("scanner_unavailable", "Scanner PC not reachable", key="scanner")
        b = n.notify("scanner_unavailable", "Scanner PC not reachable", key="scanner")
        assert a == b and n.unread_count() == 1 and n.list()[0]["count"] == 2 and len(seen) == 1
        n.resolve("scanner")
        assert n.unread_count() == 0
        assert n.notify("scanner_unavailable", "again", key="scanner") != a      # a new outage, a new notice
        n.notify("batch_completed", "Batch x complete")
        assert n.mark_read() == 2 and n.unread_count() == 0
    finally:
        _sinks.remove(seen.append)


# ---------------------------------------------------------------- batch progress, blockers, completion


def test_batch_progress_blockers_and_single_completion_notice(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 5, drop={(1, "b")})           # sheet 2 quarantined, card 3 (idx 2) review
    notifier = Notifier(db.db_path)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary(), notifier=notifier)
    q.enqueue("ingest", str(d))
    run(q, proc)
    p = ops.batch_progress(db, d.name)[0]
    assert p["state"] == "needs attention"
    assert p["counts"]["quarantined"] == 1 and p["counts"]["review"] == 1 and p["counts"]["identified"] == 3
    notes = notifier.list()
    assert [x["kind"] for x in notes] == ["intervention_required"] and "1 quarantined" in notes[0]["body"]
    ops.check_completion(db, notifier, d.name)
    assert len(notifier.list()) == 1                                         # never twice for one batch
    cards = {c.scan_seq: c for c in db.get_session(d.name).cards}
    assert ops.card_blockers(cards[1])[0]["stage"] == "pairing"
    assert any("identification" in b["reason"] for b in ops.card_blockers(cards[2]))
    assert any("condition not reviewed" in b["reason"] for b in ops.card_blockers(cards[0]))


def test_failed_and_running_jobs_are_reasons(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    proc.ingest(str(d))
    c = sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)[0]
    jobs = [{"kind": "identify", "status": "failed", "last_error": "RuntimeError: model down", "updated_at": 0}]
    assert "identify failed: RuntimeError: model down" in ops.card_blockers(c, jobs)[0]["reason"]
    jobs = [{"kind": "identify", "status": "running", "last_error": None, "updated_at": 0}]
    assert ops.card_blockers(c, jobs) == [{"stage": "processing", "reason": "identify running"}]


# ---------------------------------------------------------------- quarantine and pairing


def test_resolve_quarantine_keeps_slot_and_uses_only_the_sheets_images(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 5, drop={(1, "b")})
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    proc.ingest(str(d))
    qc = next(c for c in db.get_session(d.name).cards if c.status == CardStatus.QUARANTINED)
    files = [Path(f).name for f in qc.details["quarantine_files"]]
    sku, uuid = qc.sku, qc.inventory_uuid
    with pytest.raises(ValueError):
        ops.resolve_quarantine(db, q, qc.id, "pair", files[0], "someone-else.jpg")
    res = ops.resolve_quarantine(db, q, qc.id, "front_only", files[0])
    c = db.get_card(qc.id)
    assert res["identify_queued"] and c.status == CardStatus.PENDING and c.pair_status == "missing_back"
    assert (c.sku, c.inventory_uuid) == (sku, uuid) and c.details["pairing_history"][-1]["action"] == "front_only"
    assert not [r for r in db.list_quarantine(d.name) if set(r["files"]) & set(qc.details["quarantine_files"])]
    assert len(db.get_session(d.name).cards) == 5                            # no record created


def test_not_a_card_marks_the_record_removed(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 5, drop={(1, "b")})
    Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary()).ingest(str(d))
    qc = next(c for c in db.get_session(d.name).cards if c.status == CardStatus.QUARANTINED)
    ops.resolve_quarantine(db, q, qc.id, "not_a_card")
    assert db.get_card(qc.id).details["removed"]["reason"] == "other"


def test_swap_front_and_back(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    q.enqueue("ingest", str(d))
    run(q, proc)
    c = sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)[0]
    front, back = c.path, c.back_path
    c.details = {**c.details, "identity_confirmed": True}
    db.update_card(c)
    ops.correct_pairing(db, q, c.id)
    c2 = db.get_card(c.id)
    assert (c2.path, c2.back_path) == (back, front) and "identity_confirmed" not in c2.details
    assert "listing_draft" not in c2.details and c2.status == CardStatus.PENDING
    c2.ebay_status = "active"
    db.update_card(c2)
    with pytest.raises(ValueError):
        ops.correct_pairing(db, q, c.id)


def test_reprocess_skips_confirmed_listed_and_quarantined(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 5, drop={(1, "b")})
    Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary()).ingest(str(d))
    cards = sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)
    cards[2].details = {**(cards[2].details or {}), "identity_confirmed": True}
    db.update_card(cards[2])
    res = ops.reprocess(db, q, [c.id for c in cards])
    assert res["queued"] == [cards[0].id, cards[3].id, cards[4].id]
    assert res["skipped"][cards[1].id] == "resolve the sheet first"
    assert res["skipped"][cards[2].id] == "identity confirmed by a person"


# ---------------------------------------------------------------- reverse holo routing


class OnePipeline:
    mode = "balanced"
    def __init__(self, printing):
        self.printing = printing
    def identify(self, path, key, mode=None):
        return IdResult("matched", product=product(500), printing=self.printing, price_printing=self.printing or "Normal",
                        confidence=0.95, needs=[] if self.printing else ["finish"], readers=["ocr"])


class OrdinaryCatalog(FakeCatalog):
    """The identified product is an ordinary card with no same-number variants."""
    def get(self, pid):
        return product(pid)
    def by_number(self, left, total=None, language=None):
        return []


def test_confirmed_reverse_holo_goes_to_bulk_and_uncertain_finish_is_not_assumed(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    for printing, routed in (("Reverse Holofoil", True), (None, False)):
        proc = Processing(db, q, OnePipeline(printing), OrdinaryCatalog(), None, tmp, None, BackLibrary())
        if not db.get_session(d.name):
            proc.ingest(str(d))
        cid = sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)[0].id
        proc.identify(cid)
        proc.price(cid)
        proc.draft(cid)
        c = db.get_card(cid)
        assert bool(c.details.get("bulk_route")) == routed
        if routed:
            assert c.details["pricing"]["recommendation"] == "bulk" and not c.details["listing_draft"]["ready"]
            from app.services.publish_guard import listing_problems
            assert any("routed to bulk" in p for p in listing_problems(c))
            assert c.catalog_entry and c.sku                         # the record and identity are kept


# ---------------------------------------------------------------- unattended mode


class Unresolved:
    mode = "unattended"
    def __init__(self):
        self.modes = []
    def identify(self, path, key, mode=None):
        self.modes.append(mode)
        return IdResult("review", evidence=["candidates not separated"])


def test_unattended_defers_a_deep_pass_after_first_passes(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    pipe = Unresolved()
    proc = Processing(db, q, pipe, FakeCatalog(), None, tmp, None, BackLibrary())
    proc.ingest(str(d))
    cid = sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)[0].id
    assert proc.identify(cid)["deep_pass_queued"]
    conn = sqlite3.connect(db.db_path)
    assert conn.execute("SELECT priority FROM jobs WHERE kind='reidentify' AND target=?", (cid,)).fetchone()[0] == -1
    with pytest.raises(TransientError):          # the other card's first pass is still queued
        proc.reidentify(cid)
    conn.execute("UPDATE jobs SET status='done' WHERE kind='identify'")
    conn.commit()
    proc.reidentify(cid)
    assert pipe.modes[-1] == "thorough"
    assert "deep_pass_queued" not in proc.identify(cid, mode="thorough", second_pass=True)


# ---------------------------------------------------------------- disk, scanner outage, watchdog


def test_low_disk_space_pauses_ingest_and_notifies(env, monkeypatch):
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    n = Notifier(db.db_path)
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary(), notifier=n)
    monkeypatch.setattr(ops, "disk_free_gb", lambda p: 0.5)
    with pytest.raises(TransientError):
        proc.ingest(str(d))
    assert db.get_session(d.name) is None and n.list()[0]["kind"] == "storage_critical"


class DownTransfer:
    dest_root = Path("/tmp")
    def __init__(self):
        self.up = False
    def pull_all(self, route=None):
        if not self.up:
            raise ConnectionError("no route")
        return []


def test_scanner_outage_is_one_notice_and_clears(env):
    db, q, tmp = env
    n = Notifier(db.db_path)
    t = DownTransfer()
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), t, tmp, None, BackLibrary(), notifier=n)
    for _ in range(3):
        with pytest.raises(TransientError):
            proc.transfer("scanner")
    assert n.unread_count() == 1 and n.list()[0]["count"] == 3
    t.up = True
    proc.transfer("scanner")
    assert n.unread_count() == 0


def test_watchdog_reports_stalled_jobs_and_clears(env):
    db, q, tmp = env
    n = Notifier(db.db_path)
    q.enqueue("identify", "x")
    conn = sqlite3.connect(db.db_path)
    conn.execute("UPDATE jobs SET status='running', updated_at=?", (time.time() - 3600,))
    conn.commit()
    r = ops.watchdog(db, n, [tmp], stall_minutes=30, min_free_gb=0)
    assert r["stalled"] and n.list()[0]["kind"] == "processing_stalled"
    conn.execute("UPDATE jobs SET status='done'")
    conn.commit()
    ops.watchdog(db, n, [tmp], stall_minutes=30, min_free_gb=0)
    assert n.unread_count() == 0


def test_model_failure_is_retried_and_counted_as_recovered(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 4)
    proc = Processing(db, q, FakePipeline(fail_first={f"{d.name}-0000"}), FakeCatalog(), None, tmp, None, BackLibrary())
    q.enqueue("ingest", str(d))
    run(q, proc)
    assert db.get_card(f"{d.name}-0000").status == CardStatus.MATCHED
    assert ops.operational_metrics(db)["cards_recovered_after_interruptions"] >= 1


# ---------------------------------------------------------------- API


def test_operations_api(env):
    db, q, tmp = env
    d = batch(tmp / "scans", 5, drop={(1, "b")})
    proc = Processing(db, q, FakePipeline(), FakeCatalog(), None, tmp, None, BackLibrary())
    q.enqueue("ingest", str(d))
    run(q, proc)
    from app.main import app
    from app.routers import operations as r
    r.set_services(q, Notifier(db.db_path), None)
    c = TestClient(app)
    prog = c.get("/api/batches/progress").json()
    assert prog[0]["session_id"] == d.name and prog[0]["counts"]["sheets"] == 5
    rows = c.get(f"/api/batches/{d.name}/cards").json()
    assert [x["scan_seq"] for x in rows] == [0, 1, 2, 3, 4] and all("blockers" in x for x in rows)
    qs = c.get("/api/quarantine").json()
    assert len(qs) == 1 and c.get(qs[0]["files"][0]["url"]).status_code == 200
    assert c.get(f"/api/quarantine/{qs[0]['card_id']}/files/99").status_code == 404
    ok = c.post(f"/api/quarantine/{qs[0]['card_id']}/resolve", json={"action": "front_only", "front": qs[0]["files"][0]["name"]})
    assert ok.status_code == 200
    drafts = c.get("/api/drafts").json()
    ids = [x["id"] for x in drafts if x["state"] == "blocked"]
    assert c.post("/api/drafts/approve", json={"card_ids": ids}).status_code == 400          # bulk needs confirm
    res = c.post("/api/drafts/approve", json={"card_ids": ids, "confirm": True}).json()
    assert not res["changed"] and all(res["refused"].values())                              # condition not reviewed
    m = c.get("/api/metrics/operations").json()
    assert m["cards"] == 5 and "measured" in m["human_minutes_per_100_cards"]
    assert c.get("/api/notifications").json()["unread"] >= 0
