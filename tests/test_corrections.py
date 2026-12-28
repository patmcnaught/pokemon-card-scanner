"""Manual corrections and confirmed references (simulated)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.services.database as dbmod
from app.models import Card, CardStatus, Session
from app.routers import pipeline as pr
from app.services.corrections import Corrections
from app.services.database import DatabaseService
from app.services.visual_match import VisualMatcher
from tests.fixtures import front_bytes
from tests.test_pipeline_core import catalog  # noqa: F401


@pytest.fixture
def env(tmp_path, monkeypatch, catalog):
    db = DatabaseService(tmp_path / "s.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    img = tmp_path / "f.jpg"; img.write_bytes(front_bytes(1))
    card = Card(id="s1-0000", filename="f.jpg", path=str(img), status=CardStatus.REVIEW, pair_status="paired",
                details={"id_status": "review", "candidates": [{"product_id": 5}, {"product_id": 6}],
                         "needs": ["product"], "signals": {"numbered": [5, 6]}})
    db.create_session(Session(id="s1", folder=str(tmp_path), cards=[card]))
    pr.set_services(None, tmp_path, catalog)
    from app.main import app
    return TestClient(app), db


def test_correction_preserves_prediction_and_adds_reference(env, catalog):
    client, db = env
    r = client.post("/api/cards/s1-0000/correct", json={"product_id": 6, "reason": "Deck Exclusives stamp visible"})
    assert r.status_code == 200, r.text
    card = db.get_card("s1-0000")
    assert card.status == CardStatus.MATCHED and card.catalog_entry.product_id == 6
    assert card.details["prediction_original"]["candidates"] == [{"product_id": 5}, {"product_id": 6}]
    assert card.details["correction"]["reason"].startswith("Deck Exclusives")
    assert card.id == "s1-0000" and not card.approved          # same physical record, approval cleared
    c = Corrections(db.db_path)
    assert c.references(6) == [card.path] and c.references(5) == []   # only its own product
    assert c.list()[0]["original"]["status"] == "review"


def test_correction_rejects_unknown_product_or_printing(env):
    client, db = env
    assert client.post("/api/cards/s1-0000/correct", json={"product_id": 999999, "reason": "x"}).status_code == 400
    assert client.post("/api/cards/s1-0000/correct",
                       json={"product_id": 4, "printing": "Reverse Holofoil", "reason": "x"}).status_code == 400


def test_correction_without_printing_keeps_finish_pending(env):
    client, db = env
    client.post("/api/cards/s1-0000/correct", json={"product_id": 4, "reason": "Raichu"})
    assert db.get_card("s1-0000").details["needs"] == ["finish"]
    client.post("/api/cards/s1-0000/correct", json={"product_id": 4, "printing": "Holofoil", "reason": "holo"})
    assert db.get_card("s1-0000").details["needs"] == []


def test_confirmed_reference_only_scores_its_product(env, catalog, tmp_path):
    client, db = env
    Corrections(db.db_path).add_reference(6, "s1-0000", db.get_card("s1-0000").path, "confirmed")
    asked = []
    def refs(pid):
        asked.append(pid)
        return Corrections(db.db_path).references(pid)
    vm = VisualMatcher(engines=("phash",), offline=True, extra_refs=refs)
    scores = {s.product_id: s for s in vm.score(Path(db.get_card("s1-0000").path), [catalog.get(5), catalog.get(6)])}
    assert scores[6].phash == 0 and scores[5].phash is None     # no catalog image offline; 5 gets nothing
    assert asked == [5, 6]


def test_regression_export(env, catalog, tmp_path):
    client, db = env
    client.post("/api/cards/s1-0000/correct", json={"product_id": 6, "reason": "stamp"})
    n = Corrections(db.db_path).export_regression(tmp_path / "reg.json", catalog)
    assert n == 1
