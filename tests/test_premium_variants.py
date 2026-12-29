"""Premium printing safeguard (milestone 7, priority 0).

The catalog structures below copy TCGCSV as it is: premium parallels are separate products with
the same set and collector number (Eevee 074/131 in Prismatic Evolutions: the ordinary card with
Normal and Reverse Holofoil printings, a Poke Ball Pattern product and a Master Ball Pattern
product, each with a single "Holofoil" printing). Prices are the catalog's at the time of writing.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.models import CardStatus
from app.services.catalog_index import Product
from app.services.collection_profile import CollectionProfile, bulk_routing
from app.services.routing import RoutingRules, route
from app.services.variants import ordinary_reverse, premium_siblings

R = RoutingRules()
PRE = "SV: Prismatic Evolutions"


def prod(pid, name, prices, set_name=PRE, number="074/131"):
    left, total = number.split("/") if "/" in number else (number, None)
    return Product(pid, 3, "English", 23821, set_name, "PRE", name, number, left, total, "Common", "Pokemon", None,
                   {k: {"market": v} for k, v in prices.items()})


EEVEE = prod(610429, "Eevee", {"Normal": 0.24, "Reverse Holofoil": 0.33})
POKE_BALL = prod(610590, "Eevee (Poke Ball Pattern)", {"Holofoil": 1.12})
MASTER_BALL = prod(610691, "Eevee (Master Ball Pattern)", {"Holofoil": 9.17})
EEVEE_EX = prod(610430, "Eevee ex - 075/131", {"Holofoil": 5.43}, number="075/131")


class Catalog:
    def __init__(self, *products):
        self.p = {p.product_id: p for p in products}

    def get(self, pid):
        return self.p.get(pid)

    def by_number(self, left, total=None, language=None):
        return [p for p in self.p.values() if p.number_left == left and (total is None or p.number_total == total)]


CAT = Catalog(EEVEE, POKE_BALL, MASTER_BALL, EEVEE_EX)
OWNER = CollectionProfile()          # reverse holos to bulk: on (the owner's setting)
assert OWNER.route_reverse_holo_to_bulk


def card(printing, needs=(), confirmed=False, status=CardStatus.MATCHED):
    d = {"needs": list(needs), "printing": printing}
    if confirmed:
        d["identity_confirmed"] = True
    return SimpleNamespace(status=status, error=None, details=d)


# ------------------------------------------------------------ the owner's Master Ball Eevee


def test_master_ball_eevee_cannot_be_bulked_before_confirmation():
    # as recognised on the live record: the ordinary Eevee product, printing not resolved
    assert route(card(None, needs=["printing"]), EEVEE, R, OWNER, CAT)["route"] == "hold_identification"
    # if a pass had guessed the ordinary reverse holo or normal printing, the patterned
    # parallels (Master Ball $9.17) hold the card instead of bulking it
    for printing in ("Reverse Holofoil", "Normal"):
        r = route(card(printing), EEVEE, R, OWNER, CAT)
        assert r["route"] == "hold_variant", (printing, r)
        assert "Master Ball" in r["reason"]


def test_master_ball_eevee_cannot_be_bulked_after_confirmation():
    r = route(card("Holofoil", confirmed=True), MASTER_BALL, R, OWNER, CAT)
    assert r["route"] == "individual" and r["value"] == 9.17
    # a conflicting printing label on the premium product never triggers the reverse holo rule
    r = route(card("Reverse Holofoil", confirmed=True), MASTER_BALL, R, OWNER, CAT)
    assert r["route"] != "bulk"
    assert any("collectible variant" in s for s in r["safeguards"])
    # without the catalog (variant check impossible) it still routes by its own value
    assert route(card("Holofoil", confirmed=True), MASTER_BALL, R, OWNER, None)["route"] == "individual"


def test_master_ball_stays_out_of_bulk_with_any_threshold_setting():
    for bulk_below in (1.0, 5.0, 9.0):
        rules = RoutingRules(bulk_below_usd=bulk_below, lot_below_usd=max(3.0, bulk_below + 1),
                             individual_below_usd=max(10.0, bulk_below + 2))
        assert route(card("Holofoil", confirmed=True), MASTER_BALL, rules, OWNER, CAT)["route"] != "bulk"


# ------------------------------------------------------------ classification


@pytest.mark.parametrize("name,set_name", [
    ("Eevee (Master Ball Pattern)", PRE), ("Eevee (Poke Ball Pattern)", PRE),
    ("Pikachu (Cosmos Holo)", "SV01: Scarlet & Violet Base Set"), ("Snorlax (Cracked Ice Holo)", "SV01: Scarlet & Violet Base Set"),
    ("Pikachu (Staff Prerelease)", "SV01: Scarlet & Violet Base Set"), ("Sprigatito (Pokemon League)", "SV01: Scarlet & Violet Base Set"),
    ("Charizard (Pikachu Stamped)", "SV01: Scarlet & Violet Base Set"), ("Mew (Energy Symbol Pattern)", "SV01: Scarlet & Violet Base Set"),
    ("Pikachu", "SV: Scarlet & Violet Promo Cards"), ("Pikachu", "McDonald's Promos 2026"), ("Mewtwo", "Celebrations: Classic Collection"),
])
def test_premium_variants_are_never_ordinary_reverse_holos(name, set_name):
    ok, why = ordinary_reverse(prod(1, name, {"Reverse Holofoil": 0.2}, set_name=set_name), "Reverse Holofoil")
    assert not ok, why


def test_only_an_exact_reverse_holo_printing_qualifies():
    assert ordinary_reverse(EEVEE, "Reverse Holofoil")[0]
    for printing in (None, "Holofoil", "Normal", "1st Edition Holofoil", "Reverse Holofoil (Master Ball)", "not reverse holo"):
        assert not ordinary_reverse(EEVEE, printing)[0], printing
    assert not ordinary_reverse(None, "Reverse Holofoil")[0]                       # product unknown


def test_profile_rule_alone_never_bulks_without_product_metadata():
    assert bulk_routing(OWNER, "Reverse Holofoil") is None                          # no product: nothing qualifies
    assert bulk_routing(OWNER, "Reverse Holofoil", MASTER_BALL) is None
    assert bulk_routing(OWNER, "Reverse Holofoil", EEVEE)                           # ordinary


def test_siblings_are_same_set_same_number():
    sib = {s["product_id"]: s for s in premium_siblings(CAT, EEVEE)}
    assert set(sib) == {610590, 610691} and sib[610691]["max_price"] == 9.17


# ------------------------------------------------------------ holds instead of bulk


def test_ordinary_reverse_holo_is_bulk_once_the_owner_confirmed_which_card():
    assert route(card("Reverse Holofoil", confirmed=True), EEVEE, R, OWNER, CAT)["route"] == "bulk"


def test_ordinary_reverse_holo_without_premium_siblings_is_bulk():
    solo = prod(5, "Bidoof", {"Normal": 0.1, "Reverse Holofoil": 0.2}, set_name="SV01: Scarlet & Violet Base Set", number="150/198")
    assert route(card("Reverse Holofoil"), solo, R, OWNER, Catalog(solo))["route"] == "bulk"


def test_missing_prices_never_bulk():
    unpriced = prod(7, "Bidoof", {"Normal": None, "Reverse Holofoil": None}, set_name="SV01: Scarlet & Violet Base Set", number="150/198")
    assert route(card("Reverse Holofoil"), unpriced, R, OWNER, Catalog(unpriced))["route"] == "hold_price"
    assert route(card("Reverse Holofoil"), None, R, OWNER, CAT)["route"] == "hold_price"
    # an unpriced premium sibling holds a cheap card too
    plain = prod(8, "Bidoof", {"Normal": 0.1}, set_name="SV01: Scarlet & Violet Base Set", number="150/198")
    stamped = prod(9, "Bidoof (Prerelease)", {"Holofoil": None}, set_name="SV01: Scarlet & Violet Base Set", number="150/198")
    assert route(card("Normal"), plain, R, OWNER, Catalog(plain, stamped))["route"] == "hold_variant"


def test_without_a_catalog_low_routes_are_held_unless_confirmed():
    assert route(card("Normal"), EEVEE, R, OWNER, None)["route"] == "hold_variant"
    assert route(card("Normal", confirmed=True), EEVEE, R, OWNER, None)["route"] == "bulk"


def test_lot_route_also_respects_premium_siblings():
    lotty = prod(11, "Umbreon", {"Holofoil": 2.0}, number="060/131")
    master = prod(12, "Umbreon (Master Ball Pattern)", {"Holofoil": 45.0}, number="060/131")
    assert route(card("Holofoil"), lotty, R, OWNER, Catalog(lotty, master))["route"] == "hold_variant"
    assert route(card("Holofoil", confirmed=True), lotty, R, OWNER, Catalog(lotty, master))["route"] == "lot"


def test_variant_hold_asks_which_card_with_all_parallels():
    from app.services.review import question
    c = card("Normal")
    c.details["route"] = route(c, EEVEE, R, OWNER, CAT)
    c.catalog_entry = SimpleNamespace(product_id=EEVEE.product_id, market_price=0.24)
    c.price_cents = None
    q = question(c, CAT)
    assert q["kind"] == "candidates"
    assert [o["product_id"] for o in q["options"]][:1] == [610429]
    assert {610590, 610691} <= {o["product_id"] for o in q["options"]}


# ------------------------------------------------------------ real catalog (local only)


CATALOG_DB = Path(__file__).resolve().parent.parent / "data" / "catalog.db"


@pytest.mark.skipif(not CATALOG_DB.exists(), reason="local catalog not available")
def test_real_catalog_eevee_074_has_the_master_ball_parallel():
    from app.services.catalog_index import CatalogIndex
    cat = CatalogIndex(CATALOG_DB)
    eevee = cat.get(610429)
    names = {s["name"] for s in premium_siblings(cat, eevee)}
    assert "Eevee (Master Ball Pattern)" in names
    for printing in ("Reverse Holofoil", "Normal"):
        assert route(card(printing), eevee, R, OWNER, cat)["route"] == "hold_variant"
    assert route(card("Holofoil", confirmed=True), cat.get(610691), R, OWNER, cat)["route"] not in ("bulk", "lot")


# ------------------------------------------------------------ end to end through processing and review


def test_master_ball_eevee_end_to_end_never_bulk(tmp_path, monkeypatch):
    """Identified as the ordinary Eevee (normal printing, $0.24) by the pipeline, priced, then the
    owner confirms the Master Ball product in review and the card is re-priced: bulk at no step."""
    import app.services.database as dbmod
    from app.services.card_visual import BackLibrary
    from app.services.database import DatabaseService
    from app.services.identify_pipeline import IdResult
    from app.services.jobs import JobQueue
    from app.services.processing import Processing
    from app.services.publish_guard import listing_problems
    from app.services.review import ReviewService, question
    from tests.test_processing import batch

    class EeveeCatalog(Catalog):
        def built_at(self):
            return "2026-12-29T00:00:00+00:00"

    class Pipe:
        mode = "balanced"

        def identify(self, path, key, mode=None):
            return IdResult("matched", product=EEVEE, printing="Normal", price_printing="Normal", confidence=0.95,
                            needs=[], readers=["ocr"])

    cat = EeveeCatalog(EEVEE, POKE_BALL, MASTER_BALL, EEVEE_EX)
    db = DatabaseService(tmp_path / "scanner.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    q = JobQueue(db.db_path, base_backoff=0.0)
    proc = Processing(db, q, Pipe(), cat, None, tmp_path, None, BackLibrary())
    d = batch(tmp_path / "scans", 4)
    proc.ingest(str(d))
    cid = sorted(db.get_session(d.name).cards, key=lambda c: c.scan_seq)[0].id
    proc.identify(cid)
    proc.price(cid)
    proc.draft(cid)
    c = db.get_card(cid)
    assert c.details["route"]["route"] == "hold_variant" and not c.details.get("bulk_route")
    assert c.details["pricing"]["recommendation"] == "hold_variant"            # never the price model's "bulk"
    qq = question(c, cat)
    assert qq["kind"] == "candidates" and 610691 in [o["product_id"] for o in qq["options"]]

    ReviewService(db, cat, q).act(cid, "select", {"product_id": 610691})       # the owner confirms Master Ball
    c = db.get_card(cid)
    assert "route" not in c.details and "bulk_route" not in c.details           # stale route cleared at once
    proc.price(cid)
    proc.draft(cid)
    c = db.get_card(cid)
    assert c.details["route"]["route"] == "individual" and c.details["route"]["value"] == 9.17
    assert not c.details.get("bulk_route")
    assert not any("bulk" in p.lower() for p in listing_problems(c))
