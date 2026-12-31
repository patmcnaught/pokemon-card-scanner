"""Milestone 11 correction dataset: every identity, edition or printing correction keeps the
original prediction, candidates, confidence, evidence, algorithm version, scans and checksums;
verification before development; never validation; undo revokes; replay measures a recognizer
without changing anything."""
from types import SimpleNamespace

from app.services.learning import Learning
from tests.test_review import env  # noqa: F401
from tests.test_pipeline_core import catalog  # noqa: F401


def test_review_selection_records_a_correction_and_undo_revokes_it(env):
    client, db, _ = env
    db_card = db.get_card("b1-0000")
    db_card.details = {**db_card.details, "id_version": "recognizer-v1", "id_confidence": 0.41}
    db.update_card(db_card)
    r = client.post("/api/review/cards/b1-0000/action", json={"action": "select", "payload": {"product_id": 6}})
    assert r.status_code == 200, r.text
    rows = client.get("/api/learning/corrections").json()["corrections"]
    assert len(rows) == 1
    c = rows[0]
    assert c["kind"] == "identity" and c["source"] == "review" and c["corrected_product_id"] == 6
    assert c["original"]["status"] == "review" and c["original"]["product_id"] is None
    assert [x["product_id"] for x in c["candidates"]] == [5, 6]
    assert c["confidence"] == 0.41 and c["algorithm"] == "recognizer-v1" and c["evidence"]
    assert c["front_sha"] and len(c["front_sha"]) == 64 and c["status"] == "recorded"
    # development only after verification
    assert client.post(f"/api/learning/corrections/{c['id']}/status", json={"status": "development"}).status_code == 409
    assert client.post(f"/api/learning/corrections/{c['id']}/status", json={"status": "verified", "note": "checked"}).status_code == 200
    assert client.post(f"/api/learning/corrections/{c['id']}/status", json={"status": "development"}).status_code == 200
    dev = client.get("/api/learning/development-set").json()["examples"]
    assert len(dev) == 1 and dev[0]["split"] == "development" and dev[0]["group"] == "product:6"
    assert client.post(f"/api/learning/corrections/{c['id']}/status", json={"status": "validation"}).status_code == 400


def test_confirming_the_prediction_is_not_a_correction_and_printing_changes_are(env):
    client, db, _ = env
    # accepting the proposed identity is a confirmation, not a correction
    assert client.post("/api/review/cards/b1-0004/action", json={"action": "accept"}).status_code == 200
    assert client.get("/api/learning/corrections").json()["corrections"] == []
    # Raichu 014/102 predicted Holofoil, corrected to 1st Edition Holofoil
    c = db.get_card("b1-0001")
    c.details = {**c.details, "printing": "Holofoil"}
    db.update_card(c)
    r = client.post("/api/review/cards/b1-0001/action", json={"action": "printing", "payload": {"printing": "1st Edition Holofoil"}})
    assert r.status_code == 200, r.text
    rows = client.get("/api/learning/corrections").json()["corrections"]
    assert [x["kind"] for x in rows] == ["printing"] and rows[0]["original"]["printing"] == "Holofoil"
    assert rows[0]["corrected_printing"] == "1st Edition Holofoil"
    # undo takes the correction back
    assert client.post("/api/review/undo", json={}).status_code == 200
    assert client.get("/api/learning/corrections").json()["corrections"][0]["status"] == "revoked"


def test_replay_scores_a_recognizer_and_checks_the_scan(tmp_path):
    img = tmp_path / "f.png"
    img.write_bytes(b"scan-bytes")
    L = Learning(tmp_path / "s.db")
    card = SimpleNamespace(id="c1", path=str(img), back_path=None)
    a = L.record(card, {"candidates": [{"product_id": 1}], "id_version": "recognizer-v1"}, 1, "matched", 2, None,
                 "wrong product", "identity", "review")
    b = L.record(card, {}, None, "review", 3, None, "unresolved", "identity", "review")

    class Rec:
        version = "recognizer-test"

        def identify(self, path, key="", mode=None):
            prod = SimpleNamespace(product_id=2)
            return SimpleNamespace(product=prod, status="matched", candidates=[SimpleNamespace(product=prod)])
    rep = L.replay(Rec())
    assert rep["counts"]["correct"] == 1 and rep["counts"]["wrong"] == 1 and rep["algorithm"] == "recognizer-test"
    assert {r["id"]: r["outcome"] for r in rep["results"]} == {a: "correct", b: "wrong"}
    img.write_bytes(b"changed")                 # the original scan changed: never scored
    assert L.replay(Rec())["counts"]["checksum_mismatch"] == 2
    assert L.list()[0]["last_replay"]["outcome"] == "checksum_mismatch"
