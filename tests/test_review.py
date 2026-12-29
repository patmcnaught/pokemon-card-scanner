"""Rapid review service and API: questions, actions, undo, stale invalidation, bulk safeguards,
sessions, effort metrics, economic priority, inventory moves (simulated)."""
import pytest
from fastapi.testclient import TestClient

import app.services.database as dbmod
from app.models import Card, CardStatus, Session
from app.routers import pipeline as pr
from app.services import inventory
from app.services.database import DatabaseService
from app.services.review import Economics, ReviewService, item, priority, question, value_range
from tests.fixtures import front_bytes
from tests.test_pipeline_core import catalog  # noqa: F401


def mk(cid, status=CardStatus.REVIEW, seq=0, **details):
    return Card(id=cid, filename="f.jpg", path=details.pop("path", ""), status=status, batch_id="b1", scan_seq=seq,
                sku=f"PKM-B001-R01-{seq + 1:04d}", box=1, row=1, position=seq + 1, divider=1,
                back_path="/x/back.jpg", pair_status="paired", details=details)


@pytest.fixture
def env(tmp_path, monkeypatch, catalog):
    db = DatabaseService(tmp_path / "s.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    img = tmp_path / "f.jpg"; img.write_bytes(front_bytes(1))
    cards = [
        mk("b1-0000", seq=0, path=str(img), candidates=[{"product_id": 5, "name": "Indeedee", "set": "SV01", "number": "153/198"},
                                                       {"product_id": 6, "name": "Indeedee", "set": "Deck Exclusives", "number": "153/198"}],
           needs=["product"], id_evidence=["candidates not separated"], base_identity={"name": "Indeedee", "number": "153/198"}),
        mk("b1-0001", CardStatus.MATCHED, 1, needs=["finish"], base_identity={"name": "Raichu", "number": "014/102"}),
        mk("b1-0002", CardStatus.MATCHED, 2, needs=["printing"], signals={"printing_options": [
            {"product_id": 2, "set": "Base Set"}, {"product_id": 3, "set": "Base Set (Shadowless)"}]}),
        mk("b1-0003", seq=3, needs=["product"], base_identity={"name": None, "number": None}),
        mk("b1-0004", CardStatus.MATCHED, 4, needs=[], printing="Normal"),
    ]
    from app.routers.pipeline import _apply_identity
    for c, pid in ((cards[1], 4), (cards[2], 2), (cards[4], 8)):
        keep = dict(c.details)
        _apply_identity(c, catalog.get(pid), keep.get("printing"))
        c.details = {**c.details, **keep}
    cards[4].price_cents, cards[4].approved = 99, True
    cards[4].details["listing_draft"] = {"ready": True}
    db.create_session(Session(id="b1", folder=str(tmp_path), cards=cards))
    pr.set_services(None, tmp_path, catalog, db=db)
    from app.main import app
    return TestClient(app), db, catalog


def test_questions_ask_only_what_is_unresolved(env):
    _, db, cat = env
    q = lambda cid: question(db.get_card(cid), cat)
    assert q("b1-0000")["kind"] == "candidates" and [o["key"] for o in q("b1-0000")["options"]] == ["1", "2"]
    assert "stamped / promo variant" not in q("b1-0000")["options"][0]["differences"]
    fin = q("b1-0001")                                  # Raichu: Holofoil vs 1st Edition Holofoil
    assert fin["kind"] in ("finish", "edition") and {o["printing"] for o in fin["options"]} == {"Holofoil", "1st Edition Holofoil"}
    ed = q("b1-0002")
    assert ed["kind"] == "edition" and [o["product_id"] for o in ed["options"]] == [2, 3]
    assert {o["label"] for o in ed["options"]} == {"Base Set", "Shadowless"}
    assert q("b1-0003")["kind"] == "search"
    assert q("b1-0004")["kind"] == "condition"


def test_finish_keys_follow_shortcuts(catalog):
    c = mk("x", CardStatus.MATCHED, needs=["finish"])
    from app.routers.pipeline import _apply_identity
    _apply_identity(c, catalog.get(1), None)        # Mothim: Normal / Reverse Holofoil
    keys = {o["printing"]: o["key"] for o in question(c, catalog)["options"]}
    assert keys == {"Normal": "N", "Reverse Holofoil": "R"}


def test_select_candidate_records_prediction_and_reference_and_undo(env):
    client, db, _ = env
    r = client.post("/api/review/cards/b1-0000/action", json={"action": "select", "payload": {"product_id": 6},
                                                               "active_ms": 2100})
    assert r.status_code == 200, r.text
    card = db.get_card("b1-0000")
    assert card.status == CardStatus.MATCHED and card.catalog_entry.product_id == 6
    assert card.details["prediction_original"]["status"] == "review"
    assert card.details["review_selection"]["was_top_candidate"] is False
    from app.services.corrections import Corrections
    assert Corrections(db.db_path).references(6) == [card.path]
    u = client.post("/api/review/undo", json={})
    assert u.status_code == 200 and u.json()["action"] == "select"
    card = db.get_card("b1-0000")
    assert card.status == CardStatus.REVIEW and card.catalog_entry is None
    assert Corrections(db.db_path).references(6) == []
    assert client.post("/api/review/undo", json={"action_id": u.json()["undone"]}).status_code == 404


def test_identity_change_invalidates_price_draft_and_approval(env):
    client, db, _ = env
    assert db.get_card("b1-0004").approved
    client.post("/api/review/cards/b1-0004/action", json={"action": "select", "payload": {"product_id": 9}})
    c = db.get_card("b1-0004")
    assert not c.approved and "listing_draft" not in c.details
    assert "suggested price" in c.details["invalidations"][-1]["cleared"]
    assert c.details["pricing"]["market"] == 0.6              # fresh price from the NEW product, not the stale one


def test_condition_invalidates_draft_and_never_approves(env):
    client, db, _ = env
    client.post("/api/review/cards/b1-0004/action", json={"action": "condition", "payload": {"condition": "LP"}})
    c = db.get_card("b1-0004")
    assert c.condition.value == "LP" and c.details["condition_reviewed"] and not c.approved
    assert "listing_draft" not in c.details                     # stale draft gone
    assert c.price_cents and c.details["pricing"]["market"] is not None   # re-priced (no worker running)
    u = client.post("/api/review/undo", json={})
    assert u.status_code == 200                                  # pricing after the action does not block undo
    assert db.get_card("b1-0004").details.get("condition_reviewed") is None


def test_finish_and_edition_actions(env):
    client, db, _ = env
    assert client.post("/api/review/cards/b1-0001/action",
                       json={"action": "printing", "payload": {"printing": "Reverse Holofoil"}}).status_code == 400
    client.post("/api/review/cards/b1-0001/action", json={"action": "printing", "payload": {"printing": "Holofoil"}})
    c = db.get_card("b1-0001")
    assert c.details["printing"] == "Holofoil" and "finish" not in c.details["needs"]
    assert client.post("/api/review/cards/b1-0002/action",
                       json={"action": "edition", "payload": {"product_id": 10}}).status_code == 400  # not an option
    client.post("/api/review/cards/b1-0002/action", json={"action": "edition", "payload": {"product_id": 3}})
    c = db.get_card("b1-0002")
    assert c.catalog_entry.product_id == 3 and "printing" not in c.details["needs"]


def test_bulk_requires_confirmation_and_records_each_card(env):
    client, db, _ = env
    body = {"card_ids": ["b1-0001", "b1-0004"], "action": "condition", "payload": {"condition": "NM"}}
    assert client.post("/api/review/bulk", json=body).status_code == 409
    r = client.post("/api/review/bulk", json={**body, "confirm": True}).json()
    assert sorted(r["applied"]) == ["b1-0001", "b1-0004"]
    assert db.get_card("b1-0003").details.get("condition_reviewed") is None   # not in the list: untouched
    assert client.post("/api/review/bulk", json={**body, "action": "select", "confirm": True}).status_code == 400


def test_skip_changes_nothing_and_shortcut_actions(env):
    client, db, _ = env
    before = db.get_card("b1-0003").model_dump()
    client.post("/api/review/cards/b1-0003/action", json={"action": "skip"})
    assert db.get_card("b1-0003").model_dump()["details"] == before["details"]
    client.post("/api/review/cards/b1-0003/action", json={"action": "verify", "payload": {"note": "photo"}})
    q = client.get("/api/review/queue?queue=verify").json()
    assert [i["id"] for i in q["items"]] == ["b1-0003"]


def test_queue_filters_and_sorts(env):
    client, _, _ = env
    q = client.get("/api/review/queue?queue=unresolved&sort=scan_order").json()
    assert [i["id"] for i in q["items"]] == ["b1-0000", "b1-0001", "b1-0002", "b1-0003"]
    assert q["counts"]["unidentified"] == 1 and q["counts"]["candidates"] == 1 and q["counts"]["condition"] == 1
    fast = [i["question"] for i in client.get("/api/review/queue?queue=unresolved&sort=fastest").json()["items"]]
    assert fast.index("search") == len(fast) - 1
    val = client.get("/api/review/queue?queue=unresolved&sort=value").json()["items"]
    assert val[0]["id"] == "b1-0001"                    # Raichu up to $120 first
    assert client.get("/api/review/queue?sort=nonsense").status_code == 400


def test_economic_priority_and_unknown_value_is_never_bulk(env):
    _, db, cat = env
    econ = Economics()
    lo = priority({"min": 0.10, "max": 0.15, "spread": 0.05, "known": True}, econ, [])[0]
    hi = priority({"min": 5.0, "max": 500.0, "spread": 495.0, "known": True}, econ, [])[0]
    assert hi > lo
    unknown = item(db.get_card("b1-0003"), cat, econ)
    assert unknown["value"]["known"] is False and "bulk" not in unknown["flags"]
    assert unknown["priority"] == econ.unknown_value_usd
    rai = value_range(db.get_card("b1-0001"), cat, econ)
    assert (rai["min"], rai["max"]) == (30.0, 120.0)
    assert item(db.get_card("b1-0001"), cat, econ)["expected_net"] < 30    # conservative: from the minimum


def test_session_pause_resume_and_metrics_exclude_unmeasured(env):
    client, db, _ = env
    s = client.post("/api/review/sessions", json={"queue": "unresolved", "sort": "scan_order"}).json()
    assert s["queue_size_at_start"] == 4 and s["status"] == "active"
    client.post("/api/review/cards/b1-0001/action", json={"action": "printing", "payload": {"printing": "Holofoil"},
                                                            "session_id": s["id"], "active_ms": 1500})
    client.post("/api/review/cards/b1-0002/action", json={"action": "edition", "payload": {"product_id": 2},
                                                            "session_id": s["id"], "active_ms": 2500})
    client.patch(f"/api/review/sessions/{s['id']}", json={"status": "paused"})
    cur = client.get("/api/review/sessions/current").json()
    assert cur["status"] == "paused" and cur["position_card_id"] == "b1-0002"
    summ = cur["summary"]
    assert summ["cards_reviewed"] == 2 and summ["median_seconds_per_card"] == 2.0 and summ["measured"]
    assert summ["completion_rate"] == 0.5
    m = client.get("/api/review/metrics").json()["overall"]
    assert m["effort_categories"]["one_confirmation"] == 2
    assert m["effort_categories"]["unresolved"] == 2 and m["human_minutes_per_1000_cards_identification"] > 0


def test_listed_card_identity_cannot_change_from_review(env):
    client, db, _ = env
    c = db.get_card("b1-0004")
    c.ebay_status = "listed"
    db.update_card(c)
    assert client.post("/api/review/cards/b1-0004/action",
                       json={"action": "select", "payload": {"product_id": 9}}).status_code == 409


def test_inventory_move_remove_and_forward_only_next_slot(env):
    client, db, _ = env
    assert client.post("/api/inventory/cards/b1-0000/move", json={"box": 1, "row": 1, "position": 2}).status_code == 400
    r = client.post("/api/inventory/cards/b1-0000/move", json={"box": 2, "row": 1, "position": 1}).json()
    c = db.get_card("b1-0000")
    assert (c.box, c.row, c.position) == (2, 1, 1) and c.sku == "PKM-B001-R01-0001"   # SKU is permanent
    assert c.details["location_history"][0]["from"] == [1, 1, 1]
    client.post("/api/inventory/cards/b1-0004/remove", json={"reason": "sold"})
    assert [x["id"] for x in client.get("/api/inventory/search?q=PKM-B001-R01-0005").json()] == []
    assert client.get("/api/inventory/search?q=PKM-B001-R01-0005&include_removed=true").json()[0]["removed"]["reason"] == "sold"
    assert client.post("/api/inventory/cards/b1-0004/remove", json={"reason": "vanished"}).status_code == 400
    slots = inventory.allocate(db.db_path, 3)
    assert client.put("/api/inventory/storage", json={"next_slot": {"box": 1, "row": 1, "position": 1}}).status_code == 400
    ok = client.put("/api/inventory/storage", json={"next_slot": {"box": 3, "row": 1, "position": 1}})
    assert ok.status_code == 200 and inventory.allocate(db.db_path, 1)[0].sku == "PKM-B003-R01-0001"
    assert slots[0].sku != slots[1].sku


def test_inventory_search_by_identity(env):
    client, _, _ = env
    assert [x["id"] for x in client.get("/api/inventory/search?q=raichu").json()] == ["b1-0001"]


def test_settings_endpoints(env):
    client, _, _ = env
    assert client.put("/api/settings/processing", json={"mode": "turbo"}).status_code == 400
    assert client.put("/api/settings/processing", json={"mode": "thorough"}).json()["mode"] == "thorough"
    assert client.put("/api/settings/collection-profile", json={"exclude_jumbo": True}).status_code == 400
    assert client.put("/api/settings/collection-profile",
                      json={"exclude_world_championship": False}).json()["exclude_world_championship"] is False
    assert client.put("/api/settings/economics", json={"high_value_usd": 25}).json()["high_value_usd"] == 25
    assert client.put("/api/settings/economics", json={"high_value_usd": -1}).status_code == 400
    d = client.get("/api/dashboard").json()
    assert d["counts"]["total"] == 5 and d["ai"]["cloud"]["spend_usd"] == 0.0
    assert d["connectivity"]["scanner"]["probed"] is False                 # never contacts the Windows PC by default


def test_access_guard_blocks_public_clients(monkeypatch):
    from app import main
    import ipaddress
    assert not any(ipaddress.ip_address("8.8.8.8") in n for n in main._ALLOWED)
    assert any(ipaddress.ip_address("192.168.1.50") in n for n in main._ALLOWED)
    assert any(ipaddress.ip_address("100.101.102.103") in n for n in main._ALLOWED)


def test_finish_deferred_only_when_no_printing_could_be_listed(env):
    _, db, cat = env
    from app.routers.pipeline import _apply_identity
    from app.services.review import finish_deferred, in_queue
    econ = Economics()
    low = mk("x1", CardStatus.MATCHED, needs=["finish"])
    _apply_identity(low, cat.get(1), None)              # Mothim: Normal $0.20 / Reverse $0.30
    low.details["needs"] = ["finish"]
    assert finish_deferred(low, cat.get(1), econ)
    it = item(low, cat, econ)
    assert "finish_deferred" in it["flags"] and in_queue(it, "finish_deferred")
    assert not in_queue(it, "finish") and not in_queue(it, "unresolved")
    assert low.details.get("printing") is None          # never assumed
    rai = db.get_card("b1-0001")                         # Raichu $30 / $120: a real decision
    assert not finish_deferred(rai, cat.get(4), econ) and in_queue(item(rai, cat, econ), "finish")
    from app.services.catalog_index import Product
    unpriced = Product(99, 3, "English", 1, "S", "", "X", "1/2", "1", "2", "C", "Pokemon", None,
                       {"Normal": {"market": 0.1}, "Holofoil": {"market": None}})
    assert not finish_deferred(low, unpriced, econ)      # an unpriced printing might be valuable
    from app.services.listing_draft import build_draft
    assert "finish/printing not confirmed" in build_draft(low, cat.get(1), "SKU")["problems"]


def test_supplemental_photo_attached_without_deciding_finish(env, tmp_path, monkeypatch):
    client, db, _ = env
    monkeypatch.setenv("SUPPLEMENTAL_DIR", str(tmp_path / "sup"))
    r = client.post("/api/cards/b1-0001/photos?kind=angled_light", files={"file": ("p.jpg", front_bytes(2), "image/jpeg")})
    assert r.status_code == 200, r.text
    c = db.get_card("b1-0001")
    assert c.details["supplemental_photos"][0]["kind"] == "angled_light"
    assert c.details["needs"] == ["finish"] and c.details.get("printing") is None     # still a human decision
    assert client.get("/api/cards/b1-0001/photos/0").status_code == 200
    assert client.post("/api/cards/b1-0001/photos", files={"file": ("x.jpg", b"not an image", "image/jpeg")}).status_code == 400
    assert client.post("/api/cards/b1-0001/photos?kind=selfie", files={"file": ("p.jpg", front_bytes(2), "image/jpeg")}).status_code == 400
