"""Grading reservations (milestone 9 fix): stored apart from review decisions, removed only by an
explicit confirmed release, kept through review-later, decision changes, reprocessing, edits,
restarts and database upgrades, migrated from the earlier set_aside decision, audited, and
enforced on every approval and publishing path."""

import json
import sqlite3

import pytest

from app.models.card import CardStatus
from app.services.database import DatabaseService
from app.services.publish_guard import listing_problems, publish_problems
from tests.test_publish_safety import FakeEbay, env  # noqa: F401  (fixture)

RES = "reserved for grading"


def _reserved(db, cid):
    return db.get_reservation(cid) is not None


def _blocked(db, cid):
    return any(RES in p for p in listing_problems(db.get_card(cid)))


def _reserve(client, cid="s1-0000"):
    r = client.post(f"/api/cards/{cid}/grading/reserve", json={"note": "test"})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ the reported defect

def test_review_later_keeps_the_reservation(env):
    client, db, _ = env
    _reserve(client)
    r = client.post("/api/cards/s1-0000/grading/decision", json={"action": "review_later"})
    assert r.status_code == 200
    assert r.json()["reservation"] and r.json()["decision"]["action"] == "review_later"
    assert _reserved(db, "s1-0000") and _blocked(db, "s1-0000")


def test_clearing_the_decision_keeps_the_reservation(env):
    client, db, _ = env
    _reserve(client)
    client.post("/api/cards/s1-0000/grading/decision", json={"action": "review_later"})
    client.post("/api/cards/s1-0000/grading/decision", json={"action": None})
    assert _reserved(db, "s1-0000") and _blocked(db, "s1-0000")


def test_legacy_set_aside_action_reserves(env):
    client, db, _ = env
    assert client.post("/api/cards/s1-0000/grading/decision", json={"action": "set_aside"}).status_code == 200
    assert _reserved(db, "s1-0000")
    assert "grading_decision" not in (db.get_card("s1-0000").details or {})


# ------------------------------------------------------------------ sell raw needs confirmation

@pytest.mark.parametrize("body", [{"action": "sell_raw"},
                                  {"action": "sell_raw", "confirm": True},
                                  {"action": "sell_raw", "release_reservation": True}])
def test_sell_raw_on_a_reserved_card_is_refused_without_release_and_confirm(env, body):
    client, db, _ = env
    _reserve(client)
    r = client.post("/api/cards/s1-0000/grading/decision", json=body)
    assert r.status_code == 409 and RES in r.json()["detail"]
    assert _reserved(db, "s1-0000")
    assert "grading_decision" not in (db.get_card("s1-0000").details or {})


def test_sell_raw_with_release_and_confirm_releases_and_records(env):
    client, db, _ = env
    _reserve(client)
    r = client.post("/api/cards/s1-0000/grading/decision",
                    json={"action": "sell_raw", "release_reservation": True, "confirm": True, "note": "owner"})
    assert r.status_code == 200 and r.json()["reservation"] is None and r.json()["decision"]["action"] == "sell_raw"
    assert not _reserved(db, "s1-0000") and not _blocked(db, "s1-0000")
    assert [e["event"] for e in db.grading_events("s1-0000")] == ["reserved", "released_for_sell_raw", "decision:sell_raw"]


def test_sell_raw_on_an_unreserved_card_needs_no_confirmation(env):
    client, db, _ = env
    assert client.post("/api/cards/s1-0001/grading/decision", json={"action": "sell_raw"}).status_code == 200


def test_reserving_ends_a_sell_raw_decision(env):
    client, db, _ = env
    client.post("/api/cards/s1-0001/grading/decision", json={"action": "sell_raw"})
    _reserve(client, "s1-0001")
    assert "grading_decision" not in (db.get_card("s1-0001").details or {})


# ------------------------------------------------------------------ release

def test_release_needs_confirm_and_is_the_only_way_out(env):
    client, db, _ = env
    _reserve(client)
    assert client.post("/api/cards/s1-0000/grading/release", json={}).status_code == 400
    assert client.post("/api/cards/s1-0000/grading/release", json={"confirm": False}).status_code == 400
    assert _reserved(db, "s1-0000")
    r = client.post("/api/cards/s1-0000/grading/release", json={"confirm": True, "note": "graded elsewhere"})
    assert r.status_code == 200 and r.json()["reservation"] is None
    assert client.post("/api/cards/s1-0000/grading/release", json={"confirm": True}).status_code == 409


