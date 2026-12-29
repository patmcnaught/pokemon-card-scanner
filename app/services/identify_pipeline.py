"""
Local identification pipeline (no paid inference).

    image -> card crop (derivative) -> OCR (Apple Vision) -> collector number +
    name candidates -> catalog candidates (number + printed total) -> name check
    -> [qwen vision reader only when OCR cannot settle it, or for high value]
    -> [visual comparison with catalog images to separate look-alike candidates]
    -> decision: matched | review | unknown, with ranked candidates and evidence.

Rules (an uncertain result is preferred to wrong inventory):
- Auto-match needs an exact collector number AND printed total AND a name
  match, with no equally good candidate in another set or language.
- Candidates that tie (Base Set vs Shadowless, English vs Japanese 151) go to
  review unless the visual comparison separates them by a clear margin.
- Printing (normal / holo / reverse / 1st edition) is never guessed from a
  scan. If the printings' prices differ materially the card goes to review;
  otherwise the cheaper printing is used for pricing and no finish is claimed.
"""

from __future__ import annotations

import difflib
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import cv2

from app.services.catalog_index import CatalogIndex, Product, norm_name, split_number

PIPELINE_VERSION = "id-pipeline-v1"

NUM_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{0,5}\d{1,3}[a-z]?)\s*/\s*([A-Z]{0,5}\d{1,3})(?![0-9])")
PROMO_RE = re.compile(r"\b(SWSH|SM|XY|BW|SVP|SV-P|DP|HGSS)\s?-?\s?(\d{1,3})\b")
STAGE_WORDS = re.compile(r"^(basic|stage\s?\d|stage|trainer|item|supporter|stadium|tool|pok[eé]mon tool|"
                         r"energy|special energy|basic energy|v-union|vmax|vstar|break|level-up|restored)\b[\s:]*",
                         re.IGNORECASE)
SKIP_LINE = re.compile(r"^(evolves from|put .* onto|hp\s?\d|\d+\s?hp)", re.IGNORECASE)

NAME_OK = 0.86          # similarity for a name match
TIE_MARGIN = 0.08       # candidates closer than this are a tie
VISUAL_MARGIN = 0.05    # visual distance gap needed to break a tie
PRICE_SPREAD_ABS = 1.00
PRICE_SPREAD_REL = 0.30
# Below this market value an unresolved card is tagged for bulk review. It is
# never used to accept an uncertain exact product.
LOW_VALUE_USD = float(os.getenv("LOW_VALUE_USD", "2.00"))


NAME_SUFFIXES = {"ex", "gx", "v", "vmax", "vstar", "lvx", "lv", "star", "prime", "legend", "break", "δ", "delta"}

# Words that appear on many cards and never identify one ("Energy" matched "Fire Energy").
GENERIC_NAMES = {"energy", "pokemon", "trainer", "basic", "stage", "stage1", "stage2", "item", "supporter",
                 "stadium", "tool", "pokemontool", "specialenergy", "basicenergy", "evolves", "weakness",
                 "resistance", "retreat", "illus", "nintendo"}

# Stylised fonts make Vision emit Cyrillic look-alikes even in English mode.
CONFUSABLES = str.maketrans("АВЕКМНОРСТУХаеорсухБГ", "ABEKMHOPCTYXaeopcyxBr")


@dataclass
class Reading:
    source: str                          # ocr | llm
    number: Optional[str] = None         # as read, e.g. "011/172"
    names: list[str] = field(default_factory=list)
    japanese: bool = False
    seconds: float = 0.0
    alt_numbers: list = field(default_factory=list)
    printed: Optional["PrintedCode"] = None   # printed set code + language (+ number), e.g. "MEE EN 009"
    number_box: Optional[list] = None         # OCR line box of the collector number (image fractions)
    # Basic Energy title structure ("Basic <type or unreadable symbol> Energy"): see
    # basic_energy_title(). energy_visual: the Energy type read from the card image.
    energy_title: Optional[dict] = None
    energy_visual: Optional[object] = None


