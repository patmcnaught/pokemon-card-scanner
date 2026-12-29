"""Collection profile (owner-confirmed exclusions) and processing modes (simulated)."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import collection_profile as cp
from app.services.catalog_index import Product
from app.services.identify_pipeline import Reading
from app.services.recognizer import Config, Recognizer, Thresholds
from tests.test_pipeline_core import L, fake_ocr
from tests.test_recognizer import FakeLLM, FakeVisual

T = Thresholds(0.75, 0.03, 15, 2.0, 1.05)


def P(pid, name, set_name, number="145/165", printings=None):
    left, _, total = number.partition("/")
    return Product(pid, 3, "English", pid, set_name, "", name, number, str(int(left)), total, "R", "Pokemon",
                   None, printings if printings is not None else {"Normal": {"market": 1.0}})


MAIN = P(1, "Pokemon Nurse", "Expedition")
WCD = P(2, "Pokemon Nurse - 2004 (Chris Fulop)", "World Championship Decks")
REPRINT = P(3, "Pokemon Nurse", "Expedition (Prerelease Stamp)")   # hypothetical second regular-back product


def cat(products):
    return SimpleNamespace(by_number=lambda l, t, lang=None: [p for p in products if p.number_left == l and
                                                              (t is None or p.number_total == t)],
                           by_name=lambda *a, **k: [], close_names=lambda *a, **k: [], by_name_norm=lambda *a, **k: [])


def recog(products, visual=None, llm=None, escalate=None, profile=None, tmp=None):
    return Recognizer(cat(products), ocr=fake_ocr([L("Pokemon Nurse", 0.05), L("145/165", 0.95)], []),
                      visual=visual, llm=llm, escalate=escalate, derivatives_dir=tmp, profile=profile,
                      config=Config(region_ocr=False, thresholds=T))


ON = lambda: cp.CollectionProfile(exclude_world_championship=True)
OFF = lambda: cp.CollectionProfile(exclude_world_championship=False)


def test_exclusion_enabled_removes_world_championship_candidates():
    r = Recognizer(cat([MAIN, WCD]), profile=ON())
    excl = []
    got = r.candidates([Reading("ocr", "145/165", ["Pokemon Nurse"])], excl)
    assert {c.product.product_id for c in got} == {1}
    assert [(p.product_id, label) for p, label, *_ in excl] == [(2, "World Championship Deck")]


def test_exclusion_disabled_keeps_them():
    r = Recognizer(cat([MAIN, WCD]), profile=OFF())
    assert {c.product.product_id for c in r.candidates([Reading("ocr", "145/165", ["Pokemon Nurse"])])} == {1, 2}


def test_shared_artwork_match_needs_positive_visual_support(tmp_path):
    # Exclusion leaves one candidate; with no visual evidence that alone is not enough.
    r = recog([MAIN, WCD], profile=ON(), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review" and "collection-profile exclusion" in " ".join(r.evidence)
    assert r.signals["profile_excluded"] == [2]
    # Weak visual (above fp_max) is not support either.
    r = recog([MAIN, WCD], FakeVisual({1: (0.90, 10)}), profile=ON(), tmp=tmp_path).identify(tmp_path / "y.jpg")
    assert r.status == "review"
    # Positive visual support for the remaining product: accepted, and the evidence says why.
    r = recog([MAIN, WCD], FakeVisual({1: (0.40, 200)}), profile=ON(), tmp=tmp_path).identify(tmp_path / "z.jpg")
    assert r.status == "matched" and r.product.product_id == 1
    assert any("collection profile excluded 1" in e for e in r.evidence)


def test_disabled_profile_competes_with_world_championship(tmp_path):
    v = FakeVisual({1: (0.40, 200), 2: (0.42, 190)})        # identical artwork: visual cannot separate
    r = recog([MAIN, WCD], v, profile=OFF(), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review" and {c.product.product_id for c in r.candidates} == {1, 2}


def test_ambiguous_remaining_candidates_stay_in_review(tmp_path):
    v = FakeVisual({1: (0.40, 200), 3: (0.41, 195)})
    r = recog([MAIN, WCD, REPRINT], v, profile=ON(), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review" and {c.product.product_id for c in r.candidates} == {1, 3}


def test_unique_without_any_exclusion_is_unchanged(tmp_path):
    r = recog([MAIN], profile=ON(), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.signals["profile_excluded"] == []


def test_gate_requires_support_when_exclusion_made_candidate_unique():
    sig = {"numbered": [1], "corrected": [], "named": [], "families": {}, "stamped": [], "scores": {}, "llm": None}
    assert Recognizer.gate(sig, T)[0] == 1
    assert Recognizer.gate({**sig, "profile_excluded": [2]}, T)[0] is None
    assert Recognizer.gate({**sig, "profile_excluded": [2], "scores": {1: (0.5, 100)}}, T)[0] == 1


def test_profile_setting_is_persisted_and_reversible(tmp_path, monkeypatch):
    from app.services.database import DatabaseService
    db = DatabaseService(tmp_path / "s.db")
    monkeypatch.delenv("EXCLUDE_WORLD_CHAMPIONSHIP", raising=False)
    assert cp.load(db).exclude_world_championship is True            # owner-confirmed default
    p = cp.load(db)
    r = Recognizer(cat([MAIN, WCD]), profile=p)
    p.update({"exclude_world_championship": False})                  # applies to the live recognizer
    assert {c.product.product_id for c in r.candidates([Reading("ocr", "145/165", ["Pokemon Nurse"])])} == {1, 2}
    cp.save(db, p)
    assert cp.load(db).exclude_world_championship is False
    with pytest.raises(ValueError):
        p.update({"exclude_jumbo": True})                               # no unconfirmed exclusions
    monkeypatch.setenv("EXCLUDE_WORLD_CHAMPIONSHIP", "false")
    assert cp.CollectionProfile().exclude_world_championship is False


def test_catalog_records_are_not_touched():
    products = [MAIN, WCD]
    Recognizer(cat(products), profile=ON()).candidates([Reading("ocr", "145/165", ["Pokemon Nurse"])])
    assert products == [MAIN, WCD]


@pytest.mark.parametrize("pair_status,method", [("paired", "duplex_order"), ("paired", "filename"),
                                                 ("unpaired", None), ("paired", "driver")])
def test_processing_never_infers_back_design(tmp_path, pair_status, method):
    """Pairing (by filename, order or driver numbers, or none) is image association only."""
    from app.models import Card, CardStatus
    from app.services.processing import Processing
    from app.services.identify_pipeline import IdResult
    seen = {}

    class Pipe:
        def identify(self, path, key, **kw):
            seen.update(kw)
            return IdResult("review", evidence=["x"])

    card = Card(id="b-0001", filename="f.jpg", path=str(tmp_path / "f.jpg"), back_path=str(tmp_path / "b.jpg"),
                pair_status=pair_status, pair_method=method, status=CardStatus.PENDING)
    db = SimpleNamespace(get_card=lambda cid: card, update_card=lambda c: None)
    q = SimpleNamespace(enqueue=lambda *a, **k: True)
    Processing(db, q, Pipe(), None, None, tmp_path).identify("b-0001")
    assert "back_standard" not in seen and not any("back" in k for k in seen)


# ------------------------------------------------------------ processing modes

TIE = [P(5, "Indeedee", "SV01: Scarlet & Violet Base Set", "153/198"),
       P(6, "Indeedee", "SV: Scarlet & Violet Promo Cards", "153/198")]


def mode_rec(llm, esc, tmp):
    return Recognizer(cat(TIE), ocr=fake_ocr([L("Indeedee", 0.05), L("153/198", 0.95)], []),
                      visual=FakeVisual({5: (0.40, 300), 6: (0.42, 290)}), llm=llm, escalate=esc,
                      derivatives_dir=tmp, config=Config(region_ocr=False, thresholds=T))


def test_fast_mode_never_escalates(tmp_path):
    esc = FakeLLM("SV01")
    r = mode_rec(FakeLLM("SV01"), esc, tmp_path).identify(tmp_path / "x.jpg", mode="fast")
    assert esc.calls == 0 and r.signals["mode"] == "fast"


def test_balanced_escalates_and_same_gate_applies(tmp_path):
    esc = FakeLLM("SV01")
    rc = mode_rec(FakeLLM("SV01"), esc, tmp_path)
    r = rc.identify(tmp_path / "x.jpg", mode="balanced")
    assert esc.calls == 1 and rc.stats["escalations"] == 1
    assert r.status == "matched" and r.product.product_id == 5       # two models + both visual engines
    r = mode_rec(FakeLLM("SV01"), esc, tmp_path).identify(tmp_path / "x.jpg", mode="fast")
    assert r.status == "review"                                       # same card, no escalation: review


def test_thorough_second_pass_only_for_unresolved(tmp_path):
    import cv2
    import numpy as np
    img = tmp_path / "card.jpg"
    cv2.imwrite(str(img), np.full((880, 630, 3), 200, np.uint8))
    rc = Recognizer(cat([MAIN]), ocr=fake_ocr([L("Pokemon Nurse", 0.05), L("145/165", 0.95)], []),
                    derivatives_dir=tmp_path, config=Config(region_ocr=False, thresholds=T))
    r = rc.identify(img, mode="thorough")
    assert r.status == "matched" and rc.stats["second_passes"] == 0     # easy card stays fast
    rc2 = mode_rec(FakeLLM(None), FakeLLM(None), tmp_path)
    r2 = rc2.identify(img, mode="thorough")
    assert rc2.stats["second_passes"] == 1
    # a second pass that is not accepted keeps the first pass's candidates and evidence
    assert {c.product.product_id for c in r2.candidates} == {5, 6}
    assert r2.evidence[-1] == "thorough second pass: no additional evidence accepted"


def test_unknown_mode_rejected(tmp_path):
    with pytest.raises(ValueError):
        mode_rec(None, None, tmp_path).identify(tmp_path / "x.jpg", mode="turbo")


def test_product_without_listed_printing_needs_finish(tmp_path):
    """Regression (test3 reporting fix): 13 matches had no printing and no 'needs' flag."""
    for printings in ({}, {"1st Edition": {"market": None}, "Unlimited": {"market": None}}):
        p = P(1, "Pokemon Nurse", "Expedition", printings=printings)
        r = recog([p], tmp=tmp_path).identify(tmp_path / "x.jpg")
        assert r.status == "matched" and r.printing is None and r.needs == ["finish"]


def _proc_env(tmp_path, card, result):
    from app.services.processing import Processing
    calls = []

    class Pipe:
        def identify(self, path, key, **kw):
            calls.append(kw)
            return result
    store = {card.id: card}
    db = SimpleNamespace(get_card=lambda cid: store.get(cid), update_card=lambda c: store.update({c.id: c}))
    q = SimpleNamespace(enqueue=lambda *a, **k: True)
    return Processing(db, q, Pipe(), None, None, tmp_path), store, calls


def test_second_pass_never_overwrites_confirmed_identity_and_keeps_record(tmp_path):
    from app.models import Card, CardStatus
    from app.services.identify_pipeline import IdResult
    card = Card(id="b-0001", filename="f.jpg", path=str(tmp_path / "f.jpg"), status=CardStatus.MATCHED, sku="PKM-B001-R01-0001",
                details={"identity_confirmed": True, "needs": []})
    proc, store, calls = _proc_env(tmp_path, card, IdResult("review", evidence=["x"]))
    assert proc.reidentify("b-0001") == {"skipped": "identity confirmed by a person"} and calls == []
    card2 = Card(id="b-0002", filename="f.jpg", path=str(tmp_path / "f.jpg"), status=CardStatus.REVIEW, sku="PKM-B001-R01-0002",
                 details={"needs": ["product"]})
    proc, store, calls = _proc_env(tmp_path, card2, IdResult("matched", product=MAIN, printing="Normal",
                                                             price_printing="Normal", confidence=1.0))
    proc.reidentify("b-0002")
    assert calls == [{"mode": "thorough"}]
    c = store["b-0002"]
    assert c.sku == "PKM-B001-R01-0002" and c.details["passes"][0]["mode"] == "thorough" and c.status == CardStatus.MATCHED


def test_reidentification_that_changes_identity_invalidates_listing(tmp_path):
    from app.models import Card, CardStatus
    from app.models.catalog import CatalogEntry
    from app.services.identify_pipeline import IdResult
    card = Card(id="b-0003", filename="f.jpg", path=str(tmp_path / "f.jpg"), status=CardStatus.MATCHED, approved=True,
                price_cents=500, catalog_entry=CatalogEntry(product_id=2, set_name="WCD", product_name="x", number="1"),
                details={"needs": [], "printing": "Normal", "listing_draft": {"ready": True}, "pricing": {"x": 1}})
    proc, store, _ = _proc_env(tmp_path, card, IdResult("review", evidence=["x"]))
    proc.identify("b-0003")
    c = store["b-0003"]
    assert not c.approved and c.catalog_entry is None and "listing_draft" not in c.details and c.price_cents is None
