"""Milestone 8: physical rescan reliability (Basic Energy type, generic-name fallback, candidate
order, printed set codes from region crops, oversized anniversary logos, Energy symbol classifier).
Synthetic data only; the physical regression harness is scripts/physical_regression.py."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from app.services.catalog_index import Product, norm_name
from app.services.identify_pipeline import NAME_OK, Candidate, Reading, basic_energy_title, name_similarity, reading_from_ocr
from app.services.recognizer import Recognizer, candidate_order, fuzzy_name_score
from app.services.energy_symbol import EnergyReading, EnergySymbolClassifier, energy_type_of, hue_compatible
from app.services import stamps
from app.services.set_codes import parse_printed_code


def L(text, y, x=0.05, h=0.015):
    return SimpleNamespace(text=text, confidence=1.0, x=x, y=y, w=0.3, h=h)


def P(pid, name, set_name, number, card_type="Pokemon", abbr=""):
    left, _, total = number.partition("/")
    return Product(pid, 3, "English", hash(set_name) % 1000, set_name, abbr, name, number,
                   str(int(left)) if left.isdigit() else left, total or None, "R", card_type, None,
                   {"Holofoil": {"market": 1.0}})


MEE = "MEE: Mega Evolution Energies"
PRODUCTS = [
    P(713250, "Basic Water Energy - 011 (30th Celebration)", MEE, "011", "Basic Energy", "MEE"),
    P(713251, "Basic Lightning Energy - 012 (30th Celebration)", MEE, "012", "Basic Energy", "MEE"),
    P(713249, "Basic Fire Energy - 010 (30th Celebration)", MEE, "010", "Basic Energy", "MEE"),
    P(88496, "R Energy", "EX Team Rocket Returns", "95/109", "Special Energy", "TRR"),
    P(90001, "Double Turbo Energy", "SWSH09: Brilliant Stars", "151/172", "Special Energy", "BRS"),
    P(90002, "Mega Gardevoir ex - 060/132", "ME01: Mega Evolution", "060/132", "Pokemon", "MEG"),
    P(685510, "Mega Gardevoir ex - 032", "ME: Mega Evolution Promo", "032", "Pokemon", "MEP"),
]


class FakeCatalog:
    def __init__(self, products=PRODUCTS):
        self.products = products

    def by_number(self, left, total, lang=None):
        return [p for p in self.products if p.number_left == str(left).lstrip("0") or p.number_left == left
                if (total is None or p.number_total == total)]

    def by_name(self, name, lang=None, limit=50):
        return [p for p in self.products if norm_name(p.name) == norm_name(name)]

    def close_names(self, name, cutoff=0.86, n=4):
        import difflib
        key = norm_name(name)
        return difflib.get_close_matches(key, sorted({norm_name(p.name) for p in self.products}), n=n, cutoff=cutoff) \
            if len(key) >= 4 else []

    def by_name_norm(self, nn, lang=None, limit=80):
        return [p for p in self.products if norm_name(p.name) == nn]

    def by_set_number(self, sets, left, total):
        return [p for p in self.products if p.set_name in sets and p.number_left == str(int(left))
                and (total is None or p.number_total == total)]

    def get(self, pid):
        return next((p for p in self.products if p.product_id == pid), None)


class FakeCodes:
    codes = {"MEE": [{"set": MEE, "language": "English"}], "MEP": [{"set": "ME: Mega Evolution Promo", "language": "English"}]}

    def lookup(self, code, language=None):
        return [e for e in self.codes.get(code.upper(), []) if not language or e["language"] == language]


def rec():
    r = Recognizer(FakeCatalog(), stamps=False, energy=False)
    r.set_codes = FakeCodes()
    return r


def energy_reading(lines, visual):
    rd = reading_from_ocr(lines)
    if visual is not None:
        rd.energy_visual = EnergyReading(visual, 0.9, 0.3, {visual: 0.9}, "classified")
    else:
        rd.energy_visual = EnergyReading(None, 0.4, 0.01, {}, "unknown")
    return rd


def top(cands):
    return cands[0].product.product_id if cands else None


# ---------------------------------------------------------------- Basic Energy title structure

@pytest.mark.parametrize("title", ["Basic • Energy", "Basic 4 Energy", "Basic C Energy", "Basic Energy", "Basic + Energy"])
def test_unreadable_or_missing_type_symbol_is_recognised_only_in_the_title_structure(title):
    t = basic_energy_title([L(title, 0.08)])
    assert t is not None and t["type"] is None and not t["conflict"]


def test_title_structure_not_found_elsewhere():
    assert basic_energy_title([L("R Energy", 0.08)]) is None
    assert basic_energy_title([L("Double Turbo Energy", 0.08)]) is None
    assert basic_energy_title([L("Basic 4 Energy", 0.9)]) is None          # not in the title area
    assert basic_energy_title([L("Pikachu 4 Energy", 0.08)]) is None


def test_category_label_does_not_hide_the_typed_title():
    t = basic_energy_title([L("Basic Energy", 0.02), L("Basic Lightning Energy", 0.07)])
    assert t["type"] == "lightning"
    assert basic_energy_title([L("Basic Fire Energy", 0.02), L("Basic Water Energy", 0.07)])["conflict"]


def test_digits_and_letters_are_never_translated_into_a_type_by_text_alone():
    assert name_similarity("Basic 4 Energy", "Basic Lightning Energy - 012 (30th Celebration)") < NAME_OK
    assert name_similarity("Basic C Energy", "Basic Water Energy - 011 (30th Celebration)") < NAME_OK
    assert name_similarity("Basic Energy", "Basic Water Energy - 011 (30th Celebration)") < NAME_OK


def test_energy_type_of_catalog_names():
    assert energy_type_of("Basic Lightning Energy - 012 (30th Celebration)") == "lightning"
    assert energy_type_of("Lightning Energy") == "lightning"
    assert energy_type_of("Basic Fire Energy (Cosmos Holo)") == "fire"
    assert energy_type_of("R Energy", "Special Energy") is None
    assert energy_type_of("Double Turbo Energy") is None
    assert energy_type_of("Lightning Energy", "Special Energy") is None


# ---------------------------------------------------------------- Basic Energy recognition path

CODE_012 = [L("Basic Energy", 0.02), L("Basic 4 Energy", 0.07), L("MEE EN", 0.93), L("012", 0.932, x=0.13)]
CODE_011_C = [L("Basic Energy", 0.02), L("Basic C Energy", 0.07), L("MEE EN", 0.93), L("011", 0.932, x=0.13)]
CODE_011_NONE = [L("Basic Energy", 0.02), L("ENERGY", 0.02, x=0.6), L("MEE EN 011", 0.93)]
CODE_012_BULLET = [L("Basic • Energy", 0.07), L("MEE EN 012", 0.93)]


@pytest.mark.parametrize("lines,visual,want", [(CODE_012, "lightning", 713251), (CODE_011_C, "water", 713250),
                                               (CODE_011_NONE, "water", 713250), (CODE_012_BULLET, "lightning", 713251)])
def test_symbol_read_as_digit_letter_or_missing_resolved_with_image_and_code(lines, visual, want):
    cands = rec().candidates([energy_reading(lines, visual)])
    c = cands[0]
    assert c.product.product_id == want and c.name_score >= NAME_OK, [(x.product.name, x.name_score) for x in cands]
    assert "number" in c.kinds and any("classified" in e for e in c.evidence)
    assert all(x.product.product_id != 88496 or x.name_score < NAME_OK for x in cands)


@pytest.mark.parametrize("lines", [CODE_012, CODE_012_BULLET])
def test_type_not_established_by_the_image_stays_below_acceptance(lines):
    """The bullet used to be accepted as 'any Energy type' with the number deciding (0.92)."""
    cands = rec().candidates([energy_reading(lines, None)])
    c = next(x for x in cands if x.product.product_id == 713251)
    assert c.name_score < NAME_OK and any("not established" in e for e in c.evidence)


def test_image_type_conflicting_with_the_collector_number_blocks():
    cands = rec().candidates([energy_reading(CODE_012, "water")])
    c = next(x for x in cands if x.product.product_id == 713251)
    assert c.name_score < NAME_OK and any("is water, candidate is lightning" in e for e in c.evidence)


def test_title_type_word_conflicting_with_the_number_blocks_even_with_matching_image():
    lines = [L("Basic Fire Energy", 0.07), L("MEE EN 012", 0.93)]
    cands = rec().candidates([energy_reading(lines, "lightning")])
    c = next(x for x in cands if x.product.product_id == 713251)
    assert c.name_score < NAME_OK and any("title reads fire" in e for e in c.evidence)


def test_number_alone_never_accepts_a_basic_energy():
    """Number and set code match, no title structure read at all: no name evidence, no match."""
    cands = rec().candidates([reading_from_ocr([L("MEE EN 012", 0.93)])])
    assert all(c.name_score < NAME_OK for c in cands)


# ---------------------------------------------------------------- generic names, Special Energy

def test_generic_energy_reading_retrieves_nothing():
    """Recorded failure: OCR 'Energy' retrieved R Energy (EX Team Rocket Returns) at a floored 0.86."""
    cands = rec().candidates([Reading("ocr", None, ["Energy"])])
    assert not any(c.product.product_id == 88496 for c in cands)


def test_generic_name_never_outranks_the_printed_code_candidate():
    rd = energy_reading([L("Energy", 0.07), L("MEE EN 012", 0.93)], None)
    cands = rec().candidates([rd])
    assert top(cands) == 713251


@pytest.mark.parametrize("name,number,pid", [("R Energy", "95/109", 88496), ("Double Turbo Energy", "151/172", 90001)])
def test_genuine_special_energy_still_identified(name, number, pid, tmp_path):
    lines = [L(name, 0.05), L(number, 0.95, x=0.8)]
    r = Recognizer(FakeCatalog(), ocr=lambda path, languages=("en-US",): lines if languages[0] != "ja-JP" else [],
                   stamps=False, energy=False, derivatives_dir=tmp_path)
    r.set_codes = FakeCodes()
    res = r.identify(tmp_path / "x.jpg")
    assert res.status == "matched" and res.product.product_id == pid, res.evidence


def test_fuzzy_name_score_is_not_inflated():
    assert fuzzy_name_score("energy", "renergy") == 0.5               # a different card, not a misread
    assert fuzzy_name_score("raichu", "darkraichu") == 0.5
    assert fuzzy_name_score("megacardevoirex", "megagardevoirex") > 0.9
    assert fuzzy_name_score("mewtwoe", "mewtwoex") > 0.9            # stylised "ex" half read (physical scan)
    assert fuzzy_name_score("unown", "unownw") == 0.5                 # another card
    assert fuzzy_name_score("", "x") == 0.0


def test_close_name_candidate_scores_honestly():
    cands = rec().candidates([Reading("ocr", None, ["Mega Cardevoir ex"])])
    assert cands and all(abs(c.name_score - fuzzy_name_score("megacardevoirex", "megagardevoirex")) < 0.02 for c in cands)


# ---------------------------------------------------------------- candidate order and support labels

def test_candidate_order_support_before_name_score():
    def C(pid, score, kinds, ev):
        c = Candidate(P(pid, f"X{pid}", "S", "1/2"), score, evidence=ev)
        c.kinds = kinds
        return c
    name_only = C(1, 0.95, {"name"}, ["ocr: name 'x' only"])
    coded = C(2, 0.40, {"number"}, ["ocr: printed MEE EN 012 matches MEE #012; name score 0.40"])
    number = C(3, 0.40, {"number"}, ["ocr: number 012 matches; name score 0.40"])
    accepted = C(4, 0.90, {"number"}, ["ocr: number 012 matches; name score 0.90"])
    order = [c.product.product_id for c in sorted([name_only, number, coded, accepted], key=candidate_order)]
    assert order == [4, 2, 3, 1]
    assert coded.summary()["support"] == "printed set code and number"
    assert number.summary()["support"] == "collector number"
    assert name_only.summary()["support"] == "name only"


# ---------------------------------------------------------------- printed set code from region crops

def test_region_crop_code_parsed_anywhere_in_the_crop():
    lines = [L("Illus. Saboteri", 0.2), L("• MEP EN 032", 0.45), L("Mega Evolution ex rule", 0.7)]
    assert parse_printed_code(lines) is None                       # full-card rule: bottom 20% only
    pc = parse_printed_code(lines, min_y=0.0)
    assert (pc.code, pc.lang, pc.number) == ("MEP", "EN", "032")


def test_region_codes_adopted_only_when_crops_agree():
    pc = lambda t: Recognizer._region_code([L(t, 0.5)])
    res = SimpleNamespace(evidence=[])
    rd = Reading("ocr")
    Recognizer._adopt_region_code(rd, [pc("MEP EN 032"), None, pc("• MEP EN 032")], res)
    assert rd.printed and rd.printed.number == "032" and rd.printed.box is None
    rd2, res2 = Reading("ocr"), SimpleNamespace(evidence=[])
    Recognizer._adopt_region_code(rd2, [pc("MEP EN 032"), pc("MEP EN 082")], res2)
    assert rd2.printed is None and "conflicting" in res2.evidence[0]


def test_region_code_resolves_name_only_pool():
    """Recorded failure (original scan, position 16): title read, printed code missed by the full
    card OCR; the region crops read MEP EN 032, which makes the promo the unique number match."""
    rd = Reading("ocr", None, ["Mega Cardevoir ex"])
    Recognizer._adopt_region_code(rd, [Recognizer._region_code([L("• MEP EN 032", 0.4)])], SimpleNamespace(evidence=[]))
    cands = rec().candidates([rd])
    assert top(cands) == 685510 and "number" in cands[0].kinds and cands[0].name_score >= NAME_OK


# ---------------------------------------------------------------- anniversary logo layout (any size)

YELLOW, RED = (60, 200, 240), (30, 30, 215)


def logo_card(d_frac, digits=("3", "0"), ears=True, ear_shift=0.0, w=1000, h=1397, flip=False):
    img = np.full((h, w, 3), YELLOW, np.uint8)
    d = d_frac * w
    cx, cy = w / 2, h * 0.72
    scale = 0.31 * d / 22.0
    th = max(2, int(0.05 * d))
    for txt, x in zip(digits, (cx - d / 2, cx + d / 2)):
        (tw, tht), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, scale, th)
        cv2.putText(img, txt, (int(x - tw / 2), int(cy + tht / 2)), cv2.FONT_HERSHEY_SIMPLEX, scale, RED, th)
    if ears:
        for ex, ey in stamps.LAYOUT_EARS:
            px, py = cx + ex * d, cy + (ey + ear_shift) * d
            tri = np.array([[px, py - 0.25 * d], [px - 0.18 * d, py + 0.22 * d], [px + 0.18 * d, py + 0.22 * d]], np.int32)
            cv2.fillPoly(img, [tri], (20, 20, 20))
    return cv2.rotate(img, cv2.ROTATE_180) if flip else img


def test_oversized_logo_detected():
    r = stamps.logo_layout(logo_card(0.25))
    assert r is not None and r[0] >= stamps.STAMP_PRESENT and r[1] == "layout:oversized"


def test_standard_size_logo_detected_by_the_same_layout():
    r = stamps.logo_layout(logo_card(0.105))
    assert r is not None and r[0] >= stamps.STAMP_PRESENT and r[1] == "layout"


def test_upside_down_logo_detected():
    r = stamps.logo_layout(logo_card(0.25, flip=True))
    assert r is not None and r[0] >= stamps.STAMP_PRESENT


@pytest.mark.parametrize("kw", [dict(ears=False), dict(digits=("0", "3")), dict(digits=("3", "3")),
                                dict(ear_shift=0.4), dict(digits=("8", "0"))])
def test_similar_shapes_and_colours_are_not_the_logo(kw):
    assert stamps.logo_layout(logo_card(0.25, **kw)) is None


def test_plain_card_is_not_the_logo():
    assert stamps.logo_layout(np.full((1397, 1000, 3), YELLOW, np.uint8)) is None


def test_detector_reports_layout_when_templates_miss_it(tmp_path):
    det = stamps.StampDetector(tmp_path)           # no outline templates at all
    assert det.detect(logo_card(0.25)) is None     # nothing loaded: the detector is unavailable
    det.templates = [("dummy", np.zeros((20, 20), np.float32), np.zeros((20, 20), np.uint8))]   # matches nothing
    r = det.detect(logo_card(0.25))
    assert r.present and r.template == "layout:oversized" and r.box is not None


# ---------------------------------------------------------------- Energy symbol classifier

def _bolt(size=96):
    m = np.zeros((size, size), np.uint8)
    pts = np.array([[60, 0], [20, 52], [46, 52], [30, 96], [80, 36], [52, 36], [70, 0]]) * size / 96
    cv2.fillPoly(m, [pts.astype(np.int32)], 1)
    return m.astype(bool)


def _drop(size=96):
    m = np.zeros((size, size), np.uint8)
    cv2.circle(m, (48, 62), 32, 1, -1)
    cv2.fillPoly(m, [np.array([[48, 0], [18, 50], [78, 50]], np.int32)], 1)
    return m.astype(bool)


def _leaf(size=96):
    m = np.zeros((size, size), np.uint8)
    cv2.ellipse(m, (48, 48), (44, 22), 45, 0, 360, 1, -1)
    return m.astype(bool)


@pytest.fixture
def glyphs(tmp_path):
    p = tmp_path / "g.npz"
    np.savez_compressed(p, masks=np.array([_bolt(), _drop(), _leaf()]), types=np.array(["lightning", "water", "grass"]),
                        ids=np.array([1, 2, 3]))
    return EnergySymbolClassifier(p)


def energy_card(mask, bg):
    card = np.full((558, 400, 3), bg, np.uint8)
    g = cv2.resize(mask.astype(np.uint8) * 255, (200, 200), interpolation=cv2.INTER_NEAREST)
    region = card[180:380, 100:300]
    region[g > 0] = (15, 15, 15)
    return card


def test_classifier_reads_the_central_glyph(glyphs):
    r = glyphs.classify(energy_card(_bolt(), (40, 200, 230)))       # yellow card, black bolt
    assert r.type == "lightning" and r.status == "classified"
    r = glyphs.classify(energy_card(_drop(), (220, 140, 40)))       # blue card, black drop
    assert r.type == "water"


def test_classifier_card_colour_conflict_is_unknown(glyphs):
    r = glyphs.classify(energy_card(_drop(), (40, 160, 40)))        # drop-like glyph on a green card
    assert r.type is None and r.conflict


def test_classifier_no_glyph_and_unavailable(glyphs, tmp_path):
    assert glyphs.classify(np.full((558, 400, 3), (40, 200, 230), np.uint8)).status == "no_glyph"
    assert EnergySymbolClassifier(tmp_path / "missing.npz").classify(np.zeros((10, 10, 3), np.uint8)).status == "unavailable"


def test_hue_compatibility():
    assert hue_compatible("water", 105) and not hue_compatible("water", 50)
    assert hue_compatible("lightning", 30) and not hue_compatible("lightning", 105)
    assert hue_compatible("metal", None) and not hue_compatible("fire", None)
