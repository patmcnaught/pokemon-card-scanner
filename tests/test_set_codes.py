"""Printed set codes, collector numbers without totals, symbol-tolerant names (simulated: fake
OCR lines and a small fixture catalog; no card is hardcoded in the application)."""

import csv
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.catalog_index import CatalogIndex, build
from app.services.identify_pipeline import name_similarity, reading_from_ocr
from app.services.recognizer import Config, Recognizer, Thresholds
from app.services.set_codes import SetCodes, parse_printed_code
from app.services.visual_match import VisualScore

SETS = {1: ("MEE: Mega Evolution Energies", "MEE"), 2: ("ME: 30th Celebration", "30C"),
        3: ("ME: 30th Celebration Classic Collection", "30C"), 4: ("XY - Primal Clash", "PRC"),
        5: ("Decoy Set", "DCY"), 6: ("SVE: Scarlet & Violet Energies", "SVE")}
PRODUCTS = [  # productId, name, number, group, subtype, market
    (101, "Basic Grass Energy - 001", "1", 1, "Normal", 0.13),
    (102, "Basic Fire Energy - 002", "2", 1, "Normal", 0.13),
    (109, "Basic Grass Energy - 009 (30th Celebration)", "009", 1, "Holofoil", 0.18),
    (110, "Basic Fire Energy - 010 (30th Celebration)", "010", 1, "Holofoil", 0.18),
    (201, "Nidoran F", "087/128", 2, "Holofoil", 0.24),
    (202, "Nidoran M", "088/128", 2, "Holofoil", 0.24),
    (301, "Dark Tyranitar", "19/109", 3, "Holofoil", 5.0),
    (401, "Nidoran (F)", "66/160", 4, "Normal", 0.30),
    (501, "Nidoran F", "087/128", 5, "Normal", 0.10),       # same number and name, other set
    (601, "Basic Grass Energy", "009", 6, "Normal", 0.10),  # same number, other energy set
]


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    d = tmp_path_factory.mktemp("cat_codes")
    with open(d / "sets.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group_id", "name", "abbreviation"])
        for g, (n, a) in SETS.items():
            w.writerow([g, n, a])
    by_group = {}
    for row in PRODUCTS:
        by_group.setdefault(row[3], []).append(row)
    for g, rows in by_group.items():
        with open(d / f"products_{g}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["productId", "name", "imageUrl", "extNumber", "extRarity", "extCardType", "marketPrice", "subTypeName"])
            for pid, name, num, _, sub, m in rows:
                w.writerow([pid, name, "", num, "Common", "Pokemon", m, sub])
    build(d, d / "catalog.db")
    return CatalogIndex(d / "catalog.db")


def L(text, x, y, h=0.015):
    return SimpleNamespace(text=text, confidence=1.0, x=x, y=y, w=0.3, h=h)


class GoodVisual:
    """Every candidate looks equally plausible: visual never decides, never contradicts."""
    def score(self, path, products):
        return [VisualScore(p.product_id, 0.40, 300) for p in products]


class FakeEnergy:
    """Stands in for the Energy symbol classifier (app/services/energy_symbol.py)."""
    available = True

    def __init__(self, energy_type="grass"):
        self.energy_type, self.calls = energy_type, 0

    def classify(self, card):
        from app.services.energy_symbol import EnergyReading
        self.calls += 1
        if self.energy_type is None:
            return EnergyReading(None, 0.41, 0.02, {"grass": 0.41}, "unknown")
        return EnergyReading(self.energy_type, 0.9, 0.3, {self.energy_type: 0.9}, "classified")


def recognise(catalog, lines, tmp_path, energy="grass"):
    r = Recognizer(catalog, ocr=lambda path, languages=("en-US",): lines if languages[0] != "ja-JP" else [],
                   visual=GoodVisual(), llm=None, derivatives_dir=tmp_path,
                   energy=FakeEnergy(energy) if isinstance(energy, (str, type(None))) else energy,
                   config=Config(region_ocr=False, thresholds=Thresholds(0.75, 0.10, 40, 1.5, 1.05)))
    r.set_codes = SetCodes(catalog, path=Path("/nonexistent"))     # the fixture catalog's codes
    img = tmp_path / "card.jpg"
    img.write_bytes(b"")
    return r.identify(img, key="t")


ENERGY = [L("Basic Energy", 0.05, 0.02), L("Basic + Energy", 0.05, 0.08), L("ENERGY", 0.6, 0.02),
          L("MEE EN", 0.05, 0.93), L("009 Illus. YOSHIROTTEN", 0.13, 0.932)]
NIDORAN = [L("BASIC", 0.02, 0.02), L("Nidoran +", 0.2, 0.04), L("HP 60", 0.8, 0.04),
           L("30C EN", 0.05, 0.955), L("087/128 •", 0.12, 0.956)]


# ---------------------------------------------------------------- parsing


def test_printed_code_with_number_on_a_separate_line():
    pc = parse_printed_code(ENERGY)
    assert (pc.code, pc.lang, pc.number, pc.total, pc.language) == ("MEE", "EN", "009", None, "English")


def test_printed_code_with_total_and_same_line_number():
    pc = parse_printed_code(NIDORAN)
    assert (pc.code, pc.number, pc.total) == ("30C", "087", "128")
    pc = parse_printed_code([L("PAL EN 012/193", 0.05, 0.95)])
    assert (pc.code, pc.number, pc.total) == ("PAL", "012", "193")


def test_no_code_in_ordinary_text():
    lines = [L("HP 60", 0.8, 0.9), L("weakness x 2 resistance", 0.1, 0.85), L("Illus. Taira Akitsu", 0.05, 0.92),
             L("©2026 Pokémon / Nintendo", 0.3, 0.97), L("123 EN", 0.1, 0.95)]      # digits only: not a code
    assert parse_printed_code(lines) is None
    assert parse_printed_code([L("MEE EN", 0.05, 0.4)]) is None                     # not in the bottom area


def test_set_code_lookup_case_and_language(catalog):
    sc = SetCodes(catalog, path=Path("/nonexistent"))
    assert {e["set"] for e in sc.lookup("30C", "English")} == {SETS[2][0], SETS[3][0]}
    assert [e["set"] for e in sc.lookup("mee", "English")] == [SETS[1][0]]          # OCR case error tolerated
    assert sc.lookup("MEE", "Japanese") == []                                       # printed language must agree
    assert sc.lookup("ZZZ", "English") == []


# ---------------------------------------------------------------- names


def test_unread_symbol_fills_only_the_candidates_own_gender_or_energy_type():
    assert name_similarity("Nidoran +", "Nidoran F") == name_similarity("Nidoran +", "Nidoran M") >= 0.86
    assert name_similarity("Nidoran +", "Pikachu") < 0.5
    assert name_similarity("Basic + Energy", "Basic Grass Energy - 009 (30th Celebration)") >= 0.86
    assert name_similarity("Basic + Energy", "R Energy") == 0.0
    assert name_similarity("Mew +", "Mewtwo") < 0.86          # never a free letter for any name


def test_real_gender_symbol_and_gender_letter_mismatch():
    assert name_similarity("Nidoran ♀", "Nidoran F") == 1.0
    assert name_similarity("Nidoran ♀", "Nidoran M") < 0.86
    assert name_similarity("Nidoran F", "Nidoran M") < 0.86


def test_basic_energy_line_keeps_its_type_word():
    assert "Basic + Energy" in reading_from_ocr(ENERGY).names


# ---------------------------------------------------------------- recognition


def test_energy_identified_from_set_code_and_number_without_total(catalog, tmp_path):
    """Code + number + Basic Energy title + the Energy symbol on the card (classified grass)."""
    r = recognise(catalog, ENERGY, tmp_path)
    assert r.status == "matched" and r.product.product_id == 109, (r.evidence, [c.summary()["name"] for c in r.candidates])
    assert any("printed MEE EN 009" in e for c in r.candidates for e in c.evidence)
    assert any("classified grass" in e for e in r.evidence)


def test_energy_symbol_not_established_keeps_review(catalog, tmp_path):
    """An unreadable title symbol is never filled from the collector number alone."""
    r = recognise(catalog, ENERGY, tmp_path, energy=None)
    assert r.status != "matched" and r.product is None, r.evidence


def test_energy_symbol_conflicting_with_the_number_keeps_review(catalog, tmp_path):
    r = recognise(catalog, ENERGY, tmp_path, energy="water")       # 009 is Grass in MEE
    assert r.status != "matched" and r.product is None, r.evidence
    c = next(c for c in r.candidates if c.product.product_id == 109)
    assert c.name_score < 0.86 and any("is water, candidate is grass" in e for e in c.evidence)


def test_energy_classifier_unavailable_keeps_review(catalog, tmp_path):
    class Off:
        available = False
    r = recognise(catalog, ENERGY, tmp_path, energy=Off())
    assert r.status != "matched"
    assert any("Energy symbol check unavailable" in e for e in r.evidence)


def test_nidoran_female_from_code_number_and_symbol(catalog, tmp_path):
    r = recognise(catalog, NIDORAN, tmp_path)
    assert r.status == "matched" and r.product.product_id == 201, r.evidence
    decoy = next(c for c in r.candidates if c.product.product_id == 501)          # same number, other set
    assert "code_mismatch" in decoy.kinds


def test_plus_is_decided_by_the_number_not_translated(catalog, tmp_path):
    lines = [L("Nidoran +", 0.2, 0.04), L("30C EN", 0.05, 0.955), L("088/128", 0.12, 0.956)]
    r = recognise(catalog, lines, tmp_path)
    assert r.status == "matched" and r.product.product_id == 202                   # Nidoran M


def test_without_the_code_the_same_number_in_two_sets_is_not_guessed(catalog, tmp_path):
    lines = [L("Nidoran +", 0.2, 0.04), L("087/128", 0.12, 0.956)]
    r = recognise(catalog, lines, tmp_path)
    assert r.status != "matched" or r.product is None


def test_leading_zeros_and_same_line_number(catalog, tmp_path):
    lines = [L("Basic + Energy", 0.05, 0.08), L("MEE EN 9", 0.05, 0.93)]
    r = recognise(catalog, lines, tmp_path)
    assert r.status == "matched" and r.product.product_id == 109


def test_unknown_code_changes_nothing(catalog, tmp_path):
    lines = [L("Basic + Energy", 0.05, 0.08), L("QQQ EN", 0.05, 0.93), L("009", 0.13, 0.932)]
    r = recognise(catalog, lines, tmp_path)
    assert r.status != "matched"


# ---------------------------------------------------------------- joined codes ("30CEN")


def test_joined_code_and_language_are_split_only_for_three_character_codes():
    pc = parse_printed_code([L("J 30CEN 087/128 •", 0.05, 0.95)])
    assert (pc.code, pc.lang, pc.number, pc.total, pc.joined) == ("30C", "EN", "087", "128", True)
    for words in ("OPEN 10", "DEEN 5", "SVEN 12", "30CEN"):       # words, 2-character codes, no number
        assert parse_printed_code([L(words, 0.05, 0.95)]) is None


def test_joined_code_identifies_through_the_same_validation(catalog, tmp_path):
    lines = [L("Nidoran +", 0.2, 0.04), L("J 30CEN 087/128 •", 0.05, 0.955)]
    r = recognise(catalog, lines, tmp_path)
    assert r.status == "matched" and r.product.product_id == 201
    assert any("read as one word" in e for c in r.candidates for e in c.evidence)


def test_joined_unknown_code_is_ignored(catalog, tmp_path):
    lines = [L("Basic + Energy", 0.05, 0.08), L("QQQEN 009", 0.05, 0.93)]
    r = recognise(catalog, lines, tmp_path)
    assert r.status != "matched"
