"""
Japanese -> English Pokemon species names, for matching Japanese cards (OCR
reads katakana) against TCGplayer's English product names.

Source: PokeAPI data/v2/csv/pokemon_species_names.csv (public), saved as
data/pokemon_species_names.csv. Covers species only; trainer and item names on
Japanese cards need the local vision model.
"""
from __future__ import annotations

import csv
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Optional

SUFFIX = re.compile(r"(VMAX|VSTAR|V-UNION|V|GX|EX|ex|BREAK|LV\.?X|δ|◇|☆)$")


@lru_cache(maxsize=1)
def _table() -> dict[str, str]:
    path = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parents[2] / "data"))) / "pokemon_species_names.csv"
    if not path.exists():
        return {}
    by_id: dict[str, dict[str, str]] = {}
    for row in csv.DictReader(open(path, encoding="utf-8")):
        by_id.setdefault(row["pokemon_species_id"], {})[row["local_language_id"]] = row["name"]
    out = {}
    for names in by_id.values():
        en = names.get("9")
        for lang in ("1", "11"):          # ja-Hrkt (kana), ja (kanji/kana)
            if en and names.get(lang):
                out[unicodedata.normalize("NFKC", names[lang])] = en
    return out


def to_english(japanese: str) -> Optional[str]:
    s = unicodedata.normalize("NFKC", japanese).strip().replace(" ", "")
    m = SUFFIX.search(s)
    suffix = m.group(1) if m else ""
    base = s[: m.start()] if m else s
    en = _table().get(base)
    if not en:
        return None
    return f"{en} {suffix}".strip()
