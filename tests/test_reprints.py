"""Anniversary reprints vs original printings: gate rules on recorded signals, the stamp
detector on synthetic logos, and names with stylised suffixes (simulated). Physical
regression: tests/test_physical_fixtures.py (private)."""

import cv2
import numpy as np
import pytest

from app.services.identify_pipeline import clean_name, name_similarity
from app.services.recognizer import Recognizer, Thresholds
from app.services.stamps import StampDetector, has_known_logo, is_anniversary

T = Thresholds(0.75, 0.03, 15, 2.0, 1.05)
ORIG, REPRINT = 1, 2       # same name and number; REPRINT is the anniversary Classic Collection product


def sig(stamp, fp_orig=0.70, fp_rep=0.55, **kw):
    s = {"numbered": [ORIG, REPRINT], "corrected": [], "named": [], "families": {}, "stamped": [],
         "art_reprint": [REPRINT], "anniversary": [REPRINT], "known_logo": [REPRINT], "llm": None,
         "scores": {ORIG: (fp_orig, 120), REPRINT: (fp_rep, 200)}, "stamp": stamp, "max_price": {ORIG: 40.0, REPRINT: 2.0}}
    s.update(kw)
    return s


def test_logo_resolves_the_reprint_when_visual_agrees():
    win, how = Recognizer.gate(sig(0.80), T)
    assert win == REPRINT and "anniversary logo detected" in how


def test_no_logo_never_accepts_the_expensive_original():
    for stamp in (0.30, 0.55, None):        # absent, unclear, detector unavailable
        win, how = Recognizer.gate(sig(stamp), T)
        assert win is None and ("same artwork and number" in how or "anniversary" in how)


def test_logo_but_visual_prefers_the_original_stays_in_review():
    win, _ = Recognizer.gate(sig(0.80, fp_orig=0.40, fp_rep=0.60), T)
    assert win is None


def test_logo_with_several_anniversary_candidates_is_not_guessed():
    s = sig(0.80, numbered=[ORIG, REPRINT, 3], anniversary=[REPRINT, 3], art_reprint=[REPRINT, 3],
            scores={ORIG: (0.7, 100), REPRINT: (0.55, 200), 3: (0.56, 190)})
    assert Recognizer.gate(s, T)[0] is None


def test_logo_on_the_card_blocks_a_non_anniversary_match():
    """Any accepted product (here a unique number match) must be an anniversary printing when
    the logo is on the card: otherwise the original would be listed for a reprint."""
    s = {"numbered": [ORIG], "corrected": [], "named": [], "families": {}, "stamped": [], "art_reprint": [],
         "anniversary": [], "known_logo": [], "llm": None, "scores": {ORIG: (0.5, 200)}, "stamp": 0.80}
    win, how = Recognizer.gate(s, T)
    assert win is None and "not an anniversary printing" in how
    assert Recognizer.gate({**s, "stamp": 0.40}, T)[0] == ORIG               # no logo: unchanged


def test_anniversary_match_without_its_logo_goes_to_review():
    s = {"numbered": [REPRINT], "corrected": [], "named": [], "families": {}, "stamped": [], "art_reprint": [],
         "anniversary": [REPRINT], "known_logo": [REPRINT], "llm": None, "scores": {REPRINT: (0.5, 200)}}
    assert Recognizer.gate({**s, "stamp": 0.80}, T)[0] == REPRINT
    win, how = Recognizer.gate({**s, "stamp": 0.40}, T)
    assert win is None and "no anniversary logo" in how
    # a logo design the templates do not know (e.g. 20th anniversary) never counts against it
    assert Recognizer.gate({**s, "stamp": 0.40, "known_logo": []}, T)[0] == REPRINT


def test_catalog_tags_come_from_set_and_product_names():
    P = lambda s, n: type("P", (), {"set_name": s, "name": n})()
    assert is_anniversary(P("ME: 30th Celebration Classic Collection", "Sneasel"))
    assert is_anniversary(P("MEE: Mega Evolution Energies", "Basic Grass Energy - 009 (30th Celebration)"))
    assert is_anniversary(P("McDonald's 25th Anniversary Promos", "Froakie"))
    assert not is_anniversary(P("Neo Genesis", "Sneasel"))
    assert has_known_logo(P("Celebrations", "Pikachu")) and not has_known_logo(P("CP6: Expansion Pack 20th Anniversary", "X"))


# ---------------------------------------------------------------- detector (synthetic logo)


def _logo(colour):
    """A Pikachu-head-like silhouette with ears and two digits, white outline."""
    t = np.full((260, 340, 3), (40, 80, 30), np.uint8)
    m = np.zeros((260, 340), np.uint8)
    cv2.ellipse(m, (170, 170), (120, 85), 0, 0, 360, 255, -1)
    cv2.fillPoly(m, [np.array([[60, 140], [20, 10], [120, 100]]), np.array([[280, 140], [320, 10], [220, 100]])], 255)
    t[m > 0] = colour
    cv2.putText(t, "3", (95, 215), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (40, 40, 220), 8)
    cv2.putText(t, "0", (215, 215), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (40, 40, 220), 8)
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(t, cs, -1, (250, 250, 250), 5)
    return t, m


@pytest.fixture
def detector(tmp_path):
    t, m = _logo((40, 200, 240))
    cv2.imwrite(str(tmp_path / "logo.png"), t)
    cv2.imwrite(str(tmp_path / "logo_mask.png"), m)
    return StampDetector(tmp_path)


def _card(with_logo, colour=(40, 200, 240), where=(900, 300), rot=None):
    rng = np.random.default_rng(5)
    card = rng.integers(60, 200, (2100, 1500, 3), dtype=np.uint8)
    card = cv2.GaussianBlur(card, (31, 31), 0)
    if with_logo:
        t, m = _logo(colour)
        y, x = where
        card[y:y + 260, x:x + 340][m > 0] = t[m > 0]
        card[y:y + 260, x:x + 340][(m == 0) & (t.sum(2) > 700)] = 250
    return card if rot is None else cv2.rotate(card, rot)


def test_detector_finds_the_logo_anywhere_and_in_other_colours(detector):
    assert detector.detect(_card(True), 600).present
    assert detector.detect(_card(True, where=(200, 1000)), 600).present             # other position
    assert detector.detect(_card(True, colour=(200, 60, 160)), 600).present          # other colour scheme
    assert detector.detect(_card(True, rot=cv2.ROTATE_180), 600).present             # upside down
    assert not detector.detect(_card(False), 600).present


def test_no_templates_means_no_evidence(tmp_path):
    d = StampDetector(tmp_path / "missing")
    assert not d.available and d.detect(_card(True), 600) is None


# ---------------------------------------------------------------- names


def test_level_text_is_removed_even_when_misread():
    assert clean_name("Crobat & 1V.44") == "Crobat &"
    assert clean_name("Rayquaza LV.X") == "Rayquaza"
    assert clean_name("Pikachu Lv.12") == "Pikachu"


def test_stylised_suffix_glyph_fills_only_the_candidates_suffix():
    assert name_similarity("Crobat &", "Crobat G") >= 0.86
    assert name_similarity("Garchomp &", "Garchomp C") >= 0.86
    assert name_similarity("Mew &", "Mewtwo") < 0.86
    assert name_similarity("Crobat G", "Crobat GL") < 0.86 or name_similarity("Crobat G", "Crobat GL") <= name_similarity("Crobat G", "Crobat G")