def test_bogus_actions_and_unknown_cards(env):
    client, _, _ = env
    assert client.post("/api/cards/s1-0000/grading/decision", json={"action": "release"}).status_code == 400
    assert client.post("/api/cards/nope/grading/reserve", json={}).status_code == 404
    assert client.post("/api/cards/nope/grading/release", json={"confirm": True}).status_code == 404


def test_reserving_a_published_card_is_refused(env):
    client, db, _ = env
    c = db.get_card("s1-0002")
    c.ebay_status, c.ebay_listing_id = "published", "L-1"
    db.update_card(c)
    assert client.post("/api/cards/s1-0002/grading/reserve", json={}).status_code == 409
    assert not _reserved(db, "s1-0002")


def test_audit_history(env):
    client, db, _ = env
    _reserve(client)
    client.post("/api/cards/s1-0000/grading/reserve", json={})          # repeated: recorded, still one reservation
    client.post("/api/cards/s1-0000/grading/decision", json={"action": "review_later"})
    client.post("/api/cards/s1-0000/grading/release", json={"confirm": True, "note": "n"})
    h = client.get("/api/cards/s1-0000/grading/history").json()
    assert [e["event"] for e in h["events"]] == ["reserved", "reserve_repeated", "decision:review_later", "released"]
    assert all(e["at"] > 0 for e in h["events"]) and h["events"][-1]["note"] == "n" and h["reservation"] is None


# ------------------------------------------------------------------ approval and publishing paths

def test_reserved_card_refused_by_single_and_multi_approval(env):
    client, db, _ = env
    _reserve(client)
    r = client.post("/api/sessions/s1/approve", json={"card_ids": ["s1-0000"]}).json()
    assert r["changed"] == [] and any(RES in p for p in r["refused"]["s1-0000"])
    r = client.post("/api/sessions/s1/approve", json={"card_ids": ["s1-0000", "s1-0001"]}).json()
    assert r["changed"] == ["s1-0001"] and "s1-0000" in r["refused"]
    assert not db.get_card("s1-0000").approved


def test_reserved_card_refused_by_bulk_draft_approval(env):
    client, db, _ = env
    for cid in ("s1-0000", "s1-0001"):
        c = db.get_card(cid)
        c.details = {**(c.details or {}), "listing_draft": {"ready": True}}
        db.update_card(c)
    _reserve(client)
    r = client.post("/api/drafts/approve", json={"card_ids": ["s1-0000", "s1-0001"], "confirm": True}).json()
    assert r["changed"] == ["s1-0001"] and any(RES in p for p in r["refused"]["s1-0000"])


def test_reserving_withdraws_an_existing_approval(env):
    client, db, _ = env
    assert client.post("/api/sessions/s1/approve", json={"card_ids": ["s1-0000"]}).json()["changed"] == ["s1-0000"]
    _reserve(client)
    assert not db.get_card("s1-0000").approved


def test_database_refuses_to_store_approval_for_a_reserved_card(env):
    """Covers every write path, including review undo restoring an older snapshot."""
    client, db, _ = env
    _reserve(client)
    c = db.get_card("s1-0000")
    c.approved = True
    db.update_card(c)
    assert not db.get_card("s1-0000").approved
    db.set_approved(["s1-0000", "s1-0001"], True)
    assert not db.get_card("s1-0000").approved and db.get_card("s1-0001").approved


def test_publishing_refuses_a_reserved_card_even_if_approved_behind_the_guard(env):
    client, db, fake = env
    _reserve(client)
    with sqlite3.connect(str(db.db_path)) as conn:     # simulate a stray approval written by raw SQL
        conn.execute("UPDATE cards SET approved = 1 WHERE id = 's1-0000'")
    assert db.get_card("s1-0000").approved
    assert any(RES in p for p in publish_problems(db.get_card("s1-0000")))
    r = client.post("/api/ebay/sessions/s1/publish/preview", json={"card_ids": ["s1-0000"]})
    assert any(RES in p for p in r.json()["cards"][0]["problems"])
    r = client.post("/api/ebay/sessions/s1/publish", json={"card_ids": ["s1-0000"], "environment": "sandbox", "confirm": True})
    assert r.status_code == 409 and RES in json.dumps(r.json())
    assert fake.count("publish") == 0 and fake.count("inventory") == 0


def test_listing_service_checks_reservations_immediately_before_ebay(env):
    import asyncio
    client, db, fake = env
    from app.routers import ebay as ebay_router
    service = ebay_router.get_ebay_service()
    _reserve(client)
    with sqlite3.connect(str(db.db_path)) as conn:
        conn.execute("UPDATE cards SET approved = 1 WHERE id = 's1-0000'")
    res = asyncio.run(service.publish_session_to_ebay("s1", ["s1-0000"]))
    assert fake.count("publish") == 0 and fake.count("inventory") == 0
    assert any(RES in e["error"] for e in res.errors)