@dataclass
class Candidate:
    product: Product
    name_score: float
    visual_distance: Optional[float] = None
    visual_confirmed: bool = False
    evidence: list[str] = field(default_factory=list)

    def support(self) -> str:
        """How this candidate was found (retrieval), not how confident the acceptance is."""
        kinds = getattr(self, "kinds", set())
        if "number" in kinds and any(" printed " in e or e.startswith(("ocr: printed", "ocr2: printed"))
                                     for e in self.evidence):
            return "printed set code and number"
        if "number" in kinds:
            return "collector number"
        if "corrected" in kinds:
            return "corrected collector number"
        if "code_mismatch" in kinds:
            return "number (printed set code is another set)"
        return "name only"

    def summary(self) -> dict:
        p = self.product
        return {"product_id": p.product_id, "name": p.name, "set": p.set_name, "number": p.number,
                "language": p.language, "name_score": round(self.name_score, 3),
                "visual_distance": self.visual_distance, "printings": list(p.printings),
                "support": self.support(), "evidence": self.evidence}


@dataclass
class IdResult:
    status: str                          # matched (exact product) | review | unknown
    product: Optional[Product] = None
    # Identification levels: base identity (name + number) can be known while the
    # exact product is not; the exact product can be known while the printing
    # (finish / edition) still needs confirmation.
    base_identity: Optional[dict] = None
    needs: list[str] = field(default_factory=list)   # "product", "finish"
    bulk_review: bool = False            # low value: review in bulk, never auto-identified
    signals: dict = field(default_factory=dict)   # recorded evidence behind the decision
    printing: Optional[str] = None       # set only when certain
    price_printing: Optional[str] = None # printing used for pricing
    candidates: list[Candidate] = field(default_factory=list)
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)
    readers: list[str] = field(default_factory=list)
    seconds: float = 0.0
    version: str = PIPELINE_VERSION


# ------------------------------------------------------------------ readings


BASIC_ENERGY_LINE = re.compile(r"(?i)^basic\s+\S{1,12}\s+energy$")


def clean_name(line: str) -> str:
    if BASIC_ENERGY_LINE.match(line.strip()):   # "Basic Grass Energy" is the card name, not a stage
        return line.strip()
    s = STAGE_WORDS.sub("", line.strip().translate(CONFUSABLES))
    s = re.sub(r"(?i)\s*[l1i|]v\.?\s*(\d+|x)$", "", s)     # level, incl. OCR "1V.44" and "LV.X"
    s = re.sub(r"\s+\d{2,3}\s*h[pi]\.?\s*$", "", s, flags=re.IGNORECASE)   # vintage "Name 80 HP"
    s = re.sub(r"\s+\d{2,3}\s*$", "", s)        # trailing HP digits
    s = re.sub(r"(?i)\bhp\s*\d+.*$", "", s)
    return s.strip(" .•*·")


def reading_from_ocr(lines) -> Reading:
    r = Reading("ocr")
    from app.services.ocr import has_japanese
    from app.services.set_codes import parse_printed_code
    r.japanese = has_japanese(lines)
    r.printed = parse_printed_code(lines)
    bottom = sorted([l for l in lines if l.y > 0.78], key=lambda l: -l.y)
    for l in bottom + [l for l in lines if l.y <= 0.78]:
        m = NUM_RE.search(l.text.upper().replace("O/", "0/"))
        if m:
            r.number = f"{m.group(1)}/{m.group(2)}"
            try:
                r.number_box = [round(l.x, 4), round(l.y, 4), round(l.x + l.w, 4), round(l.y + l.h, 4)]
            except (AttributeError, TypeError):
                pass
            break
    if not r.number:
        for l in lines:
            m = PROMO_RE.search(l.text.upper())
            if m:
                r.number = f"{m.group(1).replace('-', '')}{m.group(2)}"
                break
    # Name candidates: the title area first, then every other line (energy and
    # some trainer layouts put the name elsewhere). Candidates are already
    # narrowed by collector number, so matching any line is safe.
    top = sorted([l for l in lines if l.y < 0.2], key=lambda l: l.y)
    rest = sorted([l for l in lines if l.y >= 0.2], key=lambda l: l.y)
    for l in top + rest:
        if SKIP_LINE.match(l.text.strip()) or len(l.text) > 40:
            continue
        n = clean_name(l.text)
        if len(n) >= 2 and not n.isdigit() and n not in r.names:
            r.names.append(n)
    r.energy_title = basic_energy_title(lines)
    return r


