"""One valuation service (milestone 7, priority 1): owned value never includes unconfirmed
candidate prices; totals reconcile across set, batch and route; speculative ranges are separate."""

from types import SimpleNamespace

from app.models import CardStatus
from app.services.catalog_index import Product
from app.services.collection_profile import CollectionProfile
from app.services.routing import RoutingRules
from app.services.valuation import summarize

R = RoutingRules()


def prod(pid, name, prices, set_name="SV01: Scarlet & Violet Base Set", number="001/198"):
    left, total = number.split("/")
    return Product(pid, 3, "English", 1, set_name, "SVI", name, number, left, total, "Rare", "Pokemon", None,
                   {k: {"market": v} for k, v in prices.items()})


P = {1: prod(1, "Cheap", {"Normal": 0.20}, number="001/198"),
     2: prod(2, "Mid", {"Holofoil": 2.00}, number="002/198"),
     3: prod(3, "Good", {"Holofoil": 25.00}, number="003/198", set_name="SV02: Paldea Evolved"),
     4: prod(4, "Finish", {"Normal": 3.00, "Holofoil": 40.00}, number="004/198"),
     5: prod(5, "Huge candidate", {"Holofoil": 400.00}, number="005/198"),
     6: prod(6, "Other candidate", {"Normal": 1.00}, number="006/198")}


class Cat:
    def get(self, pid):
        return P.get(pid)

    def by_number(self, left, total=None, language=None):
        return [p for p in P.values() if p.number_left == left]


def card(cid, pid=None, printing=None, status=CardStatus.MATCHED, batch="b1", needs=(), candidates=(), **extra):
    ce = SimpleNamespace(product_id=pid, set_name=P[pid].set_name, market_price=None) if pid else None
    d = {"needs": list(needs), "printing": printing, "candidates": [{"product_id": c} for c in candidates], **extra}
    return SimpleNamespace(id=cid, batch_id=batch, status=status, error=None, catalog_entry=ce, details=d,
                           price_cents=extra.pop("price_cents", None) if "price_cents" in extra else None)


CARDS = [
    card("a", 1, "Normal"),                                          # bulk 0.20
    card("b", 2, "Holofoil"),                                        # lot 2.00
    card("c", 3, "Holofoil", batch="b2"),                            # priority 25.00
    card("d", 4, None, needs=["finish"]),                            # finish unknown: floor 3.00, max 40.00
    card("e", None, status=CardStatus.REVIEW, needs=["product"], candidates=(5, 6)),   # unidentified
    card("f", 1, "Normal", removed={"reason": "sold"}),              # excluded
]


def test_owned_value_excludes_candidates_and_held_floors():
    s = summarize(CARDS, Cat(), R, CollectionProfile())
    assert s["reference_value_usd"] == 27.20                         # 0.20 + 2.00 + 25.00 only
    assert s["reference_value_cards"] == 3
    assert s["held_minimum_usd"] == 3.00 and s["held_minimum_cards"] == 1
    assert s["unpriced_cards"] == 1
    spec = s["review_speculative"]
    assert spec["cards"] == 2 and spec["max_usd"] == 440.00          # 40 (finish) + 400 (candidate): review only
    assert s["reference_value_usd"] < spec["max_usd"]


def test_totals_reconcile_across_set_batch_and_route():
    s = summarize(CARDS, Cat(), R, CollectionProfile())
    ref = s["reference_value_usd"]
    assert round(sum(x["reference_value"] for x in s["by_set"]), 2) == ref
    assert round(sum(x["reference_value"] for x in s["by_batch"]), 2) == ref
    assert round(s["individual_listing"]["reference_value"] + s["lot"]["reference_value"]
                 + s["bulk"]["reference_value"], 2) == ref
    assert round(sum(x["realizable_net"] for x in s["by_batch"]), 2) == s["estimated_realizable_net_usd"]
    assert sum(x["cards"] for x in s["by_batch"]) == 5                # removed card excluded
    assert s["ebay_valuation_usd"] is None and s["realized_proceeds_usd"] is None


def test_confirmed_listing_value_needs_identity_and_condition():
    c = card("g", 3, "Holofoil", identity_confirmed=True, condition_reviewed=True)
    c.price_cents = 2299
    s = summarize([c, card("h", 3, "Holofoil")], Cat(), R, CollectionProfile())
    assert s["confirmed_listing_value_usd"] == 22.99


def test_dashboard_value_block_uses_the_shared_service(tmp_path, monkeypatch):
    """The legacy /api/dashboard value block reports the same totals as /api/inventory/valuation."""
    import app.services.database as dbmod
    from app.routers import pipeline as Pmod
    from app.routers import workspace
    from app.services import operations
    from app.services.database import DatabaseService
    db = DatabaseService(tmp_path / "scanner.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    monkeypatch.setattr(Pmod, "_catalog", Cat(), raising=False)
    monkeypatch.setattr(workspace, "_cached", lambda *a, **k: {"ok": True, "installed": [], "loaded": [], "probed": False})
    seen = {}
    real = operations.valuation
    monkeypatch.setattr(operations, "valuation", lambda *a, **k: seen.setdefault("v", real(*a, **k)))
    out = workspace.dashboard()["value"]
    assert "estimated_market_max" not in out and "estimated_market_min" not in out
    assert out["reference_value"] == seen["v"]["reference_value_usd"]
    assert out["review_speculative"] == seen["v"]["review_speculative"]


def test_condition_summary_separates_provisional_confirmed_and_validated(tmp_path, monkeypatch):
    import app.services.database as dbmod
    from app.services import operations
    from app.services.database import DatabaseService
    from tests.test_processing import FakeCatalog, FakePipeline, batch
    from app.services.card_visual import BackLibrary
    from app.services.jobs import JobQueue
    from app.services.processing import Processing
    db = DatabaseService(tmp_path / "scanner.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    proc = Processing(db, JobQueue(db.db_path), FakePipeline(), FakeCatalog(), None, tmp_path, None, BackLibrary())
    d = batch(tmp_path / "scans", 4)
    proc.ingest(str(d))
    ids = [c.id for c in sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)]
    db.merge_details(ids[0], {"condition_assessment": {"suggested": "LP", "model_attempts": [
        {"model": "a", "outcome": "technical_failure"}, {"model": "b", "outcome": "abstained"}]}})
    db.merge_details(ids[1], {"condition_assessment": {"suggested": None}, "condition_reviewed": True})
    c = operations.valuation(db, None)["condition"]
    assert c["provisional_suggestions"] == {"LP": 1, "no suggestion": 1}
    assert c["person_confirmed"] == 1 and c["validated_against_known_condition"] == 0
    assert c["model_technical_failures"] == 1 and c["model_abstentions"] == 1
