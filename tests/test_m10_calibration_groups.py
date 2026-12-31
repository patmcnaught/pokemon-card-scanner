"""Calibration integrity: references are split by physical card, never by scan. The front, the
back and every rescan of one card stay in the same development or validation group, including
after a person moves a split, regroups uncertain cards, imports an export, or after the startup
migration of references made before groups existed. No cross-group leakage."""

from __future__ import annotations

import json
import sqlite3

from app.services import calibration as cal
from tests.test_m9_grading import _scan_card, _w
from tests.test_publish_safety import FakeEbay, env  # noqa: F401  (fixture)


def _measure(client, db, tmp_path, cid, w=None, product=None):
    _scan_card(tmp_path, db, cid, w or _w(2.0, 3.2, 2.6, 2.6))
    if product is not None:
        c = db.get_card(cid)
        if product == "none":
            c.catalog_entry = None
        else:
            c.catalog_entry.product_id = product
        db.update_card(c)
    assert client.post(f"/api/cards/{cid}/centering/measure").status_code == 200


def _verify(client, cid, side, **kw):
    r = client.put(f"/api/cards/{cid}/centering/reference/{side}", json={"reason": "automatic_correct", **kw})
    assert r.status_code == 200, r.text
    return r.json()["reference"]


def _no_leak(db):
    assert db.reference_group_conflicts() == []
    by_group = {}
    for r in db.references():
        by_group.setdefault(r["group"], set()).add(r["split"])
    assert all(len(v) == 1 for v in by_group.values()), by_group


def test_front_and_back_of_a_card_share_one_split(env, tmp_path):
    client, db, _ = env
    for cid in ("s1-0000", "s1-0001", "s1-0002", "s1-0003"):
        _measure(client, db, tmp_path, cid)
        f, b = _verify(client, cid, "front"), _verify(client, cid, "back")
        assert f["group"] == b["group"] == f"product:{db.get_card(cid).catalog_entry.product_id}"
        assert f["split"] == b["split"] == cal.split_for_group(f["group"])
    _no_leak(db)


def test_a_rescan_of_the_same_card_joins_its_split(env, tmp_path):
    client, db, _ = env
    _measure(client, db, tmp_path, "s1-0000", product=777)
    _measure(client, db, tmp_path, "s1-0001", product=777)            # the same physical card scanned again
    first = _verify(client, "s1-0000", "front", split="validation")
    again = _verify(client, "s1-0001", "back")                          # no split asked: the group's split
    assert again["group"] == first["group"] and again["split"] == "validation"
    # a person moving one side moves the whole physical card, rescans included
    _verify(client, "s1-0001", "front", split="development")
    assert {r["split"] for r in db.references()} == {"development"}
    assert db.get_reference("s1-0000", "front")["split_changed"]["from"] == "validation"
    _no_leak(db)


def test_uncertain_identity_is_grouped_explicitly(env, tmp_path):
    client, db, _ = env
    _measure(client, db, tmp_path, "s1-0002", product="none")           # unidentified scan
    _measure(client, db, tmp_path, "s1-0003", product="none")           # unidentified rescan of it
    a = _verify(client, "s1-0002", "front", split="validation")
    b = _verify(client, "s1-0003", "front", split="development")
    assert a["group"] == "card:s1-0002" and b["group"] == "card:s1-0003"   # unknown identity: separate by default
    r = client.put("/api/calibration/group", json={"card_ids": ["s1-0002", "s1-0003"], "group": "binder 3 slot 7"}).json()
    assert r["groups"] == ["manual:binder 3 slot 7"] and r["moved"] >= 1
    refs = db.references()
    assert {x["group"] for x in refs} == {"manual:binder 3 slot 7"}
    assert {x["split"] for x in refs} == {"development"}                # they disagreed: the conservative split
    # the explicit group sticks when the card is verified again, and a new side joins it
    back = _verify(client, "s1-0003", "back")
    assert back["group"] == "manual:binder 3 slot 7" and back["split"] == "development"
    # naming the group while verifying joins it directly
    _measure(client, db, tmp_path, "s1-0001", product="none")
    joined = _verify(client, "s1-0001", "front", group="binder 3 slot 7")
    assert joined["split"] == "development"
    # back to default groups
    client.put("/api/calibration/group", json={"card_ids": ["s1-0001"], "group": None})
    assert db.get_reference("s1-0001", "front")["group"] == "card:s1-0001"
    assert client.put("/api/calibration/group", json={"card_ids": ["nope"]}).status_code == 404
    assert client.put("/api/calibration/group", json={"card_ids": ["s1-0001"], "split": "x"}).status_code == 400
    _no_leak(db)


