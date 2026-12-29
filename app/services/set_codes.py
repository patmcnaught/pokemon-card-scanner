"""
Printed set codes ("MEE EN 009", "30C EN 087/128") and their catalog expansions.

Modern cards print a set code and a language code next to the collector number. The
catalog (TCGCSV) carries an abbreviation per set; app/resources/set_codes.json records, per code,
which catalog sets use it and whether the printed code was seen on reference images of that
set (scripts/set_codes.py validates by OCR on high-resolution benchmark images). A code used
by several catalog sets (e.g. "30C": the main set and its Classic Collection) only narrows
the candidates; the collector number and name still decide.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

MAP_FILE = Path(__file__).resolve().parents[1] / "resources" / "set_codes.json"

LANG_CODES = {"EN": "English", "JP": "Japanese", "JA": "Japanese", "DE": "German", "FR": "French",
              "IT": "Italian", "ES": "Spanish", "PT": "Portuguese", "KO": "Korean", "ZH": "Chinese"}

# set code (2 to 4 letters/digits, at least one letter), a language code, then optionally the
# collector number with or without a printed total. "MEE EN 009", "30C EN", "PAL EN 012/193".
SETCODE_RE = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*[A-Za-z])([A-Za-z0-9]{2,4})\s+(" + "|".join(LANG_CODES) +
                        r")(?![A-Za-z])(?:\s+(\d{1,3}[a-z]?)(?:\s*/\s*(\d{2,3}))?(?![0-9]))?")
# Set and language code printed (or read) without a space: "30CEN 087/128". Only accepted
# with a collector number right after it, and only when the code part is a known code for
# that language, exactly 3 characters like every modern printed code (so words such as
# "OPEN 10" are never split), and not itself a code (ambiguous tokens are ignored).
JOINED_RE = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*(?:" + "|".join(LANG_CODES) + r")\b)"
                       r"([A-Za-z0-9]{3})(" + "|".join(LANG_CODES) + r")\s+(\d{1,3}[a-z]?)(?:\s*/\s*(\d{2,3}))?(?![0-9])")
LEADING_NUMBER = re.compile(r"^\s*(\d{1,3}[a-z]?)(?:\s*/\s*(\d{2,3}))?(?![0-9/])")


@dataclass
class PrintedCode:
    code: str
    lang: str                  # EN, JP, ...
    number: Optional[str]      # as printed, leading zeros kept: "009", "087"
    total: Optional[str]       # printed total if any: "128"
    joined: bool = False       # read without a space between set and language code ("30CEN")
    box: Optional[list] = None  # OCR line box [x0, y0, x1, y1] as fractions of the image

    @property
    def language(self) -> Optional[str]:
        return LANG_CODES.get(self.lang)

    def describe(self) -> str:
        n = f" {self.number}" + (f"/{self.total}" if self.total else "") if self.number else ""
        return f"{self.code} {self.lang}{n}" + (" (read as one word)" if self.joined else "")


def _box(l) -> Optional[list]:
    try:
        return [round(l.x, 4), round(l.y, 4), round(l.x + l.w, 4), round(l.y + l.h, 4)]
    except (AttributeError, TypeError):
        return None


def parse_printed_code(lines, min_y: float = 0.8) -> Optional[PrintedCode]:
    """lines: OcrLine-like (text, x, y, h). The code is in the bottom part of the card; the
    number may be on the same OCR line or a separate line at the same height to its right.
    min_y: lines above this (image fraction) are ignored; 0 for a crop that is itself the
    bottom strip of the card (region OCR), where the code can sit anywhere in the crop."""
    bottom = sorted([l for l in lines if getattr(l, "y", 1.0) > min_y], key=lambda l: -l.y)
    for l in bottom:
        m = SETCODE_RE.search(l.text)
        if not m:
            continue
        pc = PrintedCode(m.group(1), m.group(2), m.group(3), m.group(4), box=_box(l))
        if pc.number is None:
            tol = max(0.02, 1.5 * getattr(l, "h", 0.0))
            near = sorted((o for o in lines if o is not l and abs(o.y - l.y) <= tol and o.x >= l.x),
                          key=lambda o: o.x)
            for o in near:
                n = LEADING_NUMBER.match(o.text)
                if n:
                    pc.number, pc.total = n.group(1), n.group(2)
                    break
        return pc
    for l in bottom:
        m = JOINED_RE.search(l.text)
        if m and any(c.isalpha() for c in m.group(1)):
            return PrintedCode(m.group(1), m.group(2), m.group(3), m.group(4), joined=True, box=_box(l))
    return None


class SetCodes:
    """code -> catalog sets. Built from the validated map file when present, else from the
    catalog's set abbreviations (status "catalog")."""

    def __init__(self, catalog=None, path: Path = MAP_FILE):
        self.codes: dict[str, list[dict]] = {}
        if path.exists():
            self.codes = json.loads(path.read_text()).get("codes", {})
        elif catalog is not None:
            self.codes = build_from_catalog(catalog)

    def lookup(self, code: str, language: Optional[str] = None) -> list[dict]:
        """Exact (case-sensitive) code first; OCR case errors fall back to case-insensitive.
        Filtered by the printed language when one was read."""
        hits = self.codes.get(code) or [e for k, v in self.codes.items() if k.upper() == code.upper() for e in v]
        if language:
            hits = [e for e in hits if e.get("language") == language]
        return hits


def build_from_catalog(catalog) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    rows = catalog.con.execute(
        "SELECT set_abbr, set_name, language, COUNT(*) FROM products WHERE set_abbr IS NOT NULL AND set_abbr != '' "
        "GROUP BY set_abbr, set_name, language")
    for code, set_name, lang, n in rows:
        if not re.fullmatch(r"(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{2,4}", code or ""):
            continue
        out.setdefault(code, []).append({"set": set_name, "language": lang, "products": n, "status": "catalog"})
    return out
