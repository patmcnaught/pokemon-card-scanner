"""Recognizer decision rules with fake OCR, visual and LLM signals (simulated)."""
from types import SimpleNamespace

from app.services.recognizer import Config, Recognizer, Thresholds, confusion_numbers
from app.services.visual_match import VisualScore
from tests.test_pipeline_core import L, catalog, fake_ocr  # noqa: F401  (fixture)


class FakeVisual:
    def __init__(self, scores):   # product_id -> (featureprint, sift)
        self.scores, self.calls = scores, 0
    def score(self, path, products):
        self.calls += 1
        return [VisualScore(p.product_id, *self.scores.get(p.product_id, (None, None))) for p in products]


class FakeLLM:
    def __init__(self, pick):     # option index, option substring, or None
        self.pick, self.calls = pick, 0
        self.last_options = None
    def choose(self, images, options):
        self.calls += 1
        self.last_options = options
        if self.pick is None:
            return None, "cannot tell"
        if isinstance(self.pick, str):
            return next(i for i, o in enumerate(options) if self.pick in o), "stamp visible"
        return self.pick, "stamp visible"


def rec(catalog, lines, visual=None, llm=None, tmp=None):
    return Recognizer(catalog, ocr=fake_ocr(lines, []), visual=visual, llm=llm, derivatives_dir=tmp,
                      config=Config(region_ocr=False, thresholds=Thresholds(0.75, 0.10, 40, 1.5, 1.05)))


def test_confusion_numbers():
    assert confusion_numbers("O11/l72") == ["011/172"] and confusion_numbers("S8/1O2") == ["58/102"]
    assert confusion_numbers("HP 110") == []


