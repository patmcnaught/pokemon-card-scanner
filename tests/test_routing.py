"""Economic routing (simulated): value bands, profitability, holds that are never bulked,
reverse holo rule, condition requirement, settings validation and review integration."""

from types import SimpleNamespace

import pytest

from app.models import CardStatus
from app.services.catalog_index import Product
from app.services.collection_profile import CollectionProfile
from app.services.routing import RoutingRules, realizable, route

R = RoutingRules()


class NoVariants:
    """A catalog in which the card has no same-number variants."""
    def by_number(self, left, total=None, language=None):
        return []


CAT = NoVariants()


def product(prices):
    return Product(1, 3, "English", 1, "SV01: Scarlet & Violet Base Set", "SVI", "Mon", "001/198", "1", "198",
                   "Rare", "Pokemon", None, {k: {"market": v} for k, v in prices.items()})


def card(status=CardStatus.MATCHED, needs=(), printing="Normal", **details):
    return SimpleNamespace(status=status, error=None, details={"needs": list(needs), "printing": printing, **details})


@pytest.mark.parametrize("value,expected", [(0.40, "bulk"), (0.99, "bulk"), (1.00, "lot"), (2.99, "lot"),
                                            (3.25, "lot"), (4.00, "individual"), (8.00, "individual"), (10.00, "priority"),
                                            (49.99, "priority"), (50.00, "detailed_review"), (480.0, "detailed_review")])
def test_value_bands(value, expected):
    # $3.25 market: expected net after fees and shipping is $0.84 (< $1), so it goes to a lot
    assert route(card(), product({"Normal": value}), R, catalog=CAT)["route"] == expected


def test_uncertain_identity_is_never_bulked():
    for c in (card(status=CardStatus.REVIEW), card(needs=["product"]), card(needs=["printing"]),
              card(status=CardStatus.QUARANTINED)):
        assert route(c, product({"Normal": 0.10}), R, catalog=CAT)["route"] in ("hold_identification", "hold_image")


def test_unknown_finish_is_held_when_a_printing_could_be_worth_more():
    c = card(needs=["finish"], printing=None)
    assert route(c, product({"Normal": 0.20, "Reverse Holofoil": 0.40}), R, catalog=CAT)["route"] == "bulk"   # every printing under $1
    r = route(c, product({"Normal": 0.20, "Holofoil": 6.00}), R)
    assert r["route"] == "hold_finish" and r["value_max"] == 6.00


def test_missing_prices_are_held_not_bulked():
    assert route(card(), product({"Normal": None}), R, catalog=CAT)["route"] == "hold_price"
    assert route(card(needs=["finish"], printing=None), product({"Normal": 0.2, "Holofoil": None}), R, catalog=CAT)["route"] == "hold_price"
    assert route(card(), None, R, catalog=CAT)["route"] == "hold_price"


def test_confirmed_reverse_holo_is_bulk_only():
    c = card(printing="Reverse Holofoil")
    assert route(c, product({"Normal": 0.2, "Reverse Holofoil": 25.0}), R, CollectionProfile(), catalog=CAT)["route"] == "bulk"
    off = CollectionProfile(route_reverse_holo_to_bulk=False)
    assert route(c, product({"Normal": 0.2, "Reverse Holofoil": 25.0}), R, off, catalog=CAT)["route"] == "priority"


def test_condition_only_for_listing_routes_unless_requested():
    assert not route(card(), product({"Normal": 0.5}), R, catalog=CAT)["condition_required"]
    assert route(card(), product({"Normal": 15.0}), R, catalog=CAT)["condition_required"]
    assert route(card(condition_requested=True), product({"Normal": 0.5}), R, catalog=CAT)["condition_required"]


def test_thresholds_are_settings_and_validated():
    r = RoutingRules(bulk_below_usd=2.0, lot_below_usd=5.0)
    assert route(card(), product({"Normal": 1.5}), r, catalog=CAT)["route"] == "bulk"
    with pytest.raises(ValueError):
        RoutingRules(bulk_below_usd=5.0, lot_below_usd=3.0).validate()


def test_realizable_estimates():
    assert realizable({"route": "bulk"}, R) == R.bulk_value_per_card_usd
    assert realizable({"route": "lot", "value": 2.0}, R) == 1.0
    assert realizable({"route": "priority", "expected_net": 12.5}, R) == 12.5
    assert realizable({"route": "hold_identification"}, R) is None


def test_review_question_follows_the_route():
    from app.services.review import question
    c = SimpleNamespace(status=CardStatus.MATCHED, error=None, catalog_entry=None,
                        details={"needs": [], "printing": "Normal", "route": {"route": "bulk", "label": "Bulk",
                                                                              "reason": "worth $0.40", "condition_required": False}})
    assert question(c, None)["kind"] == "done"
    c.details["condition_requested"] = True
    assert question(c, None)["kind"] == "condition"
    c.details = {"needs": [], "printing": "Normal", "route": {"route": "detailed_review", "reason": "worth $80",
                                                              "condition_required": True}}
    assert question(c, None)["kind"] == "confirm"
    c.details["identity_confirmed"] = True
    assert question(c, None)["kind"] == "condition"


def test_routing_settings_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.services.database as dbmod
    from app.services.database import DatabaseService
    from app.main import app
    monkeypatch.setattr(dbmod, "_db_service", DatabaseService(tmp_path / "s.db"))
    c = TestClient(app)
    assert c.get("/api/settings/routing").json()["bulk_below_usd"] == 1.0
    assert c.put("/api/settings/routing", json={"bulk_below_usd": 0.5}).json()["bulk_below_usd"] == 0.5
    assert c.put("/api/settings/routing", json={"lot_below_usd": 100}).status_code == 400      # above individual
    assert c.put("/api/settings/routing", json={"nonsense": 1}).status_code == 400


def test_valuation_separates_reference_estimates_and_ebay(tmp_path, monkeypatch):
    from app.services import operations as ops
    from app.services.database import DatabaseService
    from app.models import Card, Session
    from app.models.catalog import CatalogEntry
    db = DatabaseService(tmp_path / "v.db")
    def mk(i, route, value, net=None):
        return Card(id=f"b-{i:04d}", filename="f.jpg", path="", batch_id="b", status=CardStatus.MATCHED,
                    catalog_entry=CatalogEntry(product_id=i, set_name="SV01", product_name="X", number="1"),
                    details={"route": {"route": route, "label": route, "reason": "", "value": value, "expected_net": net,
                                       "condition_required": route in ("individual", "priority")}})
    cards = [mk(1, "bulk", 0.5), mk(2, "lot", 2.0), mk(3, "priority", 20.0, 14.0),
             Card(id="b-0004", filename="f.jpg", path="", batch_id="b", status=CardStatus.REVIEW, details={})]
    db.create_session(Session(id="b", folder=str(tmp_path), cards=cards))
    v = ops.valuation(db, None)
    assert v["reference_value_usd"] == 22.5 and v["reference_value_cards"] == 3
    assert v["bulk"]["cards"] == 1 and v["lot"]["realizable"] == 1.0 and v["individual_listing"]["expected_net"] == 14.0
    assert v["estimated_realizable_net_usd"] == round(R.bulk_value_per_card_usd + 1.0 + 14.0, 2)
    assert v["held"]["cards"] == 1 and v["ebay_valuation_usd"] is None and v["realized_proceeds_usd"] is None
    assert v["value_bands"]["under $1"] == 1 and v["value_bands"]["$10 to $50"] == 1