# Basic Energy title line: "Basic <type> Energy". OCR cannot read the type glyph between the two
# words and returns a symbol, a letter, a digit or nothing ("Basic • Energy", "Basic 4 Energy",
# "Basic C Energy", "Basic Energy"). Only inside this exact structure is the middle token treated
# as an unreadable type symbol, and the type then has to come from the card image
# (app/services/energy_symbol.py): no digit or letter is ever translated into a type.
ENERGY_TITLE = re.compile(r"(?i)^\s*basic\s*(?P<mid>\S{1,12})?\s*energy\s*$")


def basic_energy_title(lines) -> Optional[dict]:
    """{"type": the type word read in the title or None, "token": the unreadable middle token,
    "conflict": two different type words} from the title-area lines with the structure (the
    small "Basic Energy" category label has the same structure with no middle token); None when
    no line has it."""
    from app.services.energy_symbol import ENERGY_TYPES
    found = []
    for l in sorted([l for l in lines if getattr(l, "y", 0.0) < 0.3], key=lambda l: l.y):
        m = ENERGY_TITLE.match(l.text.translate(CONFUSABLES))
        if not m:
            continue
        mid = (m.group("mid") or "").strip()
        word = mid.lower()
        typ = word if word in ENERGY_TYPES else next(
            (t for t in ENERGY_TYPES if len(word) >= 4 and difflib.SequenceMatcher(None, word, t).ratio() >= 0.85), None)
        found.append((typ, mid, l.text))
    if not found:
        return None
    types = sorted({t for t, _, _ in found if t})
    token = next((mid for t, mid, _ in found if not t and mid), "")
    return {"type": types[0] if len(types) == 1 else None, "token": token, "conflict": len(types) > 1,
            "line": next((ln for t, mid, ln in found if t or mid), found[0][2])}


def reading_from_ocr_japanese(lines) -> Reading:
    from app.services.jp_names import to_english
    r = reading_from_ocr(lines)
    r.japanese = True
    translated = [e for e in (to_english(n) for n in r.names) if e]
    r.names = translated + r.names
    return r


# A symbol OCR could not read (gender sign, energy type icon) usually comes out as "+", "*",
# "#", "@" or similar. It is never translated globally: it may stand only for the gender
# letter or energy type that the candidate's own name has at that place, so "Nidoran +"
# matches Nidoran F and Nidoran M equally and the collector number decides between them.
SYMBOL_TOKEN = re.compile(r"(?<![A-Za-z0-9])[+*#&@•·°?☆★✦◆●○]{1,2}(?![A-Za-z0-9])")
GENDER_END = re.compile(r"^(?P<base>.*?[a-z])\s*(?:\((?P<g1>[FMfm])\)|(?P<g2>[FMfm])|(?P<g3>[♀♂]))\s*$")
ENERGY_TYPE = re.compile(r"(?i)\b(grass|fire|water|lightning|psychic|fighting|darkness|metal|fairy|dragon|colorless)\b")
# Suffixes printed as stylised glyphs that OCR reads as a symbol: Crobat G, Garchomp C,
# Dialga GL, Infernape FB, Gengar 4 (Platinum era SP), Rayquaza LV.X, delta species.
STYLIZED_SUFFIX = re.compile(r"^(?P<base>.*?[a-z])\s+(?P<suf>G|GL|FB|C|4|E4|LV\.?X|δ)$")
SYMBOL_MATCH_SCORE = 0.92     # above NAME_OK, below an exact read


def _display_name(product_name: str) -> str:
    base = product_name.split(" - ")[0]
    return re.sub(r"\((?![FMfm]\))[^)]*\)", "", base).strip()


def symbol_name_match(read: str, product_name: str) -> Optional[float]:
    if not SYMBOL_TOKEN.search(read):
        return None
    base = _display_name(product_name)
    fills = []
    g = GENDER_END.match(base)
    if g:
        fills.append((g["g1"] or g["g2"] or {"♀": "F", "♂": "M"}[g["g3"]]).upper())
    e = ENERGY_TYPE.search(base)
    if e:
        fills.append(e.group(1))
    sfx = STYLIZED_SUFFIX.match(base)
    if sfx:
        fills.append(sfx.group("suf"))
    target = norm_name(re.sub(r"\(([FMfm])\)", r"\1", base))
    for fill in fills:
        if norm_name(SYMBOL_TOKEN.sub(f" {fill} ", read, count=1)) == target:
            return SYMBOL_MATCH_SCORE
    return None