def test_guard_fails_closed_when_the_reservation_cannot_be_read(env, monkeypatch):
    client, db, _ = env
    import app.services.database as dbmod

    class Broken:
        def get_reservation(self, cid):
            raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(dbmod, "_db_service", Broken())
    assert any(RES in p for p in listing_problems(db.get_card("s1-0001")))


# ------------------------------------------------------------------ persistence

def test_reservation_survives_card_rewrites_jobs_and_edits(env, tmp_path):
    client, db, _ = env
    stale = db.get_card("s1-0000")                    # read before the reservation
    _reserve(client)
    stale.details = {}                                # a job writing a stale, rebuilt card
    stale.status = CardStatus.MATCHED
    db.update_card(stale)
    assert _reserved(db, "s1-0000")
    from app.services.jobs import JobQueue
    from app.services.processing import Processing
    p = Processing(db, JobQueue(tmp_path / "jobs.db"))
    p.price("s1-0000")                                # pricing rewrites the card row
    p.grading("s1-0000")
    assert _reserved(db, "s1-0000") and not db.get_card("s1-0000").approved
    r = client.patch("/api/sessions/s1/cards/s1-0000", json={"price_cents": 450, "condition": "NM"})
    assert r.status_code == 200, r.text              # a person's edit through the card edit route
    assert db.get_card("s1-0000").price_cents == 450
    assert _reserved(db, "s1-0000") and _blocked(db, "s1-0000")


def test_reservation_survives_reprocessing(env, tmp_path):
    client, db, _ = env
    from app.routers import operations as ops_router
    from app.services.jobs import JobQueue
    q = JobQueue(tmp_path / "jobs.db")
    ops_router.set_services(q, None)
    _reserve(client)
    r = client.post("/api/cards/reprocess", json={"card_ids": ["s1-0000"], "how": "full"})
    assert r.status_code == 200
    assert _reserved(db, "s1-0000")


def test_reservation_survives_restart(env):
    client, db, _ = env
    _reserve(client)
    again = DatabaseService(db.db_path)               # the application starting again on the same file
    assert again.get_reservation("s1-0000") is not None
    assert [e["event"] for e in again.grading_events("s1-0000")] == ["reserved"]


def test_migration_from_set_aside_decisions(env):
    """A database written by commit a2e0347 (reservation stored as a decision, card approved
    behind it): the next start moves it to the reservation table, withdraws the approval,
    removes the old key, backs the file up first, and does all of it only once."""
    client, db, _ = env
    with sqlite3.connect(str(db.db_path)) as conn:
        for cid, action in (("s1-0000", "set_aside"), ("s1-0001", "review_later")):
            d = json.loads(conn.execute("SELECT details FROM cards WHERE id = ?", (cid,)).fetchone()[0] or "{}")
            d["grading_decision"] = {"action": action, "note": "old", "at": 1798000000.0}
            conn.execute("UPDATE cards SET details = ?, approved = 1 WHERE id = ?", (json.dumps(d), cid))
    up = DatabaseService(db.db_path)
    r = up.get_reservation("s1-0000")
    assert r and r["reserved_at"] == 1798000000.0 and r["note"] == "old" and r["source"] == "migrated"
    c = up.get_card("s1-0000")
    assert not c.approved and "grading_decision" not in c.details
    assert [e["event"] for e in up.grading_events("s1-0000")] == ["migrated"]
    assert up.last_reservation_backup.exists()
    # other decisions are untouched
    assert up.get_reservation("s1-0001") is None
    assert up.get_card("s1-0001").details["grading_decision"]["action"] == "review_later"
    # idempotent
    again = DatabaseService(db.db_path)
    assert [e["event"] for e in again.grading_events("s1-0000")] == ["migrated"]


def test_candidates_show_reservation_and_filter(env):
    client, db, _ = env
    _reserve(client)
    client.post("/api/cards/s1-0000/grading/decision", json={"action": "review_later"})
    j = client.get("/api/grading/candidates").json()
    row = next(r for r in j["items"] if r["id"] == "s1-0000")
    assert row["reservation"] and row["decision"]["action"] == "review_later"
    assert j["decision_counts"]["set_aside"] == 1 and j["decision_counts"]["review_later"] == 1
    only = client.get("/api/grading/candidates", params={"decision": "set_aside"}).json()
    assert [r["id"] for r in only["items"]] == ["s1-0000"]
    none = client.get("/api/grading/candidates", params={"decision": "none"}).json()
    assert "s1-0000" not in [r["id"] for r in none["items"]]
