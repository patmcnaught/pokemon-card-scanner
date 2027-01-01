"""
Multi-stage local card recognizer (milestone 3). No paid inference.

  A preprocessing   high-resolution deskewed card crop (recognition derivative only)
  B OCR             full image, then region passes (bottom strip, corners, title band)
                    with preprocessing variants; OCR confusion handling in numbers
  C candidates      number + printed total (+ language); one-digit corrections;
                    name (+ HP) when no number is readable
  D visual          Apple Vision feature print + SIFT inliers against catalog images
  E LLM selection   qwen4 chooses among listed candidates or answers UNKNOWN
  F decision        explicit evidence gates with calibrated thresholds; every
                    decision records its evidence

Decision levels (see IdResult): base identity, exact product, printing.
An exact product is accepted only with independent support:
  - number + total + name agree and no other candidate shares them, and the
    visual check does not contradict; or
  - several candidates share number + name, and visual separates them clearly
    (feature-print margin AND SIFT ratio), or visual and the LLM agree; or
  - the number was not read / was corrected, and visual clearly confirms one
    candidate that also matches the name (and HP when read).
Otherwise the card goes to review with its base identity and ranked candidates.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from app.services.catalog_index import CatalogIndex, Product, norm_number_part, split_number
from app.services.collection_profile import CollectionProfile
from app.services.stamps import has_known_logo, is_anniversary
from app.services.identify_pipeline import (
    NAME_OK, NUM_RE, IdResult, Candidate, Reading, reading_from_ocr, reading_from_ocr_japanese,
    name_similarity, _one_off, LOW_VALUE_USD, GENERIC_NAMES, SYMBOL_MATCH_SCORE, basic_energy_title,
)
from app.services.catalog_index import norm_name
from app.services.energy_symbol import energy_type_of

# A Basic Energy candidate whose type the title could not show (unreadable symbol) but the
# card image establishes: same weight as an unreadable gender or type symbol filled from the
# candidate's own name (identify_pipeline.SYMBOL_MATCH_SCORE), above NAME_OK.
ENERGY_CORROBORATED = SYMBOL_MATCH_SCORE
ENERGY_UNSETTLED = NAME_OK - 0.06      # type not established: never enough to accept
ENERGY_CONFLICT = 0.30                 # title or image names another type


def fuzzy_name_score(read_norm: str, catalog_norm: str) -> float:
    """Similarity of an OCR name to the closest catalog name, without inflation. A catalog name
    that only adds words around the read one ("energy" -> "renergy", "raichu" -> "darkraichu")
    is a different card, not a misread."""
    import difflib
    from app.services.identify_pipeline import NAME_SUFFIXES
    if not read_norm or not catalog_norm:
        return 0.0
    ratio = difflib.SequenceMatcher(None, read_norm, catalog_norm).ratio()
    if read_norm == catalog_norm:
        return 1.0
    if catalog_norm.endswith(read_norm):
        return 0.5        # the catalog name adds a word in front: R Energy, Dark Raichu
    if catalog_norm.startswith(read_norm):
        for suf in NAME_SUFFIXES:
            base = catalog_norm[:-len(suf)] if catalog_norm.endswith(suf) else None
            if base and read_norm.startswith(base) and suf.startswith(read_norm[len(base):]):
                return ratio      # read stops inside a mechanic suffix: "Mewtwoe" for Mewtwo ex
        return 0.5        # other letters added: Unown -> Unown W is another card
    return ratio


SUPPORT_RANK = {"printed set code and number": 3, "collector number": 2, "corrected collector number": 1}


def candidate_order(c) -> tuple:
    """Candidates that pass the name check on number evidence first, then by how they were found
    (printed set code and number, number, corrected number, name only), then name score. A
    name-only candidate never outranks one supported by the printed set code and number."""
    kinds = getattr(c, "kinds", set())
    passes = c.name_score >= NAME_OK and bool(kinds & {"number", "corrected"})
    return (not passes, -SUPPORT_RANK.get(c.support(), 0), -c.name_score)

VERSION = "recognizer-v1"
NOT_FEEDABLE = re.compile(os.getenv("REC_NOT_FEEDABLE", r"(?i)jumbo"))
# Owner-confirmed collection exclusions (e.g. World Championship Deck) live in the
# collection profile (app/services/collection_profile.py). Pairing a back image never
# implies anything about the back's design.
# Variants distinguished mainly by a small stamp: visual alone may not choose them.
STAMPED = re.compile(r"(?i)league|championship|prize pack|battle academy|prerelease|staff|pokemon center|"
                     r"stamp|trick or trade|holiday calendar|\(pokemon together\)|deck exclusive|"
                     r"blister exclusive|miscellaneous cards|classic collection")
# Anniversary reprints that reuse the original artwork AND collector number (only a small
# anniversary stamp differs): model and visual agreement cannot separate them from the original.
# Added after the test5 error (ME 30th Celebration Classic Collection Dark Tyranitar 19/109
# accepted as EX Team Rocket Returns 19/109); replay removed 2 errors for 8 correct on ~3,400 cards.
ART_REPRINT = re.compile(r"(?i)classic collection")

# Number tokens with OCR confusions: O->0, I/l/|->1, S->5, B->8, Z->2
_CONF = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "I": "1", "l": "1", "|": "1", "i": "1",
                       "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2"})
_LOOSE_NUM = re.compile(r"(?<![A-Za-z0-9])([0-9OoDQIl|iSsBZz]{1,3})\s*[/⁄∕]\s*([0-9OoDQIl|iSsBZz]{2,3})(?![0-9])")


@dataclass
class Thresholds:
    """Visual/decision thresholds. Defaults = calibration of 2026-12-28 on the 409-card
    calibration split (0 wrong auto matches): scripts/benchmark_v2.py calibrate."""
    fp_max: float = float(os.getenv("REC_FP_MAX", "0.75"))        # feature-print distance supporting a match
    fp_margin: float = float(os.getenv("REC_FP_MARGIN", "0.03"))   # gap to the runner-up
    sift_min: int = int(os.getenv("REC_SIFT_MIN", "15"))
    sift_ratio: float = float(os.getenv("REC_SIFT_RATIO", "2.0"))   # best / second inliers
    fp_contradict: float = float(os.getenv("REC_FP_CONTRADICT", "1.05"))  # worse than this contradicts OCR
    # "Strong" visual: allowed to decide a name-only pool without the model. 0 disables.
    # Confirming a single candidate (Japanese number path, corrected number) needs
    # stronger absolute evidence than separating several candidates.
    # Calibrated on the calibration split (0 wrong, 306 correct) and constrained to reject the
    # test2 Will's Xatu error (featureprint 0.733, SIFT 42).
    confirm_fp_max: float = float(os.getenv("REC_CONFIRM_FP_MAX", "0.70"))
    confirm_sift_min: int = int(os.getenv("REC_CONFIRM_SIFT_MIN", "150"))
    strong_fp_margin: float = float(os.getenv("REC_STRONG_FP_MARGIN", "0"))
    strong_sift_ratio: float = float(os.getenv("REC_STRONG_SIFT_RATIO", "0"))
    # A product worth at least this much (max printing market price) is not accepted from a
    # name-only pool (collector number not read): a person confirms it. 0 disables.
    # Added after the test5 error (WoTC promo Pikachu $496 accepted as the World Collection
    # promo $310 by visual + model agreement); replay cost about 1% coverage, 0 other errors.
    name_only_max_usd: float = float(os.getenv("REC_NAME_ONLY_MAX_USD", "50"))
    # Milestone 11 visual-only path (number and name not read). Chosen on the development and
    # calibration splits only (held-out test6 measured once): see IDENTIFICATION_ACCURACY.md.
    visual_only: bool = os.getenv("REC_VISUAL_ONLY", "1") == "1"
    vo_fp_max: float = float(os.getenv("REC_VO_FP_MAX", "0.70"))   # = confirm_fp_max (calibrated 2026-12-28)
    vo_sift_min: int = int(os.getenv("REC_VO_SIFT_MIN", "150"))
    vo_fp_margin: float = float(os.getenv("REC_VO_FP_MARGIN", "0.08"))
    vo_sift_ratio: float = float(os.getenv("REC_VO_SIFT_RATIO", "3.0"))
    # Anniversary logo (app/services/stamps.py): at or above stamp_present the logo is on the
    # card; at or below stamp_absent it was not found. Calibrated on physical test 3 with
    # leave-one-template-out (stamped fronts >= 0.70, backs <= 0.37, originals <= 0.46).
    stamp_present: float = float(os.getenv("STAMP_PRESENT", "0.65"))
    stamp_absent: float = float(os.getenv("STAMP_ABSENT", "0.50"))


MODES = ("fast", "balanced", "thorough", "unattended")
MODE_HELP = {
    "fast": "OCR, catalog, visual matching and qwen4; no second-model escalation",
    "balanced": "fast + selective qwen3-vl:32b escalation (recommended)",
    "thorough": "balanced + a second pass on unresolved cards: every OCR region at higher "
                "resolution, title band, Japanese pass, twice the visual candidates",
    "unattended": "balanced first pass for every card; unresolved cards then get the thorough pass as a "
                  "separate, lower-priority job after the batch's first passes (for scan-and-walk-away)",
}


@dataclass
class Config:
    region_ocr: bool = True
    visual: bool = True
    llm_select: bool = True
    max_visual_candidates: int = 16
    always_llm: bool = False          # calibration: ask the model for every multi-candidate pool
    thresholds: Thresholds = field(default_factory=Thresholds)


def confusion_numbers(text: str) -> list[str]:
    out = []
    for m in _LOOSE_NUM.finditer(text):
        a, b = m.group(1).translate(_CONF), m.group(2).translate(_CONF)
        if a.isdigit() and b.isdigit():
            out.append(f"{a}/{b}")
    return out


class Recognizer:
    def __init__(self, catalog: CatalogIndex, ocr=None, visual=None, llm=None,
                 derivatives_dir: Optional[Path] = None, config: Optional[Config] = None, escalate=None,
                 profile: Optional[CollectionProfile] = None, stamps=None, energy=None):
        """llm: fast local model (reader + first chooser). escalate: optional slower, more
        reliable chooser asked only when the first chooser's answer is not accepted."""
        self.catalog, self.ocr, self.visual, self.llm = catalog, ocr, visual, llm
        self.escalate = escalate
        self.dir = Path(derivatives_dir) if derivatives_dir else Path(os.getenv("TMPDIR", "/tmp")) / "rec"
        self.cfg = config or Config()
        # Shared object: a settings change applies to the next card without a restart.
        self.profile = profile if profile is not None else CollectionProfile()
        # Anniversary logo detector (deterministic); False disables it, None uses the default.
        if stamps is None:
            from app.services.stamps import default_detector
            stamps = default_detector()
        self.stamps = stamps or None
        if energy is None:
            from app.services.energy_symbol import default_classifier
            energy = default_classifier()
        self.energy = energy or None
        self.stats = {"ocr_passes": 0, "visual_calls": 0, "llm_calls": 0, "escalations": 0,
                      "cards": 0, "seconds_total": 0.0, "second_passes": 0, "second_pass_resolved": 0}
        self.mode = os.getenv("PROCESSING_MODE", "balanced")
        from app.services.set_codes import SetCodes
        self.set_codes = SetCodes(catalog)

    # ---------------------------------------------------------------- A
    def card_crop(self, path: Path, key: str, dpi=None) -> Path:
        """Recognition derivative (may be aggressive: perspective-corrected, thin border trimmed).
        Cached per key; identify() creates it first with the scan DPI when one is known."""
        from app.services.card_visual import crop_card
        out = self.dir / key / "rec_card.jpg"
        if out.exists():
            return out
        img = cv2.imread(str(path))
        if img is None:
            return path
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        ys, xs = np.where(g < 236)
        if len(xs) > 100 and (ys.min() > 2 or xs.min() > 2) and float(np.mean(g[:5])) > 230:
            img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        card = crop_card(img, dpi)
        scale = 1400 / max(1, card.shape[0])
        if scale > 1.05:
            card = cv2.resize(card, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), card, [cv2.IMWRITE_JPEG_QUALITY, 95])
        return out

    def _region(self, card_path: Path, key: str, name: str, box, variant: str, scale: float = 2.0) -> Optional[Path]:
        img = cv2.imread(str(card_path))
        if img is None:
            return None
        h, w = img.shape[:2]
        y0, y1, x0, x1 = box
        crop = img[int(h * y0):int(h * y1), int(w * x0):int(w * x1)]
        if crop.size == 0:
            return None
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        if variant == "clahe":
            g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            crop = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(g)
        elif variant == "sharp":
            blur = cv2.GaussianBlur(crop, (0, 0), 2)
            crop = cv2.addWeighted(crop, 1.8, blur, -0.8, 0)
        elif variant == "invert":   # light text on dark full-art borders
            crop = 255 - cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        elif variant == "otsu":
            g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            crop = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
        out = self.dir / key / f"{name}_{variant}.png"
        cv2.imwrite(str(out), crop)
        return out

    # ---------------------------------------------------------------- B
    def _ocr(self, path, languages=("en-US",)):
        self.stats["ocr_passes"] += 1
        return self.ocr(path, languages=languages)

    def read(self, path: Path, key: str, res: IdResult) -> list[Reading]:
        readings: list[Reading] = []
        lines = self._ocr(path)
        rd = reading_from_ocr(lines)
        if not rd.number:
            for l in lines:
                c = confusion_numbers(l.text)
                if c:
                    rd.number = c[0]
                    res.evidence.append(f"number {c[0]} read with OCR confusion correction")
                    break
        readings.append(rd)
        if rd.printed:
            res.evidence.append(f"printed set code {rd.printed.describe()}")
        if self.cfg.region_ocr and not rd.number and not (rd.printed and rd.printed.number):
            # Collect every number reading from several crops/variants; the one that
            # yields a name-matching catalog card is used (a first hit can be noise).
            alts: list[str] = []
            codes: list = []
            img = cv2.imread(str(path))
            if img is not None:   # full-width bottom strip of the original (milestone 2 method)
                h = img.shape[0]
                strip = cv2.resize(img[int(h * 0.84):], None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
                sp = self.dir / key / "orig_strip.png"
                sp.parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(sp), strip)
                lines = self._ocr(sp)
                alts += self._numbers_in(lines)
                codes.append(self._region_code(lines))
            card = self.card_crop(path, key)
            regions = {"bottom": (0.86, 1.0, 0.0, 1.0), "bottom_right": (0.84, 1.0, 0.5, 1.0),
                       "bottom_left": (0.84, 1.0, 0.0, 0.55)}
            for rname, box in regions.items():
                for variant in ("clahe", "sharp", "invert"):
                    rp = self._region(card, key, rname, box, variant)
                    if rp:
                        lines = self._ocr(rp)
                        alts += self._numbers_in(lines)
                        codes.append(self._region_code(lines))
            self._adopt_region_code(rd, codes, res)
            alts = list(dict.fromkeys(alts))
            if alts:
                rd.number = alts[0]
                rd.alt_numbers = alts[1:]
                res.evidence.append(f"region OCR numbers: {', '.join(alts[:5])}")
        if self.cfg.region_ocr and not rd.names:
            card = self.card_crop(path, key)
            rp = self._region(card, key, "title", (0.0, 0.14, 0.0, 0.8), "sharp")
            if rp:
                rd.names = reading_from_ocr(self._ocr(rp)).names or rd.names
        return readings

    @staticmethod
    def _region_code(lines):
        """Printed set code + number in a region crop (the crop is the bottom strip: the code may
        sit anywhere in it). Box dropped: it is in crop coordinates."""
        from app.services.set_codes import parse_printed_code
        pc = parse_printed_code(lines, min_y=0.0)
        if pc is None or not pc.number:
            return None
        pc.box = None
        return pc

    @staticmethod
    def _adopt_region_code(rd: Reading, codes: list, res: IdResult) -> None:
        """Use a printed set code read in region crops when the full-card OCR missed it, and
        only when every crop that read one agrees (code, language, number)."""
        got = [c for c in codes if c is not None]
        if not got or (rd.printed and rd.printed.number):
            return
        keys = {(c.code.upper(), c.lang, c.number, c.total) for c in got}
        if len(keys) > 1:
            res.evidence.append("region OCR read conflicting printed set codes: "
                                + ", ".join(sorted(c.describe() for c in got)[:4]))
            return
        rd.printed = got[0]
        res.evidence.append(f"printed set code {got[0].describe()} read in {len(got)} region crop(s)")

    def _numbers(self, path: Path) -> list[str]:
        return self._numbers_in(self._ocr(path))

    @staticmethod
    def _numbers_in(lines) -> list[str]:
        out = []
        for l in lines:
            for m in NUM_RE.finditer(l.text.upper()):
                out.append(f"{m.group(1)}/{m.group(2)}")
            out += confusion_numbers(l.text)
        return out

    def read_japanese(self, path: Path, base: Reading) -> Optional[Reading]:
        from app.services.ocr import has_japanese
        jl = self._ocr(path, languages=("ja-JP", "en-US"))
        if not has_japanese([l for l in jl if l.y < 0.25]):
            return None
        rd = reading_from_ocr_japanese(jl)
        rd.number = rd.number or base.number
        return rd

    # ---------------------------------------------------------------- C
    @staticmethod
    def _name_score(rd: Reading, p: Product) -> tuple[float, Optional[str]]:
        """Name score of product p for reading rd, and a note for the evidence. For a Basic
        Energy product read with the Basic Energy title structure, the type must be established:
        by a type word in the title, or (symbol unreadable or missing) by the Energy symbol on
        the card image. The collector number alone never supplies the type."""
        s = max([name_similarity(n, p.name) for n in rd.names] or [0.0])
        et = getattr(rd, "energy_title", None)
        ptype = energy_type_of(p.name, p.card_type) if et else None
        if not ptype:
            return s, None
        if et.get("conflict"):
            return min(s, ENERGY_CONFLICT), "the title shows two different Energy types"
        if et.get("type"):
            if et["type"] != ptype:
                return min(s, ENERGY_CONFLICT), f"title reads {et['type']}, candidate is {ptype} Energy"
            return s, None
        ev = getattr(rd, "energy_visual", None)
        shown = f"title '{et.get('line')}': Energy type symbol unreadable"
        if ev is not None and getattr(ev, "type", None) == ptype:
            return max(min(s, ENERGY_UNSETTLED), ENERGY_CORROBORATED), \
                f"{shown}; Energy symbol on the card classified {ptype} (glyph {ev.score:.2f})"
        if ev is not None and getattr(ev, "type", None):
            return min(s, ENERGY_CONFLICT), f"{shown}; Energy symbol on the card is {ev.type}, candidate is {ptype}"
        return min(s, ENERGY_UNSETTLED), f"{shown}; type not established from the card image"

    def candidates(self, readings: list[Reading], excluded_out: Optional[list] = None) -> list[Candidate]:
        """excluded_out: receives (product, label, kind, name_score) for every product the
        collection profile removed, so the decision can tell when an exclusion is what
        made a candidate unique."""
        by_id: dict[int, Candidate] = {}

        def excluded(p: Product) -> bool:
            return bool(NOT_FEEDABLE.search(p.set_name))

        def profile_excluded(p: Product, score: float, kind: str) -> bool:
            label = self.profile.excluded_by(p.set_name, p.name)
            if label and excluded_out is not None:
                excluded_out.append((p, label, kind, score))
            return bool(label)

        def add(p: Product, score: float, ev: str, kind: str):
            if excluded(p) or profile_excluded(p, score, kind):   # oversized; owner-excluded products
                return
            c = by_id.setdefault(p.product_id, Candidate(p, 0.0))
            c.name_score = max(c.name_score, score)
            c.evidence.append(ev)
            setattr(c, "kinds", getattr(c, "kinds", set()) | {kind})

        expanded = []
        for rd in readings:
            expanded.append(rd)
            alts = list(getattr(rd, "alt_numbers", [])[:6])
            if rd.number and re.fullmatch(r"\d{1,3}/\d{3}", rd.number):
                a, b = rd.number.split("/")
                alts.append(f"{a}/{b[:2]}")      # set symbol read as an extra digit: "82/830" -> "82/83"
            for alt in alts:
                expanded.append(Reading(rd.source, alt, rd.names, rd.japanese))
        for rd in expanded:
            left, total = split_number(rd.number)
            lang = "Japanese" if rd.japanese else None
            exact = self.catalog.by_number(left, total, lang) if left else []
            if not exact and left and total and lang:
                exact = self.catalog.by_number(left, total)
            if left and total:
                # catalog entries listed without a printed total (e.g. "60" for 60/147) also match
                seen = {p.product_id for p in exact}
                exact += [p for p in self.catalog.by_number(left, None, lang)
                          if p.number_total is None and p.product_id not in seen]
            exact = [p for p in exact if not excluded(p)]
            if not rd.japanese:
                # Latin-script reading: a Japanese printing would show Japanese text.
                exact = [p for p in exact if p.language != "Japanese"]
            kept = []
            for p in exact:
                s, note = self._name_score(rd, p)
                if rd.japanese and p.language == "Japanese" and rd.source == "ocr":
                    s = max(s, 0.5)
                if profile_excluded(p, s, "number"):
                    continue
                kept.append(p)
                add(p, s, f"{rd.source}: number {rd.number} matches; name score {s:.2f}" + (f" ({note})" if note else ""), "number")
                if rd.japanese:
                    setattr(by_id[p.product_id], "japanese_read", True)
            exact = kept
            if left and total and not any(by_id[p.product_id].name_score >= NAME_OK for p in exact):
                for n in rd.names[:3]:
                    for p in self.catalog.by_name(n, lang):
                        if p.number_total == total and _one_off(p.number_left, left):
                            sc, note = self._name_score(Reading(rd.source, rd.number, [n], rd.japanese,
                                                                energy_title=rd.energy_title,
                                                                energy_visual=rd.energy_visual), p)
                            add(p, sc, f"{rd.source}: number {rd.number} corrected to {p.number}"
                                       + (f" ({note})" if note else ""), "corrected")
            if not any("number" in getattr(c, "kinds", ()) and c.name_score >= NAME_OK for c in by_id.values()):
                for n in rd.names[:3]:
                    key = norm_name(n)
                    if len(n) < 3 or key in GENERIC_NAMES:
                        # "Energy", "Trainer": a word printed on thousands of cards retrieves
                        # nothing (it retrieved R Energy at 0.86 for two Basic Energy cards)
                        continue
                    names = self.catalog.close_names(n) or []
                    for nn in names[:2]:
                        fuzzy = fuzzy_name_score(key, nn)
                        for p in self.catalog.by_name_norm(nn, lang, limit=80):
                            if not rd.japanese and p.language == "Japanese":
                                continue
                            sc, note = max(name_similarity(n, p.name), fuzzy), None
                            if rd.energy_title and energy_type_of(p.name, p.card_type):
                                sc, note = self._name_score(rd, p)      # same Energy type rules
                            add(p, sc, f"{rd.source}: name '{n}' (catalog '{nn}') only; name score {sc:.2f}"
                                       + (f" ({note})" if note else ""), "name")
        self._set_code_candidates(readings, add, by_id)
        return sorted(by_id.values(), key=candidate_order)

    def _set_code_candidates(self, readings, add, by_id) -> None:
        """Printed set code + language + collector number (with or without a printed total).
        Adds the matching products of the code's catalog sets, and when such a product is
        among the number matches, number matches from other sets lose their number status
        (they stay visible as candidates)."""
        for rd in readings:
            pc = getattr(rd, "printed", None)
            if not pc:
                continue
            entries = self.set_codes.lookup(pc.code, pc.language)
            if pc.joined:
                # "30CEN": only a code that is known exactly (case-sensitive) for this language
                entries = [e for e in self.set_codes.codes.get(pc.code, []) if e.get("language") == pc.language]
                if self.set_codes.codes.get(pc.code + pc.lang):
                    entries = []      # the whole token is itself a code: ambiguous, not used
            sets = [e["set"] for e in entries]
            if not sets:
                continue
            if pc.number:
                left, total = norm_number_part(pc.number), norm_number_part(pc.total) if pc.total else None
                for p in self.catalog.by_set_number(sets, left, total):
                    if not rd.japanese and p.language == "Japanese":
                        continue
                    s, note = self._name_score(rd, p)
                    add(p, s, f"{rd.source}: printed {pc.describe()} matches {p.set_name} #{p.number}; "
                              f"name score {s:.2f}" + (f" ({note})" if note else ""), "number")
            in_code = [c for c in by_id.values() if "number" in getattr(c, "kinds", ()) and c.product.set_name in sets]
            if in_code:
                for c in by_id.values():
                    if "number" not in getattr(c, "kinds", ()):
                        continue
                    if c.product.set_name in sets:
                        c.evidence.append(f"printed set code {pc.code} {pc.lang} belongs to {c.product.set_name}")
                    else:
                        c.kinds = (c.kinds - {"number"}) | {"code_mismatch"}
                        c.evidence.append(f"number matches but printed set code {pc.code} is another set")

    # ---------------------------------------------------------------- D
    def visual_scores(self, path: Path, cands: list[Candidate]) -> None:
        if not (self.cfg.visual and self.visual and cands):
            return
        pool = cands[: self.cfg.max_visual_candidates]
        self.stats["visual_calls"] += 1
        for c, s in zip(pool, self.visual.score(path, [c.product for c in pool])):
            c.visual_distance = s.featureprint
            setattr(c, "sift", s.sift)

    # ---------------------------------------------------------------- E
    def llm_choice(self, path: Path, key: str, pool: list[Candidate], chooser=None) -> Optional[Candidate]:
        chooser = chooser or self.llm
        if not (self.cfg.llm_select and chooser and hasattr(chooser, "choose") and len(pool) > 1):
            return None
        self.stats["llm_calls"] += 1
        card = self.card_crop(path, key)
        strip = self._region(card, key, "llm_bottom", (0.82, 1.0, 0.0, 1.0), "sharp")
        options = [f"{c.product.name} | {c.product.set_name} | #{c.product.number} | {c.product.rarity or ''} | "
                   f"{c.product.language}" for c in pool]
        try:
            idx, why = chooser.choose([card] + ([strip] if strip else []), options)
        except Exception:
            return None
        if idx is None:
            return None
        chosen = pool[idx]
        chosen.evidence.append(f"local vision model {getattr(chooser, 'model', '')} chose this candidate: {why[:120]}")
        return chosen

    # ---------------------------------------------------------------- F
    def identify(self, image_path: Path, key: str = "card", mode: Optional[str] = None, dpi=None) -> IdResult:
        """mode: fast | balanced | thorough (default: self.mode). The acceptance gate is the
        same in every mode; modes only change how much evidence is gathered. dpi: scan DPI from
        the manifest; with it the recognition crop is validated by physical card size and the
        visual matching uses that crop."""
        mode = mode or self.mode
        if mode not in MODES:
            raise ValueError(f"unknown processing mode {mode!r}")
        requested = mode
        if mode == "unattended":       # the deferred deep pass is scheduled by processing.identify
            mode = "balanced"
        t0 = time.monotonic()
        res = IdResult("unknown", version=VERSION)
        path = Path(image_path)
        vpath = self.card_crop(path, key, dpi) if dpi else path
        whole = None
        if self.stamps is not None and self.stamps.available:
            try:
                # the whole card (validated outline, no trim): a logo can touch the card border
                from app.services.card_visual import crop_card_checked
                whole, _ = crop_card_checked(cv2.imread(str(path)), dpi, trim=0.0)
                res.stamp = self.stamps.detect(whole)
                if res.stamp is not None:
                    res.evidence.append(res.stamp.describe())
            except Exception as e:
                res.evidence.append(f"anniversary logo check failed: {type(e).__name__}")
        readings = self.read(path, key, res) if self.ocr else []
        self._energy_visual(path, dpi, whole, readings, res)
        excl: list = []
        cands = self.candidates(readings, excl)
        decided = self._decide(vpath, key, cands, res, excl, mode)
        if not decided and self.llm and self.cfg.llm_select and not (res.signals or {}).get("numbered") \
                and not (res.signals or {}).get("named"):
            # Nothing usable from OCR: the local model reads name/number as another reader.
            try:
                self.stats["llm_calls"] += 1
                reply, _ = self.llm.read_card(self.card_crop(path, key))
                rd = Reading("llm", reply.number, [reply.name] if reply.name else [],
                             reply.language.value == "Japanese")
                readings.append(rd)
                res.evidence = [e for e in res.evidence if not e.startswith(("no ", "several", "candidates"))]
                excl = []
                cands = self.candidates(readings, excl)
                decided = self._decide(vpath, key, cands, res, excl, mode)
            except Exception as e:
                res.evidence.append(f"model reader failed: {type(e).__name__}")
        if not decided and self.ocr:
            jp = self.read_japanese(path, readings[0] if readings else Reading("ocr"))
            if jp:
                readings.append(jp)
                res.evidence = [e for e in res.evidence if not e.startswith(("no ", "several"))]
                excl = []
                cands = self.candidates(readings, excl)
                decided = self._decide(vpath, key, cands, res, excl, mode)
        if res.status != "matched" and mode == "thorough" and self.ocr:
            # The second pass only replaces the result when it is accepted; otherwise the
            # first pass's candidates and evidence (usually the better suggestions) are kept.
            import copy
            first = copy.deepcopy(res)
            self.stats["second_passes"] += 1
            if self._second_pass(vpath, key, readings, res):
                self.stats["second_pass_resolved"] += 1
            else:
                res = first
                res.evidence.append("thorough second pass: no additional evidence accepted")
        first = readings[0] if readings else None
        regions = {"number": getattr(first, "number_box", None),
                   "set_code": getattr(getattr(first, "printed", None), "box", None),
                   "stamp": getattr(getattr(res, "stamp", None), "box", None)}
        res.signals = {**(res.signals or {}), "mode": requested, "regions": {k: v for k, v in regions.items() if v}}
        self.stats["cards"] += 1
        res.readers = [r.source for r in readings] + (["visual"] if self.stats["visual_calls"] else [])
        res.seconds = round(time.monotonic() - t0, 3)
        self.stats["seconds_total"] += res.seconds
        return res

    def _energy_visual(self, path: Path, dpi, whole, readings: list[Reading], res: IdResult) -> None:
        """Only for a card whose title has the Basic Energy structure with no readable type:
        classify the central Energy symbol (app/services/energy_symbol.py) once and attach it to
        those readings. Other cards are never classified."""
        need = [r for r in readings if r.energy_title and not r.energy_title.get("type")
                and not r.energy_title.get("conflict")]
        if not need or self.energy is None or not self.energy.available:
            if need and (self.energy is None or not self.energy.available):
                res.evidence.append("Energy symbol check unavailable (no reference glyphs)")
            return
        if whole is None:
            try:
                from app.services.card_visual import crop_card_checked
                whole, _ = crop_card_checked(cv2.imread(str(path)), dpi, trim=0.0)
            except Exception:
                whole = None      # unreadable image: the classifier reports no glyph
        try:
            ev = self.energy.classify(whole)
        except Exception as e:
            res.evidence.append(f"Energy symbol check failed: {type(e).__name__}")
            return
        res.evidence.append(ev.describe())
        res.energy = ev
        for r in need:
            r.energy_visual = ev

    def _second_pass(self, path: Path, key: str, readings: list[Reading], res: IdResult) -> bool:
        """Thorough mode, unresolved cards only: more OCR evidence and a wider visual pool,
        then the same gate. Returns True when the card is now matched."""
        extra = Reading("ocr2", japanese=any(r.japanese for r in readings))   # keep Japanese candidates
        card = self.card_crop(path, key)
        regions = {"bottom": (0.84, 1.0, 0.0, 1.0), "bottom_right": (0.82, 1.0, 0.45, 1.0),
                   "bottom_left": (0.82, 1.0, 0.0, 0.6), "lower_mid": (0.78, 0.92, 0.0, 1.0)}
        nums: list[str] = []
        codes: list = []
        for rname, box in regions.items():
            for variant in ("clahe", "sharp", "invert", "otsu", "plain"):
                rp = self._region(card, key, "x" + rname, box, variant, scale=3.0)
                if rp:
                    lines = self._ocr(rp)
                    nums += self._numbers_in(lines)
                    codes.append(self._region_code(lines))
        nums = list(dict.fromkeys(n for n in nums))
        had_code = any(r.printed and r.printed.number for r in readings)
        if not had_code:
            self._adopt_region_code(extra, codes, res)
        rp = self._region(card, key, "xtitle", (0.0, 0.14, 0.0, 0.85), "clahe", scale=3.0)
        if rp:
            tr = reading_from_ocr(self._ocr(rp))
            extra.names, extra.energy_title = tr.names, tr.energy_title
        first = next((r for r in readings if r.names), None)
        if extra.energy_title is None and first is not None and not extra.names:
            extra.energy_title, extra.energy_visual = first.energy_title, first.energy_visual
        if extra.energy_title is not None and extra.energy_visual is None:
            extra.energy_visual = getattr(res, "energy", None)
            if extra.energy_visual is None:
                self._energy_visual(path, None, None, [extra], res)
        known = {r.number for r in readings} | {a for r in readings for a in getattr(r, "alt_numbers", [])}
        new = [n for n in nums if n not in known]
        if nums:
            extra.number, extra.alt_numbers = nums[0], nums[1:]
        if not extra.names:
            extra.names = next((r.names for r in readings if r.names), [])
        if not new and not extra.names and not extra.printed:
            return False
        res.evidence.append(f"second pass: {len(new)} new number reading(s)"
                            + (f" ({', '.join(new[:4])})" if new else "") + "")
        excl: list = []
        cands = self.candidates(readings + [extra], excl)
        return self._decide(path, key, cands, res, excl, "thorough",
                            max_vis=2 * self.cfg.max_visual_candidates) and res.status == "matched"

    @staticmethod
    def gate(sig: dict, t: Thresholds) -> tuple[Optional[int], str]:
        win, how = Recognizer._gate(sig, t)
        stamp = sig.get("stamp")
        if win is not None and stamp is not None:
            fam = {int(k): v for k, v in sig.get("families", {}).items()}
            ann = set(sig.get("anniversary", []))
            members = [p for p in (sig.get("numbered", []) + sig.get("corrected", []) + sig.get("named", []) +
                                   sig.get("jp_numbered", [])) if fam.get(p, p) == win] or [win]
            win_ann = any(m in ann for m in members)
            win_logo = any(m in set(sig.get("known_logo", [])) for m in members)
            if stamp >= t.stamp_present and not win_ann:
                return None, (f"anniversary logo detected (score {stamp:.2f}) but the matched product is not an "
                              f"anniversary printing: check for a reprint")
            if stamp <= t.stamp_absent and win_logo:
                return None, (f"matched an anniversary printing but no anniversary logo was found (score "
                              f"{stamp:.2f}): check for the original printing")
        if win is not None and t.name_only_max_usd > 0 and not sig.get("numbered") and not sig.get("corrected") \
                and not sig.get("jp_numbered"):
            fam = {int(k): v for k, v in sig.get("families", {}).items()}
            members = [p for p in sig.get("named", []) if fam.get(p, p) == win] or [win]
            prices = {int(k): v for k, v in (sig.get("max_price") or {}).items()}
            if any((prices.get(m) or 0) >= t.name_only_max_usd for m in members):
                return None, (f"worth up to ${max(prices.get(m) or 0 for m in members):.0f} and identified by name "
                              f"only (collector number not read): confirm")
        return win, how

    @staticmethod
    def _gate(sig: dict, t: Thresholds) -> tuple[Optional[int], str]:
        """
        Pure acceptance decision from recorded signals (also used to replay
        threshold calibration). sig: numbered/corrected/named lists of product
        ids (name matched), scores {id: (featureprint, sift)}, llm: id or None,
        families {id: representative} (edition/finish siblings), stamped [ids].
        Family members are collapsed first; a winning family with several
        members is returned as "family:" (printing to confirm).
        """
        fam = {int(k): v for k, v in sig.get("families", {}).items()}
        scores = {int(k): v for k, v in sig.get("scores", {}).items()}
        stamped = set(sig.get("stamped", []))
        llm = sig.get("llm")

        def collapse(ids):
            reps, members = [], {}
            for p in ids:
                r = fam.get(p, p)
                if r not in members:
                    reps.append(r)
                members.setdefault(r, []).append(p)
            sc = {}
            for r, ms in members.items():
                vals = [scores[m] for m in ms if m in scores and scores[m][0] is not None]
                if vals:
                    sc[r] = (min(v[0] for v in vals), max((v[1] or 0) for v in vals))
            return reps, members, sc

        numbered, corrected, named = sig["numbered"], sig["corrected"], sig["named"]
        jp = sig.get("jp_numbered", [])
        if not (numbered or corrected or named) and jp:
            v = Recognizer.visual_pick(jp, scores, t)
            if v is not None and not Recognizer._confirmed(v, scores, t):
                v = None
            if v is not None:
                return v, "Japanese card: number + total + language agree and visual confirms (name not machine-readable)"
            return None, "Japanese card: number matches but visual does not confirm one candidate"
        pool_raw = numbered or corrected or named
        if not pool_raw:
            vo = sig.get("visual_only") or []
            if vo and t.visual_only:
                return Recognizer._visual_only(sig, vo, scores, stamped, fam, t)
            return None, "no candidate with matching number and name"
        reps, members, sc = collapse(pool_raw)
        llm_rep = fam.get(llm, llm) if llm is not None else None
        tag = lambda r: ("family:" if len(members[r]) > 1 else "")

        if numbered and len(reps) == 1:
            r = reps[0]
            fp = sc.get(r, (None, None))[0]
            if fp is not None and fp > t.fp_contradict:
                return None, f"visual check contradicts OCR match (distance {fp:.2f})"
            if sig.get("profile_excluded") and not Recognizer._supports(r, sc, t):
                # Removing owner-excluded products is not evidence for what remains.
                return None, "unique only after collection-profile exclusion and visual does not support it"
            if any(m in stamped for m in members[r]) and llm_rep != r and not Recognizer._confirmed(r, sc, t):
                # a lone stamped/promo candidate may only be there because the regular card is missing
                return None, "only candidate is a stamped variant: needs model agreement or strong visual"
            return r, tag(r) + "number + total + name agree; unique candidate"
        v = Recognizer.visual_pick(reps, sc, t)
        involves_stamp = any(m in stamped for r in reps for m in members[r])
        if v is not None and numbered and not involves_stamp:
            return v, tag(v) + "visual separates candidates sharing number and name"
        art_twin = bool(set(sig.get("art_reprint", [])) & set(pool_raw))
        stamp, ann = sig.get("stamp"), set(sig.get("anniversary", []))
        if art_twin and stamp is not None and stamp >= t.stamp_present:
            # Same artwork and number: the anniversary logo is the evidence that separates the
            # reprint. Accept only the single anniversary candidate, and only when visual
            # matching does not prefer an original printing.
            ann_reps = [r for r in reps if any(m in ann for m in members[r])]
            others = [r for r in reps if r not in ann_reps]
            if len(ann_reps) == 1 and others:
                r = ann_reps[0]
                fr = sc.get(r, (None, None))[0]
                fo = [sc[o][0] for o in others if o in sc and sc[o][0] is not None]
                if fr is not None and fr <= t.fp_contradict and (not fo or fr <= min(fo) + 0.05):
                    return r, tag(r) + (f"anniversary logo detected (score {stamp:.2f}); the only anniversary "
                                        f"printing among same-number candidates; visual agrees")
        if v is not None and llm_rep == v and not art_twin:
            return v, tag(v) + "visual and local vision model agree"
        if v is not None and corrected and not numbered and len(reps) == 1 and llm is None \
                and Recognizer._confirmed(v, sc, t):
            return v, tag(v) + "visual confirms the corrected-number candidate"
        if v is not None and named and not numbered and not involves_stamp and t.strong_fp_margin > 0 and \
                Recognizer.visual_pick(reps, sc, Thresholds(t.fp_max, t.strong_fp_margin, t.sift_min,
                                                            t.strong_sift_ratio, t.fp_contradict)) == v:
            return v, tag(v) + "name + strong visual match (calibrated margin)"
        votes = [fam.get(x, x) if x is not None else None for x in sig.get("llm_votes", [])]
        if len(votes) == 2 and votes[0] is not None and votes[0] == votes[1] and len(reps) > 1:
            # Two independent local models pick the same candidate AND it is top-ranked by both
            # visual engines (no margin needed). Calibration replay: +21 correct, 0 wrong.
            ranked = [r for r in reps if r in sc]
            if len(ranked) >= 2:
                top_fp = min(ranked, key=lambda r: sc[r][0])
                top_sift = max(ranked, key=lambda r: sc[r][1] or 0)
                if top_fp == top_sift == votes[0] and not art_twin:
                    return votes[0], tag(votes[0]) + "two local models and both visual engines agree"
        if art_twin:
            return None, "an anniversary reprint with the same artwork and number is among the candidates: check the stamp"
        if involves_stamp and v is not None:
            return None, "a stamped variant is among the candidates: visual alone is not enough"
        return None, "candidates not separated"

    @staticmethod
    def _supports(pid, scores: dict, t: Thresholds) -> bool:
        """Positive visual support (not just absence of contradiction)."""
        fp, sift = scores.get(pid, (None, None))
        return fp is not None and fp <= t.fp_max and (sift or 0) >= t.sift_min

    @staticmethod
    def _visual_only(sig: dict, vo: list, scores: dict, stamped: set, fam: dict, t: "Thresholds"):
        """Milestone 11: accept a card whose number and name were not read only on a strong visual
        match that is clearly separated from every other candidate, and never when a stamped,
        same-artwork reprint, anniversary or same-name candidate could be the card, nor above
        the name-only value limit."""
        none = "no candidate with matching number and name"
        v = Recognizer.visual_pick(vo, scores, t)
        if v is None:
            return None, none + "; visual does not separate one candidate"
        fp, sift = scores.get(v, (None, None))
        if fp is None or fp > t.vo_fp_max or (sift or 0) < t.vo_sift_min:
            return None, none + f"; visual match not strong enough (distance {fp}, {sift} inliers)"
        others = [(scores[p][0], scores[p][1] or 0) for p in vo if p != v and p in scores and scores[p][0] is not None]
        if others and (min(o[0] for o in others) - fp < t.vo_fp_margin or
                       (sift or 0) < t.vo_sift_ratio * max(o[1] for o in others)):
            return None, none + "; another candidate is visually close"
        risky = set(stamped) | set(sig.get("art_reprint", [])) | set(sig.get("anniversary", []))
        names = sig.get("vo_names") or {}
        if v in risky or any(p in risky for p in vo if names.get(p) and names.get(p) == names.get(v) and p != v):
            return None, none + "; a stamped, reprint or anniversary version is among the candidates"
        if any(names.get(p) == names.get(v) and fam.get(p, p) != fam.get(v, v) for p in vo if p != v and names.get(p)):
            return None, none + "; another printing of the same card is among the candidates"
        if (sig.get("max_price") or {}).get(str(v), (sig.get("max_price") or {}).get(v, 0)) >= t.name_only_max_usd > 0:
            return None, none + "; worth too much to accept on visual evidence alone"
        tag = "family:" if sum(1 for p in vo if fam.get(p, p) == fam.get(v, v)) > 1 else ""
        return v, (f"{tag}collector number and name not read; strong visual match (distance {fp:.2f}, "
                   f"{sift} inliers) clearly ahead of the other candidates")

    @staticmethod
    def _confirmed(pid, scores: dict, t: Thresholds) -> bool:
        fp, sift = scores.get(pid, (None, None))
        return fp is not None and fp <= t.confirm_fp_max and (sift or 0) >= t.confirm_sift_min

    @staticmethod
    def visual_pick(pool: list[int], scores: dict, t: Thresholds) -> Optional[int]:
        sc = [(pid, *scores[pid]) for pid in pool if pid in scores and scores[pid][0] is not None]
        if not sc:
            return None
        by_fp = sorted(sc, key=lambda x: x[1])
        by_sift = sorted(sc, key=lambda x: -(x[2] or 0))
        best = by_fp[0]
        if best[0] != by_sift[0][0] or best[1] > t.fp_max or (best[2] or 0) < t.sift_min:
            return None
        if len(sc) > 1:
            if by_fp[1][1] - best[1] < t.fp_margin or (best[2] or 0) / max(1, by_sift[1][2] or 0) < t.sift_ratio:
                return None
        return best[0]

    def _decide(self, path, key, cands: list[Candidate], res: IdResult, excluded: Optional[list] = None,
                mode: str = "balanced", max_vis: Optional[int] = None) -> bool:
        t = self.cfg.thresholds
        mv = max_vis or self.cfg.max_visual_candidates
        st = getattr(res, "stamp", None)
        if st is not None and st.present:
            # with the logo on the card, anniversary printings are not cut off the visual pool
            cands = sorted(cands, key=lambda c: (*candidate_order(c), not is_anniversary(c.product)))
        res.candidates = cands[:8]
        res.product = None
        excluded = excluded or []
        if not cands:
            res.status, res.needs = "unknown", ["product"]
            res.evidence.append("no catalog candidate")
            return False
        kinds = lambda c: getattr(c, "kinds", set())
        numbered = [c for c in cands if "number" in kinds(c) and c.name_score >= NAME_OK]
        corrected = [c for c in cands if "corrected" in kinds(c) and c.name_score >= NAME_OK]
        named = [c for c in cands if "name" in kinds(c) and c.name_score >= NAME_OK]
        pool = numbered or corrected or named
        jp_pool = [] if pool else [c for c in cands if "number" in kinds(c) and c.product.language == "Japanese"
                                   and getattr(c, "japanese_read", False)][: mv]
        by_id = {c.product.product_id: c for c in cands}
        sig = {"numbered": [c.product.product_id for c in numbered], "corrected": [c.product.product_id for c in corrected],
               "named": [c.product.product_id for c in named][: mv], "scores": {}, "llm": None,
               "jp_numbered": [c.product.product_id for c in jp_pool]}
        if jp_pool and not pool:
            res.base_identity = {"name": None, "number": jp_pool[0].product.number}
            self.visual_scores(path, jp_pool)
            sig["scores"] = {c.product.product_id: (c.visual_distance, getattr(c, "sift", None))
                             for c in jp_pool if c.visual_distance is not None}
        if pool:
            res.base_identity = {"name": pool[0].product.name.split(" - ")[0], "number": pool[0].product.number}
            self.visual_scores(path, pool)
            sig["scores"] = {c.product.product_id: (c.visual_distance, getattr(c, "sift", None))
                             for c in pool if c.visual_distance is not None}
            stamped_pool = any(STAMPED.search(c.product.set_name + " " + c.product.name) for c in pool)
            need_llm = len(pool) > 1 and (self.cfg.always_llm or stamped_pool or len(numbered) != 1 and
                                          (not numbered or self.visual_pick(sig["numbered"], sig["scores"], t) is None))
            if any(ART_REPRINT.search(c.product.set_name) for c in pool):
                # Model agreement cannot accept a same-artwork reprint pair (gate), so asking the
                # local models (and escalating) cannot change the outcome: skip them.
                need_llm = False
            if need_llm:
                c = self.llm_choice(path, key, pool[: mv])
                sig["llm"] = c.product.product_id if c else None
        if not pool and not jp_pool and self.cfg.visual and self.visual and t.visual_only:
            # milestone 11: neither the collector number nor the name was read. The candidates
            # still get visual scores; the gate may accept only a strong, separated visual match
            vis_pool = cands[: mv]
            self.visual_scores(path, vis_pool)
            sig["visual_only"] = [c.product.product_id for c in vis_pool]
            sig["scores"] = {c.product.product_id: (c.visual_distance, getattr(c, "sift", None))
                             for c in vis_pool if c.visual_distance is not None}
            sig["vo_names"] = {c.product.product_id: norm_name(c.product.name.split(" - ")[0]) for c in vis_pool}
        sig["families"] = self._families([c.product for c in (numbered or corrected or named)])
        sig["max_price"] = {c.product.product_id: round(self._max_price(c.product), 2)
                            for c in (pool or [c for c in cands[: mv] if c.product.product_id in sig.get("visual_only", [])])}
        sig["stamped"] = [c.product.product_id for c in cands if STAMPED.search(c.product.set_name + " " + c.product.name)]
        sig["art_reprint"] = [c.product.product_id for c in cands if ART_REPRINT.search(c.product.set_name)]
        st = getattr(res, "stamp", None)
        sig["stamp"] = st.score if st is not None else None
        sig["anniversary"] = [c.product.product_id for c in cands if is_anniversary(c.product)]
        sig["known_logo"] = [c.product.product_id for c in cands if has_known_logo(c.product)]
        pool_kind = "number" if numbered else "corrected" if corrected else "name"
        sig["profile_excluded"] = sorted({p.product_id for p, _, kind, sc in excluded
                                          if kind == pool_kind and sc >= NAME_OK})
        if sig["profile_excluded"]:
            labels = sorted({lab for p, lab, *_ in excluded if p.product_id in sig["profile_excluded"]})
            res.evidence.append(f"collection profile excluded {len(sig['profile_excluded'])} matching "
                                f"candidate(s): {', '.join(labels)}")
        res.signals = sig
        winner_id, how = self.gate(sig, t)
        if winner_id is None and self.escalate and mode != "fast" and pool and len(pool) > 1:
            # Second opinion from the slower, more reliable model; still needs visual agreement.
            self.stats["escalations"] += 1
            sig["escalated"] = True
            c = self.llm_choice(path, key, pool[: mv], chooser=self.escalate)
            first = sig.get("llm")
            sig["llm_votes"] = [first, c.product.product_id if c else None]
            if c is not None:
                sig["llm"] = c.product.product_id
                winner_id, how = self.gate(sig, t)
        if winner_id is None:
            res.status, res.needs = "review", ["product"]
            res.evidence.append(how + (": " + "; ".join(f"{c.product.set_name} #{c.product.number} ({c.product.language})"
                                                         for c in pool[:4]) if pool else ""))
            res.bulk_review = max((self._max_price(c.product) for c in pool), default=0) < LOW_VALUE_USD
            return False
        winner = by_id[winner_id]
        res.product = winner.product
        res.evidence += winner.evidence + [how.replace("family:", "")]
        res.status, res.needs = "matched", []
        if how.startswith("family:"):
            siblings = [c.product for c in cands if sig["families"].get(c.product.product_id) == winner_id]
            res.needs = ["printing"]
            res.signals["printing_options"] = [{"product_id": p.product_id, "set": p.set_name} for p in siblings]
            res.evidence.append("edition options: " + ", ".join(p.set_name for p in siblings))
            res.confidence = 1.0
            return True
        prints = {k: v.get("market") for k, v in winner.product.printings.items()}
        priced = {k: v for k, v in prints.items() if v is not None}
        if len(prints) == 1:
            res.printing = res.price_printing = next(iter(prints))
        else:
            # Several printings, or none listed: the finish is not established. (Before
            # 2026-12-28 an unpriced or printing-less product fell through with needs=[]
            # and looked fully resolved: 13 such matches in test3.)
            res.price_printing = min(priced, key=priced.get) if priced else None
            res.needs = ["finish"]
            res.evidence.append("printing not determined from the image; confirm finish before listing"
                                if prints else "catalog lists no printing for this product; confirm finish")
        res.confidence = 1.0
        return True

    EDITION = re.compile(r"\s*\((shadowless|1st edition|unlimited)\)\s*$", re.IGNORECASE)
    FINISH = re.compile(r"\((mirror holofoil|reverse holo(foil)?|cracked ice holo|cosmos holo|holo|non-holo|"
                        r"poke ?ball pattern|master ?ball pattern|energy symbol pattern|[a-z ]*pattern|[a-z ]*stamp(ed)?)\)",
                        re.IGNORECASE)

    def _families(self, products: list[Product]) -> dict:
        """
        Map product id -> family representative when candidates differ only by
        printing: edition sibling groups (Base Set / Base Set (Shadowless)) or
        finish variants listed as separate products in the same set (Mirror
        Holofoil, reverse holo patterns). Different stamps/promo groups are NOT
        families: those stay product ties.
        """
        from app.services.catalog_index import norm_name
        groups: dict[str, list[Product]] = {}
        for p in products:
            fam_set = self.EDITION.sub("", p.set_name).strip().lower()
            base_name = norm_name(self.FINISH.sub("", p.name))
            groups.setdefault(f"{fam_set}|{p.language}|{p.number_left}|{base_name}", []).append(p)
        out = {}
        for members in groups.values():
            if len(members) < 2:
                continue
            edition = len({m.set_name for m in members}) > 1 and any(self.EDITION.search(m.set_name) for m in members)
            finish = len({m.group_id for m in members}) == 1 and any(self.FINISH.search(m.name) for m in members)
            if not (edition or finish):
                continue
            rep_ = min(members, key=lambda p: (bool(self.EDITION.search(p.set_name)), bool(self.FINISH.search(p.name)), p.product_id))
            for p in members:
                out[p.product_id] = rep_.product_id
        return out

    @staticmethod
    def _max_price(p: Product) -> float:
        return max([v.get("market") or 0 for v in p.printings.values()] or [0])