def name_similarity(read: str, product_name: str) -> float:
    read = read.replace("♀", " F").replace("♂", " M")     # the real symbols, when OCR does read them
    sym = symbol_name_match(read, product_name)
    if sym:
        return sym
    a, b = norm_name(read), norm_name(product_name)
    if not a or not b or len(a) < 3 or not re.search(r"[a-z]", a) or a in GENERIC_NAMES:
        return 0.0
    if a == b:
        return 1.0
    if len(a) == len(b) and a[:-1] == b[:-1] and {a[-1], b[-1]} == {"f", "m"} and \
            GENDER_END.match(_display_name(product_name)):
        return 0.3      # Nidoran F vs Nidoran M: one letter apart, different cards
    short, long_ = sorted((a, b), key=len)
    # containment only for a known mechanic suffix the OCR dropped ("Charizard" vs "Charizard GX");
    # never other letters ("Unown" is not "Unown W") and never prefixes ("Raichu" is not "Dark Raichu").
    if len(short) >= 4 and long_.startswith(short):
        return 0.90 if long_[len(short):] in NAME_SUFFIXES else 0.5   # "Unown" vs "Unown W": different cards
    return difflib.SequenceMatcher(None, a, b).ratio()


def _one_off(a: Optional[str], b: Optional[str]) -> bool:
    return bool(a and b and len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1)


# ------------------------------------------------------------------ pipeline


