"""Milestone 11 premium protection: same-card special releases in other sets (Cosmos Holo blister
exclusives, prerelease stamps) hold a card that would otherwise go to bulk or a lot; product vs
exact-printing status with the plausible printings and reference values; tags from catalog
metadata only. Catalog shapes copy TCGCSV (e.g. Lucario 64/99 Next Destinies and its Cosmos Holo
product in Blister Exclusives)."""

from types import SimpleNamespace

from app.models import CardStatus
from app.services import premium
from app.services.catalog_index import Product
from app.services.collection_profile import CollectionProfile
from app.services.routing import RoutingRules, route


def prod(pid, name, set_name, number, prices, rarity="Holo Rare", lang="English"):
    left, total = number.split("/") if "/" in number else (number, None)
    return Product(pid, 3, lang, 1, set_name, "X", name, number, left, total, rarity, "Pokemon", None,
                   {k: {"market": v} for k, v in prices.items()})


class Catalog:
    def __init__(self, *products):
        self.p = {p.product_id: p for p in products}

    def get(self, pid):
        return self.p.get(pid)

    def by_number(self, left, total=None, language=None):
        return [p for p in self.p.values() if p.number_left == left and (total is None or p.number_total == total)]


LUCARIO = prod(1, "Lucario", "Next Destinies", "64/99", {"Normal": 0.40, "Reverse Holofoil": 0.60}, "Rare")
COSMOS = prod(2, "Lucario - 64/99 (Cosmos Holo)", "Blister Exclusives", "64/99", {"Holofoil": 6.50}, "Promo")
OTHER_NAME = prod(3, "Tornadus - 64/99 (Cosmos Holo)", "Blister Exclusives", "64/99", {"Holofoil": 9.0}, "Promo")
REPRINT_PLAIN = prod(4, "Lucario", "Some Regular Set", "64/99", {"Normal": 0.3}, "Rare")
WCD = prod(5, "Lucario - 2012 (Some Player)", "World Championship Decks", "64/99", {"Normal": 0.2}, "Rare")
CAT = Catalog(LUCARIO, COSMOS, OTHER_NAME, REPRINT_PLAIN, WCD)


def card(printing, needs=(), confirmed=False):
    d = {"needs": list(needs), "printing": printing}
    if confirmed:
        d["identity_confirmed"] = True
    return SimpleNamespace(status=CardStatus.MATCHED, error=None, details=d)


def test_variant_family_finds_same_card_special_releases_in_other_sets_only():
    fam = premium.variant_family(CAT, LUCARIO, CollectionProfile())
    ids = [f["product_id"] for f in fam]
    assert 2 in ids                       # Cosmos Holo blister exclusive of the same card
    assert 3 not in ids                   # another card's Cosmos Holo with the same number
    assert 4 not in ids                   # a plain reprint in a regular set is not a variant
    assert 5 not in ids                   # World Championship decks: excluded by the owner's profile
    cos = fam[0]
    assert cos["price_max"] == 6.50 and "special_holo" in cos["tags"] and not cos["same_set"]


def test_cross_set_premium_variant_holds_a_bulk_route():
    r = route(card("Normal"), LUCARIO, RoutingRules(), CollectionProfile(), CAT)
    assert r["route"] == "hold_variant" and "Cosmos Holo" in r["reason"]
    # once a person confirms which card it is, the ordinary route applies
    r = route(card("Normal", confirmed=True), LUCARIO, RoutingRules(), CollectionProfile(), CAT)
    assert r["route"] == "bulk"


def test_printing_status_separates_product_from_exact_printing():
    st = premium.printing_status(card(None, needs=["finish"]), LUCARIO, CAT, CollectionProfile())
    assert st["product_identified"] and not st["exact_printing_identified"]
    assert "finish or edition not confirmed" in st["open"]
    kinds = {(o["kind"], o.get("printing") or o["name"]) for o in st["options"]}
    assert ("printing", "Normal") in kinds and ("variant_product", "Lucario - 64/99 (Cosmos Holo)") in kinds
    assert st["value_ceiling"] == 6.50 and premium.potentially_valuable(st, 5.0)
    # confirmed identity and printing: exact
    st = premium.printing_status(card("Normal", confirmed=True), LUCARIO, CAT, CollectionProfile())
    assert st["exact_printing_identified"] and not premium.potentially_valuable(st, 5.0)


def test_tags_come_from_metadata_and_never_claim_texture():
    sir = prod(10, "Umbreon ex - 161/131", "SV: Prismatic Evolutions", "161/131", {"Holofoil": 1000.0},
               "Special Illustration Rare")
    t = premium.tags(sir)
    assert t[0] == "special_illustration_rare" and "textured_rarity" in t
    assert "not verified" in premium.LABELS["textured_rarity"]
    mb = prod(11, "Eevee (Master Ball Pattern)", "SV: Prismatic Evolutions", "074/131", {"Holofoil": 9.0}, "Common")
    assert "master_ball_pattern" in premium.tags(mb)
    fe = prod(12, "Charizard", "Base Set", "4/102", {"1st Edition Holofoil": 9000.0, "Holofoil": 400.0})
    assert "first_edition" in premium.tags(fe) and "first_edition" not in premium.tags(fe, "Holofoil")
    assert premium.tags(None) == []