def test_import_keeps_groups_whole(env, tmp_path):
    client, db, _ = env
    _measure(client, db, tmp_path, "s1-0000", product=555)
    _measure(client, db, tmp_path, "s1-0001", product=555)
    _verify(client, "s1-0000", "front")
    _verify(client, "s1-0001", "front")
    doc = client.get("/api/calibration/export").json()
    for ref in doc["references"]:
        client.delete(f"/api/cards/{ref['card_id']}/centering/reference/{ref['side']}")
    # an export (from an older version, say) that puts one card's scans in different splits
    doc["references"][0]["split"], doc["references"][1]["split"] = "validation", "development"
    res = client.post("/api/calibration/import", json=doc).json()
    assert res["stored"] == 2 and res["split_changed_to_match_group"] == 1
    assert len({r["split"] for r in db.references()}) == 1
    _no_leak(db)


def test_startup_migration_groups_old_references_and_resolves_mixed_splits(env, tmp_path):
    client, db, _ = env
    _measure(client, db, tmp_path, "s1-0003")
    _verify(client, "s1-0003", "front")
    _verify(client, "s1-0003", "back")
    g = {"outer": db.get_card("s1-0003").details["centering"]["front"]["outer"],
         "inner": db.get_card("s1-0003").details["centering"]["front"]["inner"]}
    client.put("/api/cards/s1-0003/centering/manual/front", json=g)
    manual_before = json.dumps(db.get_card("s1-0003").details["centering_manual"], sort_keys=True)
    # rewrite the table as milestone 10 (cf5b7e4) stored it: no group column, split per scan
    with sqlite3.connect(db.db_path) as conn:
        rows = conn.execute("SELECT card_id, side, image_sha256, split, verified_at, updated_at, data FROM centering_references").fetchall()
        conn.execute("DROP TABLE centering_references")
        conn.execute("CREATE TABLE centering_references (card_id TEXT NOT NULL, side TEXT NOT NULL, image_sha256 TEXT, "
                     "split TEXT NOT NULL, verified_at REAL NOT NULL, updated_at REAL NOT NULL, data TEXT NOT NULL, "
                     "PRIMARY KEY (card_id, side))")
        for i, (cid, side, sha, split, va, ua, data) in enumerate(rows):
            d = json.loads(data)
            d.pop("group", None)
            d.pop("group_source", None)
            d["split"] = "validation" if side == "front" else "development"
            conn.execute("INSERT INTO centering_references VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (cid, side, sha, d["split"], va, ua, json.dumps(d)))
    from app.services.database import DatabaseService
    again = DatabaseService(db.db_path)                      # restart runs the migration
    refs = again.references()
    assert len(refs) == 2 and {r["group"] for r in refs} == {"product:103"}
    assert {r["split"] for r in refs} == {"development"}
    assert again.get_reference("s1-0003", "front")["split_changed"] == {"from": "validation", "reason": "group was in both splits"}
    assert all(r["guides"] and r["axes"] and r["reason"] == "automatic_correct" for r in refs)   # references kept
    assert json.dumps(again.get_card("s1-0003").details["centering_manual"], sort_keys=True) == manual_before
    assert DatabaseService(db.db_path).reference_group_conflicts() == []                       # idempotent
    _no_leak(again)


def test_group_split_share_is_by_physical_card():
    keys = [f"product:{i}" for i in range(3000)]
    share = sum(cal.split_for_group(k) == "validation" for k in keys) / len(keys)
    assert 0.26 < share < 0.34
    assert cal.group_key("c1", 9) == ("product:9", "catalog product")
    assert cal.group_key("c1", None) == ("card:c1", "inventory record")
    assert cal.group_key("c1", 9, " shelf 2 ") == ("manual:shelf 2", "manual")