class IdentifyPipeline:
    def __init__(self, catalog: CatalogIndex, ocr: Optional[Callable] = None, llm=None,
                 visual: Optional[Callable] = None, derivatives_dir: Optional[Path] = None,
                 high_value_usd: Optional[float] = None):
        self.catalog = catalog
        self.ocr = ocr            # path -> list[OcrLine]
        self.llm = llm            # OllamaVisionIdentifier-like: read_card(path) -> (reply, meta)
        self.visual = visual      # (crop_path, Product) -> distance or None
        self.derivatives_dir = Path(derivatives_dir) if derivatives_dir else None
        self.high_value = high_value_usd if high_value_usd is not None else float(os.getenv("ID_HIGH_VALUE_USD", "20"))

    # -- preprocessing: a crop derivative; the original is never modified
    def crop(self, image_path: Path, key: str) -> Path:
        from app.services.card_visual import crop_card
        if not self.derivatives_dir:
            return image_path
        out = self.derivatives_dir / key / "front_crop.jpg"
        if out.exists():
            return out
        img = cv2.imread(str(image_path))
        if img is None:
            return image_path
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), crop_card(img), [cv2.IMWRITE_JPEG_QUALITY, 95])
        return out

    def _derivative(self, key: str, name: str) -> Path:
        base = self.derivatives_dir or Path(os.getenv("TMPDIR", "/tmp"))
        out = base / key / name
        out.parent.mkdir(parents=True, exist_ok=True)
        return out

    def _strip_number(self, path: Path, key: str, tag: str) -> Optional[str]:
        img = cv2.imread(str(path))
        if img is None:
            return None
        h = img.shape[0]
        strip = img[int(h * 0.84):, :]
        strip = cv2.resize(strip, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
        out = self._derivative(key, f"{tag}.png")
        cv2.imwrite(str(out), strip)
        for line in self.ocr(out):
            m = NUM_RE.search(line.text.upper())
            if m:
                return f"{m.group(1)}/{m.group(2)}"
        return None

    def identify(self, image_path: Path, key: str = "card") -> IdResult:
        t0 = time.monotonic()
        res = IdResult("unknown")
        # OCR reads the original (Vision copes with scanner background); the crop
        # derivative is for visual comparison and listing photos only.
        self.crop(Path(image_path), key)
        crop = Path(image_path)
        readings: list[Reading] = []

        if self.ocr:
            t = time.monotonic()
            try:
                rd = reading_from_ocr(self.ocr(crop))
                if not rd.number:  # small print: OCR the bottom strip enlarged
                    num = self._strip_number(crop, key, "strip")
                    if num:
                        rd.number = num
                        res.evidence.append("collector number read from enlarged bottom strip")
                if not rd.number:  # maybe upside down
                    img = cv2.imread(str(crop))
                    if img is not None:
                        flipped = self._derivative(key, "r180.jpg")
                        cv2.imwrite(str(flipped), cv2.rotate(img, cv2.ROTATE_180))
                        rd2 = reading_from_ocr(self.ocr(flipped))
                        if not rd2.number:
                            rd2.number = self._strip_number(flipped, key, "strip180")
                        if rd2.number:
                            rd, crop = rd2, flipped
                            res.evidence.append("card was upside down")
                rd.seconds = time.monotonic() - t
                readings.append(rd)
            except Exception as e:
                res.evidence.append(f"OCR failed: {type(e).__name__}")

        cands = self._candidates(readings)
        decided = self._decide(cands, res)

        if self.ocr and not decided:
            # Japanese pass (English-first OCR garbles Japanese text).
            try:
                from app.services.ocr import has_japanese
                jl = self.ocr(crop, languages=("ja-JP", "en-US"))
                if has_japanese([l for l in jl if l.y < 0.25]):
                    rd = reading_from_ocr_japanese(jl)
                    rd.number = rd.number or (readings[0].number if readings else None)
                    readings.append(rd)
                    res.evidence = [e for e in res.evidence if not e.startswith(("no ", "several"))]
                    decided = self._decide(self._candidates(readings), res)
            except Exception as e:
                res.evidence.append(f"Japanese OCR failed: {type(e).__name__}")

        need_llm = self.llm and (not decided or (res.product and self._max_price(res.product) >= self.high_value))
        if need_llm:
            t = time.monotonic()
            try:
                reply, meta = self.llm.read_card(crop)
                rd = Reading("llm", reply.number, [reply.name] if reply.name else [],
                             reply.language.value == "Japanese", time.monotonic() - t)
                readings.append(rd)
                if decided:  # high-value cross-check: the LLM must agree
                    l, tot = split_number(rd.number)
                    agrees = (l == res.product.number_left and (not tot or tot == res.product.number_total)
                              and any(name_similarity(n, res.product.name) >= NAME_OK for n in rd.names))
                    if not agrees:
                        res.status = "review"
                        res.evidence.append("high-value card: LLM reading disagrees with OCR match")
                        decided = False
                    else:
                        res.evidence.append("high-value card: LLM reading agrees")
                else:
                    cands = self._candidates(readings)
                    res.evidence = [e for e in res.evidence if not e.startswith("no ")]
                    self._decide(cands, res)
            except Exception as e:
                res.evidence.append(f"LLM reader failed: {type(e).__name__}")

        res.readers = [r.source for r in readings]
        res.seconds = round(time.monotonic() - t0, 3)
        return res

    # -- candidates from all readings
    def _candidates(self, readings: list[Reading]) -> list[Candidate]:
        by_id: dict[int, Candidate] = {}
        for rd in readings:
            left, total = split_number(rd.number)
            lang = "Japanese" if rd.japanese else None
            found = self.catalog.by_number(left, total, lang) if left else []
            if not found and left and total and lang:
                found = self.catalog.by_number(left, total)
            for p in found:
                score = max([name_similarity(n, p.name) for n in rd.names] or [0.0])
                if rd.japanese and p.language == "Japanese" and rd.source == "ocr":
                    # OCR reads Japanese script; catalog names are English. Number + language only.
                    score = max(score, 0.5)
                c = by_id.setdefault(p.product_id, Candidate(p, 0.0))
                if score > c.name_score:
                    c.name_score = score
                c.evidence.append(f"{rd.source}: number {rd.number} matches; name score {score:.2f}")
            if left and total and not any(by_id[p.product_id].name_score >= NAME_OK for p in found):
                # One misread digit: same name and printed total, number one character off.
                for n in rd.names[:3]:
                    for p in self.catalog.by_name(n, lang):
                        if p.number_total == total and _one_off(p.number_left, left):
                            c = by_id.setdefault(p.product_id, Candidate(p, 0.0))
                            c.name_score = max(c.name_score, name_similarity(n, p.name) - 0.02)
                            c.evidence.append(f"{rd.source}: number read {rd.number}, corrected to "
                                              f"{p.number} (one digit) by name + printed total")
            if not left:
                for n in rd.names[:2]:
                    for p in self.catalog.by_name(n, lang)[:20]:
                        c = by_id.setdefault(p.product_id, Candidate(p, 0.0))
                        c.evidence.append(f"{rd.source}: name '{n}' only (no number read)")
        return sorted(by_id.values(), key=lambda c: -c.name_score)

    def _decide(self, cands: list[Candidate], res: IdResult) -> bool:
        res.candidates = cands[:8]
        if not cands:
            res.status = "unknown"
            res.evidence.append("no catalog candidate")
            return False
        numbered = [c for c in cands if any("number" in e for e in c.evidence)]
        good = [c for c in numbered if c.name_score >= NAME_OK]
        if not good:
            res.status = "review"
            res.evidence.append("no candidate with matching number and name")
            return False
        best = good[0]
        ties = [c for c in good if best.name_score - c.name_score < TIE_MARGIN]
        if len(ties) > 1 and self.visual:
            for c in ties:
                try:
                    c.visual_distance = self.visual(c.product)
                except Exception:
                    c.visual_distance = None
            scored = sorted([c for c in ties if c.visual_distance is not None], key=lambda c: c.visual_distance)
            if len(scored) == len(ties) and scored[1].visual_distance - scored[0].visual_distance >= VISUAL_MARGIN:
                best, ties = scored[0], [scored[0]]
                res.evidence.append(f"visual comparison chose {best.product.set_name} "
                                    f"(distance {best.visual_distance:.3f} vs {scored[1].visual_distance:.3f})")
        # Base identity is established once number and name agree, even if the
        # exact product (set, stamp, pattern, language) is still open.
        res.base_identity = {"name": best.product.name.split(" - ")[0], "number": best.product.number}
        if len(ties) > 1:
            res.status = "review"
            res.needs = ["product"]
            res.bulk_review = max(self._max_price(c.product) for c in ties) < LOW_VALUE_USD
            res.product = None
            res.evidence.append("several catalog entries match equally: " +
                                "; ".join(f"{c.product.set_name} ({c.product.language})" for c in ties[:4]))
            return False

        corrected_only = all("corrected to" in e for e in best.evidence if "number" in e)
        if corrected_only and not best.visual_confirmed:
            # A fuzzy number correction alone never establishes a match (reprints such
            # as World Championship decks share name and total); it needs independent
            # confirmation (visual match) whatever the card is worth.
            res.status = "review"
            res.needs = ["product"]
            res.bulk_review = self._max_price(best.product) < LOW_VALUE_USD
            res.evidence += best.evidence
            res.evidence.append("number was corrected by one digit; needs independent confirmation")
            return False
        res.product = best.product
        res.evidence += best.evidence
        prints = {k: v.get("market") for k, v in best.product.printings.items()}
        priced = {k: v for k, v in prints.items() if v is not None}
        if len(prints) == 1:
            res.printing = res.price_printing = next(iter(prints))
        elif priced:
            lo_k = min(priced, key=priced.get)
            lo, hi = priced[lo_k], max(priced.values())
            res.price_printing = lo_k
            # Exact product is known; only the finish/edition needs confirmation.
            res.needs = ["finish"]
            res.evidence.append(f"printing not determined from the image ({', '.join(f'{k} ${v:.2f}' for k, v in priced.items())}); "
                                f"provisionally priced as {lo_k} (cheapest); confirm finish before listing")
        else:   # several unpriced printings or none listed: finish not established
            res.needs = ["finish"]
            res.evidence.append("printing not determined; confirm finish before listing")
        res.status = "matched"
        res.confidence = round(min(1.0, 0.5 + 0.5 * best.name_score), 3)
        return True

    @staticmethod
    def _min_price(p: Product) -> Optional[float]:
        v = [x.get("market") for x in p.printings.values() if x.get("market") is not None]
        return min(v) if v else None

    @staticmethod
    def _max_price(p: Product) -> float:
        return max([v.get("market") or 0 for v in p.printings.values()] or [0])