def test_unique_number_match_accepted_and_visual_contradiction_blocks(catalog, tmp_path):
    lines = [L("Mothim", 0.05), L("011/172", 0.95)]
    assert rec(catalog, lines, tmp=tmp_path).identify(tmp_path / "x.jpg").status == "matched"
    r = rec(catalog, lines, FakeVisual({1: (1.3, 5)}), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review" and "contradicts" in " ".join(r.evidence)


TIE = [L("Indeedee", 0.05), L("153/198", 0.95)]      # SV01 (5) vs Deck Exclusives (6)


def test_tie_with_deck_exclusive_needs_visual_and_model(catalog, tmp_path):
    v = FakeVisual({5: (0.40, 300), 6: (0.62, 120)})
    r = rec(catalog, TIE, v, tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review"                       # Deck Exclusives: visual alone is not enough
    r = rec(catalog, TIE, v, FakeLLM("SV01"), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 5


def test_edition_siblings_are_family_match_needing_printing(catalog, tmp_path):
    r = rec(catalog, [L("Lass", 0.05), L("75/102", 0.95)], tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 2 and r.needs == ["printing"]
    assert {o["product_id"] for o in r.signals["printing_options"]} == {2, 3}


def test_tie_with_close_visual_and_no_llm_goes_to_review(catalog, tmp_path):
    v = FakeVisual({5: (0.40, 300), 6: (0.45, 280)})
    r = rec(catalog, TIE, v, tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review" and r.base_identity["name"] == "Indeedee"


def test_llm_alone_never_decides(catalog, tmp_path):
    v = FakeVisual({5: (0.40, 300), 6: (0.45, 280)})       # visual unclear
    llm = FakeLLM(1)
    r = rec(catalog, TIE, v, llm, tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert llm.calls == 1 and r.status == "review"
    assert "Deck Exclusives" in " ".join(llm.last_options)   # constrained to listed candidates


def test_corrected_number_needs_visual_confirmation(catalog, tmp_path):
    lines = [L("Aipom", 0.05), L("210/182", 0.95)]
    assert rec(catalog, lines, tmp=tmp_path).identify(tmp_path / "x.jpg").status == "review"
    r = rec(catalog, lines, FakeVisual({7: (0.35, 250)}), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 7


def test_name_only_needs_visual_and_llm_agreement(catalog, tmp_path):
    lines = [L("Charizard", 0.05)]                            # no number read
    v = FakeVisual({10: (0.30, 400)})
    r = rec(catalog, lines, v, tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review"
    # several same-name candidates (different products): agreement of visual and model accepts
    v = {5: (0.30, 400), 6: (0.70, 60)}
    r = rec(catalog, [L("Indeedee", 0.05)], FakeVisual(v), FakeLLM("SV01"), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 5
    r = rec(catalog, [L("Indeedee", 0.05)], FakeVisual(v), FakeLLM("Deck Exclusives"), tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "review"


def test_latin_reading_never_matches_japanese_product(catalog, tmp_path):
    r = rec(catalog, [L("Pikachu", 0.05), L("025/165", 0.95)], tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.language == "English"


def test_printing_level_kept(catalog, tmp_path):
    r = rec(catalog, [L("Raichu", 0.05), L("14/102", 0.95)], tmp=tmp_path).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.needs == ["finish"] and r.printing is None


# ---- regression tests for defects found on the dev split (milestone 3)
from app.services.catalog_index import Product, norm_name  # noqa: E402
from app.services.identify_pipeline import name_similarity  # noqa: E402


def P(pid, name, set_name, number="142/190", group=1, lang="Japanese"):
    left, _, total = number.partition("/")
    return Product(pid, 85, lang, group, set_name, "", name, number, str(int(left)) if left.isdigit() else left,
                   total or None, "R", "Pokemon", None, {"Normal": {"market": 1.0}})


def test_norm_name_strips_parenthetical_before_number_suffix():
    assert norm_name("Minccino - 142/190 (Mirror Holofoil)") == "minccino" == norm_name("Minccino - 142/190")


def test_containment_rejects_digits_and_short_fragments():
    assert name_similarity("142/190", "Doduo - 142/190 (Mirror Holofoil)") == 0.0
    assert name_similarity("Ser", "Serperior") < 0.86
    from app.services.identify_pipeline import clean_name
    assert name_similarity(clean_name("STAGE1 Mothim"), "Mothim") == 1.0


def test_mirror_holofoil_is_finish_family_but_stamped_groups_are_not(catalog):
    r = Recognizer(catalog)
    fam = r._families([P(1, "Minccino - 142/190", "S4a: Shiny Star V"),
                       P(2, "Minccino - 142/190 (Mirror Holofoil)", "S4a: Shiny Star V")])
    assert fam == {1: 1, 2: 1}
    assert r._families([P(3, "Indeedee", "SV01", "153/198", 30, "English"),
                        P(4, "Indeedee", "Prize Pack Series Cards", "153/198", 31, "English")]) == {}


def test_jumbo_cards_never_candidates(catalog, tmp_path):
    from app.services import recognizer as rmod
    assert rmod.NOT_FEEDABLE.search("Jumbo Cards") and not rmod.NOT_FEEDABLE.search("SM Promos")


def test_vintage_name_with_trailing_hp_is_cleaned():
    from app.services.identify_pipeline import clean_name
    assert clean_name("Brock's Rhydon 80 HP") == "Brock's Rhydon" and clean_name("Entei 80 HI") == "Entei"


# ---- regression tests for defects found on the held-out test split (milestone 3)

def test_generic_word_is_not_a_name_match():
    assert name_similarity("Energy", "Fire Energy") == 0.0
    assert name_similarity("Grass Energy", "Fire Energy") < 0.86


def test_family_collapse_with_extra_reprint_candidate():
    """Venusaur: Base Set + Shadowless + Celebrations reprint. Family is collapsed; visual picks the family."""
    from app.services.recognizer import Recognizer, Thresholds
    t = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
    sig = {"numbered": [42355, 107010, 250321], "corrected": [], "named": [], "llm": None,
           "scores": {42355: (0.60, 124), 107010: (0.50, 394), 250321: (0.70, 101)},
           "families": {42355: 42355, 107010: 42355}, "stamped": []}
    win, how = Recognizer.gate(sig, t)
    assert win == 42355 and how.startswith("family:")


def test_stamped_variant_needs_model_agreement():
    """Florges: main set vs League stamped promo. Visual alone must not choose."""
    from app.services.recognizer import Recognizer, Thresholds
    t = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
    sig = {"numbered": [1, 2], "corrected": [], "named": [], "llm": None, "families": {},
           "scores": {1: (0.70, 60), 2: (0.40, 300)}, "stamped": [2]}
    assert Recognizer.gate(sig, t)[0] is None
    assert Recognizer.gate({**sig, "llm": 2}, t)[0] == 2


def test_visual_contradiction_blocks_misread_total():
    """Grass Energy: OCR total misread to another real card; a poor visual match must block it."""
    from app.services.recognizer import Recognizer, Thresholds
    sig = {"numbered": [9], "corrected": [], "named": [], "llm": None, "families": {}, "stamped": [],
           "scores": {9: (0.95, 12)}}
    assert Recognizer.gate(sig, Thresholds(0.75, 0.03, 15, 2.0, 0.9))[0] is None


# ---- regression tests for defects found on the fresh held-out set (test2)

def test_unown_letters_and_dark_prefix_are_different_names():
    assert name_similarity("Unown", "Unown [W]") < 0.86
    assert name_similarity("Raichu", "Dark Raichu") < 0.86
    assert name_similarity("Charizard", "Charizard GX") >= 0.86


def test_deck_exclusive_is_subtle_variant():
    from app.services.recognizer import STAMPED
    assert STAMPED.search("Deck Exclusives") and STAMPED.search("Blister Exclusives")


def test_single_candidate_confirmation_needs_strong_visual():
    """Will's Xatu read as 073/141 (Exeggutor); a weak visual 'confirmation' must not accept."""
    from app.services.recognizer import Recognizer, Thresholds
    t = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
    sig = {"numbered": [], "corrected": [], "named": [], "llm": None, "families": {}, "stamped": [],
           "jp_numbered": [7], "scores": {7: (0.70, 40)}}
    assert Recognizer.gate(sig, t)[0] is None
    assert Recognizer.gate({**sig, "scores": {7: (0.45, 300)}}, t)[0] == 7


def test_escalation_asks_second_model_only_when_needed(catalog, tmp_path):
    v = FakeVisual({5: (0.40, 300), 6: (0.62, 120)})
    first, second = FakeLLM("Deck Exclusives"), FakeLLM("SV01")      # first disagrees with visual
    r = Recognizer(catalog, ocr=fake_ocr(TIE, []), visual=v, llm=first, escalate=second, derivatives_dir=tmp_path,
                   config=Config(region_ocr=False, thresholds=Thresholds(0.75, 0.03, 15, 2.0, 1.05))).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 5 and second.calls == 1
    first2, second2 = FakeLLM("SV01"), FakeLLM("SV01")               # first agrees: no escalation
    Recognizer(catalog, ocr=fake_ocr(TIE, []), visual=v, llm=first2, escalate=second2, derivatives_dir=tmp_path,
               config=Config(region_ocr=False, thresholds=Thresholds(0.75, 0.03, 15, 2.0, 1.05))).identify(tmp_path / "y.jpg")
    assert second2.calls == 0


def test_two_models_and_both_visual_engines_agree_rule():
    from app.services.recognizer import Recognizer, Thresholds
    t = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
    base = {"numbered": [1, 2], "corrected": [], "named": [], "families": {}, "stamped": [],
            "scores": {1: (0.50, 200), 2: (0.52, 190)}}            # visual has no clear margin
    assert Recognizer.gate({**base, "llm": 1}, t)[0] is None        # one model + unclear visual: no
    assert Recognizer.gate({**base, "llm": 1, "llm_votes": [1, 1]}, t)[0] == 1
    assert Recognizer.gate({**base, "llm": 1, "llm_votes": [1, 2]}, t)[0] is None   # models disagree
    split = {**base, "scores": {1: (0.50, 150), 2: (0.52, 190)}}   # visual engines disagree
    assert Recognizer.gate({**split, "llm": 1, "llm_votes": [1, 1]}, t)[0] is None


# ---- regression tests for the test3 defect (Garchomp C)

def test_lone_stamped_candidate_needs_support():
    from app.services.recognizer import Recognizer, Thresholds
    t = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
    sig = {"numbered": [2], "corrected": [], "named": [], "llm": None, "families": {}, "stamped": [2],
           "scores": {2: (0.65, 60)}}
    assert Recognizer.gate(sig, t)[0] is None
    assert Recognizer.gate({**sig, "llm": 2}, t)[0] == 2


def test_catalog_entry_without_total_is_a_candidate():
    from types import SimpleNamespace
    from app.services.identify_pipeline import Reading
    reg = P(1, "Garchomp C", "Supreme Victors", "60", 10, "English")          # catalog lists "60" only
    promo = P(2, "Garchomp C - 60/147 (League Promo)", "League & Championship Cards", "60/147", 11, "English")
    def by_number(l, t, lang=None):
        return [promo] if t else [reg, promo]
    cat = SimpleNamespace(by_number=by_number, by_name=lambda *a, **k: [], close_names=lambda *a, **k: [],
                          by_name_norm=lambda *a, **k: [])
    ids = {c.product.product_id for c in Recognizer(cat).candidates([Reading("ocr", "60/147", ["Garchomp C"])])}
    assert ids == {1, 2}


def test_confirmation_thresholds_reject_recorded_xatu_error():
    from app.services.recognizer import Recognizer, Thresholds
    sig = {"numbered": [], "corrected": [], "named": [], "llm": None, "families": {}, "stamped": [],
           "jp_numbered": [631831], "scores": {631831: (0.7328, 42)}}       # recorded test2 signals
    assert Recognizer.gate(sig, Thresholds())[0] is None
    good = {**sig, "scores": {631831: (0.6094, 379)}}                       # typical true match on test3
    assert Recognizer.gate(good, Thresholds())[0] == 631831


def test_high_value_name_only_match_needs_a_person():
    """Regression (test5): WoTC promo Pikachu ($496) accepted as the World Collection promo ($310)
    from a name-only pool by visual + model agreement."""
    t = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
    sig = {"numbered": [], "corrected": [], "named": [1, 2, 3], "families": {}, "stamped": [], "llm": 2,
           "scores": {1: (0.99, 91), 2: (0.586, 183), 3: (1.05, 19)}}
    assert Recognizer.gate(sig, t)[0] == 2                                   # without prices: accepted
    win, how = Recognizer.gate({**sig, "max_price": {1: 495.67, 2: 310.0, 3: 1.0}}, t)
    assert win is None and "name only" in how
    assert Recognizer.gate({**sig, "max_price": {1: 495.67, 2: 12.0, 3: 1.0}}, t)[0] == 2    # cheap winner: unchanged
    numbered = {**sig, "numbered": [2], "named": [], "max_price": {2: 310.0}}
    assert Recognizer.gate(numbered, t)[0] == 2                              # number read: unchanged
    off = Thresholds(0.75, 0.03, 15, 2.0, 1.05, name_only_max_usd=0)
    assert Recognizer.gate({**sig, "max_price": {2: 310.0}}, off)[0] == 2


def test_anniversary_reprint_with_same_art_and_number_needs_a_person():
    """Regression (test5): ME 30th Celebration Classic Collection Dark Tyranitar 19/109 accepted as
    EX Team Rocket Returns 19/109 because two models and both visual engines agreed (same artwork)."""
    t = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
    sig = {"numbered": [1, 2], "corrected": [], "named": [], "families": {}, "stamped": [], "llm": 1,
           "llm_votes": [1, 1], "scores": {1: (0.40, 300), 2: (0.41, 290)}}
    assert Recognizer.gate(sig, t)[0] == 1                                   # ordinary pool: accepted
    win, how = Recognizer.gate({**sig, "art_reprint": [2]}, t)
    assert win is None and "anniversary reprint" in how
    assert Recognizer.gate({**sig, "art_reprint": [9]}, t)[0] == 1           # reprint not in pool: unchanged
