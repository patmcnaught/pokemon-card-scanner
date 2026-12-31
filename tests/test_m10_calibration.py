"""Milestone 10 calibration workspace: human-verified centering references stored apart from
the card, compared with the automatic measurement, re-run without writing cards, exported and
imported privately, and kept across rewrites, re-measurement and restarts."""

from __future__ import annotations

import json

from app.services import calibration as cal
from tests.test_m9_grading import _scan_card, _w
from tests.test_publish_safety import FakeEbay, env  # noqa: F401  (fixture)


def _measured(client, db, tmp_path, cid="s1-0003", w=None):
    _scan_card(tmp_path, db, cid, w or _w(2.0, 3.2, 2.6, 2.6))
    assert client.post(f"/api/cards/{cid}/centering/measure").status_code == 200
    return db.get_card(cid).details["centering"]["front"]


def test_verify_needs_a_measurement_and_a_known_reason(env, tmp_path):
    client, db, _ = env
    assert client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "automatic_correct"}).status_code == 409
    _measured(client, db, tmp_path)
    assert client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "nonsense"}).status_code == 400
    # a reason saying the automatic result was wrong needs the person's own guides
    assert client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "artwork_edge"}).status_code == 409
    assert client.put("/api/cards/s1-0003/centering/reference/side", json={"reason": "automatic_correct"}).status_code == 400


def test_confirming_the_automatic_guides_stores_a_reference_with_hash_geometry_and_split(env, tmp_path):
    client, db, _ = env
    auto = _measured(client, db, tmp_path)
    r = client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "automatic_correct", "note": "ok"})
    assert r.status_code == 200, r.text
    ref = r.json()["reference"]
    assert ref["source"] == "automatic_confirmed" and ref["image_sha256"] == cal.sha256_file(db.get_card("s1-0003").path)
    assert ref["split"] == cal.split_for(ref["image_sha256"]) and ref["geometry"]["crop"] == auto["crop"]
    assert ref["auto_at_verification"]["version"] == auto["version"]
    cmp = r.json()["compare"]["left_right"]
    assert cmp["error"] < 0.01 and cmp["within"] is True
    assert client.get("/api/cards/s1-0003/centering").json()["references"]["front"]["reason"] == "automatic_correct"


def test_manual_reference_records_why_the_automatic_result_was_wrong(env, tmp_path):
    client, db, _ = env
    auto = _measured(client, db, tmp_path)
    g = {"outer": auto["outer"], "inner": {**auto["inner"], "left": auto["inner"]["left"] + 0.01}}
    client.put("/api/cards/s1-0003/centering/manual/front", json=g)
    ref = client.put("/api/cards/s1-0003/centering/reference/front",
                     json={"reason": "artwork_edge", "split": "validation"}).json()["reference"]
    assert ref["source"] == "manual" and ref["reason"] == "artwork_edge" and ref["split"] == "validation"
    rows = client.get("/api/calibration/references").json()
    row = rows["rows"][0]
    assert row["compare"]["left_right"]["error"] > 0.5
    assert rows["summary"]["validation"]["reference_axes"] == 2 and rows["summary"]["development"]["reference_axes"] == 0
    # re-verifying keeps the split
    ref2 = client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "artwork_edge"}).json()["reference"]
    assert ref2["split"] == "validation"


def test_references_survive_rewrites_remeasurement_and_restart(env, tmp_path):
    client, db, _ = env
    _measured(client, db, tmp_path)
    client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "automatic_correct"})
    c = db.get_card("s1-0003")
    c.details = {k: v for k, v in c.details.items() if k not in ("centering", "centering_manual")}
    db.update_card(c)                                         # reprocessing rewrites the card
    client.post("/api/cards/s1-0003/centering/measure")       # and it is measured again
    from app.services.database import DatabaseService
    again = DatabaseService(db.db_path)                        # restart (schema init runs again)
    assert again.get_reference("s1-0003", "front")["reason"] == "automatic_correct"
    assert client.delete("/api/cards/s1-0003/centering/reference/front").json()["deleted"]
    assert again.get_reference("s1-0003", "front") is None
    assert client.delete("/api/cards/s1-0003/centering/reference/front").status_code == 404


def test_rerun_compares_fresh_detection_and_writes_nothing_to_cards(env, tmp_path):
    client, db, _ = env
    _measured(client, db, tmp_path)
    client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "automatic_correct"})
    before = json.dumps(db.get_card("s1-0003").details, sort_keys=True, default=str)
    r = client.post("/api/calibration/rerun").json()
    assert r["rows"][0]["compare"]["left_right"]["within"] is True
    assert r["summary"]["all"]["measured"] == 2 and r["summary"]["all"]["outside_uncertainty"] == 0
    assert json.dumps(db.get_card("s1-0003").details, sort_keys=True, default=str) == before
    assert client.get("/api/calibration/references").json()["last_rerun"]["version"] == r["version"]
    assert client.post("/api/calibration/rerun", params={"split": "x"}).status_code == 400


def test_export_import_round_trip_matches_scans_by_hash(env, tmp_path):
    client, db, _ = env
    _measured(client, db, tmp_path)
    client.put("/api/cards/s1-0003/centering/reference/front", json={"reason": "automatic_correct"})
    r = client.get("/api/calibration/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    doc = r.json()
    assert doc["format"] == cal.FORMAT and len(doc["references"]) == 1
    # into a database where the same scan belongs to another card id
    client.delete("/api/cards/s1-0003/centering/reference/front")
    src = db.get_card("s1-0003")
    other = db.get_card("s1-0002")
    other.path, other.back_path = src.path, src.back_path
    db.update_card(other)
    src.path = str(tmp_path / "missing.png")
    db.update_card(src)
    doc["references"].append({**doc["references"][0], "card_id": "nope", "image_sha256": "0" * 64})
    res = client.post("/api/calibration/import", json=doc).json()
    assert res["stored"] == 1 and len(res["unmatched"]) == 1
    assert db.get_reference("s1-0002", "front")["reason"] == "automatic_correct"
    assert client.post("/api/calibration/import", json={"format": "other"}).status_code == 400


def test_split_is_deterministic_and_about_thirty_percent():
    import hashlib
    shas = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(2000)]
    v = sum(cal.split_for(s) == "validation" for s in shas) / len(shas)
    assert 0.26 < v < 0.34 and cal.split_for(shas[0]) == cal.split_for(shas[0])
    assert cal.split_for(None) == "development"


def test_candidates_report_what_needs_a_person_and_filter_by_completeness(env, tmp_path):
    client, db, _ = env
    _measured(client, db, tmp_path)                     # s1-0003: front and back measured
    j = client.get("/api/grading/candidates").json()
    row = next(x for x in j["items"] if x["id"] == "s1-0003")
    assert row["axes_measured"] == 4 and row["axes_total"] == 4 and row["needs"] == []
    other = next(x for x in j["items"] if x["id"] != "s1-0003")
    assert other["axes_measured"] == 0 and len(other["needs"]) == 4 and other["needs"][0]["why"]
    assert j["completeness_counts"]["complete"] == 1
    ids = [x["id"] for x in client.get("/api/grading/candidates", params={"completeness": "complete"}).json()["items"]]
    assert ids == ["s1-0003"]
    needs = client.get("/api/grading/candidates", params={"completeness": "needs"}).json()["items"]
    assert "s1-0003" not in [x["id"] for x in needs] and len(needs) == j["total"] - 1
    conf = client.get("/api/grading/candidates", params={"confidence": "low"}).json()["items"]
    assert [x["id"] for x in conf] == ["s1-0003"]
