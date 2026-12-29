"""
SQLite index over the TCGCSV download (data/tcgcsv/*.csv) for identification.

- One row per product (card), keyed by TCGplayer productId, with a normalized
  collector number (left part and printed total) and a normalized name.
- One row per product and printing (subTypeName: Normal, Holofoil, Reverse
  Holofoil, 1st Edition ...) with its prices. The legacy loader collapsed these
  rows, so a price could come from the wrong printing.
- Category 3 is Pokemon (English), 85 is Pokemon Japan.

Build: `python -m app.services.catalog_index build`  (seconds; rerun after a refresh)
"""

from __future__ import annotations

import csv
import re
import sqlite3
import threading
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

DEFAULT_DIR = Path("data/tcgcsv")
DEFAULT_DB = Path("data/catalog.db")
LANG_BY_CATEGORY = {3: "English", 85: "Japanese"}

_NUM_RE = re.compile(r"^([A-Z]*)(\d+)([A-Z]*)$")


def norm_number_part(part: Optional[str]) -> Optional[str]:
    if not part:
        return None
    p = re.sub(r"[^A-Z0-9]", "", part.upper())
    m = _NUM_RE.match(p)
    if m:
        return f"{m.group(1)}{int(m.group(2))}{m.group(3)}"
    return p or None


def split_number(number: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """'011/172' -> ('11', '172'); 'TG05/TG30' -> ('TG5', 'TG30'); 'SWSH050' -> ('SWSH50', None)."""
    if not number:
        return None, None
    s = number.strip().upper().replace(" ", "")
    left, _, total = s.partition("/")
    return norm_number_part(left), norm_number_part(total)


def norm_name(name: Optional[str]) -> str:
    if not name:
        return ""
    s = re.sub(r"\([^)]*\)", "", name).strip()                          # "(Mirror Holofoil)" first
    s = re.sub(r"\s+-\s+[A-Za-z0-9/ -]*\d[A-Za-z0-9/ -]*$", "", s)      # then "Grunt - 195/198"
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.lower())


@dataclass
class Product:
    product_id: int
    category: int
    language: str
    group_id: int
    set_name: str
    set_abbr: str
    name: str
    number: str
    number_left: Optional[str]
    number_total: Optional[str]
    rarity: Optional[str]
    card_type: Optional[str]
    image_url: Optional[str]
    printings: dict[str, dict] = field(default_factory=dict)   # subtype -> prices
    hp: Optional[str] = None


SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
  product_id INTEGER PRIMARY KEY, category INTEGER, language TEXT, group_id INTEGER,
  set_name TEXT, set_abbr TEXT, name TEXT, name_norm TEXT, number TEXT,
  number_left TEXT, number_total TEXT, rarity TEXT, card_type TEXT, image_url TEXT, hp TEXT
);
CREATE TABLE IF NOT EXISTS prices (
  product_id INTEGER, subtype TEXT, market REAL, low REAL, mid REAL, high REAL,
  direct_low REAL, PRIMARY KEY (product_id, subtype)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS idx_num ON products(number_left, number_total);
CREATE INDEX IF NOT EXISTS idx_name ON products(name_norm);
"""


def _f(v) -> Optional[float]:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def build(data_dir: Path = DEFAULT_DIR, db_path: Path = DEFAULT_DB) -> dict:
    data_dir, db_path = Path(data_dir), Path(db_path)
    tmp = db_path.with_name(db_path.name + ".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    sets: dict[int, tuple[int, str, str]] = {}
    for category, fname in ((3, "sets.csv"), (85, "sets_85.csv")):
        f = data_dir / fname
        if f.exists():
            for row in csv.DictReader(open(f, encoding="utf-8", errors="replace")):
                sets[int(row["group_id"])] = (category, row["name"], row.get("abbreviation") or "")
    n_products = n_prices = 0
    for gid, (category, set_name, abbr) in sets.items():
        f = data_dir / f"products_{gid}.csv"
        if not f.exists():
            continue
        for row in csv.DictReader(open(f, encoding="utf-8", errors="replace")):
            number = (row.get("extNumber") or "").strip()
            if not number and not (row.get("extCardType") or "Energy" in (row.get("name") or "")):
                continue     # sealed product, accessories (unnumbered cards such as basic energy stay)
            pid = int(row["productId"])
            left, total = split_number(number)
            cur = con.execute(
                "INSERT OR IGNORE INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, category, LANG_BY_CATEGORY.get(category, "Unknown"), gid, set_name, abbr,
                 row.get("name"), norm_name(row.get("name")), number, left, total,
                 row.get("extRarity"), row.get("extCardType"), row.get("imageUrl"), (row.get("extHP") or "").strip() or None))
            n_products += cur.rowcount
            sub = (row.get("subTypeName") or "").strip()
            if sub:
                con.execute("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)",
                            (pid, sub, _f(row.get("marketPrice")), _f(row.get("lowPrice")),
                             _f(row.get("midPrice")), _f(row.get("highPrice")), _f(row.get("directLowPrice"))))
                n_prices += 1
    built = datetime.now(timezone.utc).isoformat(timespec="seconds")
    con.execute("INSERT OR REPLACE INTO meta VALUES ('built_at', ?)", (built,))
    con.commit()
    con.close()
    tmp.replace(db_path)
    return {"products": n_products, "printings": n_prices, "sets": len(sets), "built_at": built}


class CatalogIndex:
    def __init__(self, db_path: Path = DEFAULT_DB):
        self.db_path = Path(db_path)
        self._local = threading.local()
        self.con          # open now, so a missing catalog fails at start as before

    @property
    def con(self) -> sqlite3.Connection:
        """One read-only connection per thread. A single connection shared by FastAPI's worker
        threads failed with 'bad parameter or other API misuse' when the dashboard requested
        valuation, metrics and summary at the same time (M7)."""
        c = getattr(self._local, "con", None)
        if c is None:
            c = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, check_same_thread=False)
            c.row_factory = sqlite3.Row
            self._local.con = c
        return c

    def built_at(self) -> Optional[str]:
        r = self.con.execute("SELECT value FROM meta WHERE key='built_at'").fetchone()
        return r[0] if r else None

    def _product(self, row) -> Product:
        p = Product(row["product_id"], row["category"], row["language"], row["group_id"], row["set_name"],
                    row["set_abbr"], row["name"], row["number"], row["number_left"], row["number_total"],
                    row["rarity"], row["card_type"], row["image_url"],
                    hp=row["hp"] if "hp" in row.keys() else None)
        for pr in self.con.execute("SELECT * FROM prices WHERE product_id=?", (p.product_id,)):
            p.printings[pr["subtype"]] = {k: pr[k] for k in ("market", "low", "mid", "high", "direct_low")}
        return p

    def get(self, product_id: int) -> Optional[Product]:
        row = self.con.execute("SELECT * FROM products WHERE product_id=?", (product_id,)).fetchone()
        return self._product(row) if row else None

    def by_number(self, left: Optional[str], total: Optional[str], language: Optional[str] = None) -> list[Product]:
        if not left:
            return []
        q, args = "SELECT * FROM products WHERE number_left=?", [left]
        if total:
            q += " AND number_total=?"
            args.append(total)
        if language:
            q += " AND language=?"
            args.append(language)
        return [self._product(r) for r in self.con.execute(q + " LIMIT 200", args)]

    def by_set_number(self, set_names: list[str], left: Optional[str], total: Optional[str] = None) -> list[Product]:
        """Products of the given catalog sets with this collector number (leading zeros
        normalised: "009" -> "9"); with a printed total, the total must match too."""
        if not set_names or not left:
            return []
        q = f"SELECT * FROM products WHERE set_name IN ({','.join('?' * len(set_names))}) AND number_left=?"
        args = list(set_names) + [left]
        if total:
            q += " AND (number_total=? OR number_total IS NULL)"
            args.append(total)
        return [self._product(r) for r in self.con.execute(q + " LIMIT 50", args)]

    def close_names(self, name: str, cutoff: float = 0.86, n: int = 4) -> list[str]:
        """Catalog names (normalized) close to an OCR reading (difflib ratio)."""
        import difflib
        if not hasattr(self, "_names"):
            self._names = [r[0] for r in self.con.execute("SELECT DISTINCT name_norm FROM products WHERE name_norm != ''")]
        key = norm_name(name)
        return difflib.get_close_matches(key, self._names, n=n, cutoff=cutoff) if len(key) >= 4 else []

    def by_name_norm(self, name_norm: str, language: Optional[str] = None, limit: int = 80) -> list[Product]:
        q, args = "SELECT * FROM products WHERE name_norm=?", [name_norm]
        if language:
            q += " AND language=?"
            args.append(language)
        return [self._product(r) for r in self.con.execute(q + f" LIMIT {int(limit)}", args)]

    def by_name(self, name: str, language: Optional[str] = None, limit: int = 50) -> list[Product]:
        n = norm_name(name)
        if not n:
            return []
        q, args = "SELECT * FROM products WHERE name_norm=?", [n]
        if language:
            q += " AND language=?"
            args.append(language)
        return [self._product(r) for r in self.con.execute(q + f" LIMIT {int(limit)}", args)]

    def search(self, query: str, limit: int = 30, language: Optional[str] = None) -> list[Product]:
        """Manual catalog search: words match name or set (all must match); a token like
        "58/102" or "58" also filters by collector number."""
        words, num_left, num_total = [], None, None
        for tok in query.split():
            m = re.fullmatch(r"#?([A-Za-z]*\d+[A-Za-z]?)(?:/(\w+))?", tok)
            if m and any(ch.isdigit() for ch in tok):
                num_left, num_total = split_number(tok.lstrip("#")) if "/" in tok else (str(int(re.sub(r"\D", "", m.group(1)) or 0)) if m.group(1).isdigit() else m.group(1).upper(), None)
            else:
                words.append(tok.lower())
        q, args = "SELECT * FROM products WHERE 1=1", []
        for w in words:
            q += " AND (lower(name) LIKE ? OR lower(set_name) LIKE ?)"
            args += [f"%{w}%", f"%{w}%"]
        if num_left:
            q += " AND number_left=?"
            args.append(num_left)
        if num_total:
            q += " AND number_total=?"
            args.append(num_total)
        if language:
            q += " AND language=?"
            args.append(language)
        if not words and not num_left:
            return []
        return [self._product(r) for r in self.con.execute(q + f" ORDER BY language, set_name LIMIT {int(limit)}", args)]


if __name__ == "__main__":
    if sys.argv[1:2] == ["build"]:
        print(build())
    else:
        print("usage: python -m app.services.catalog_index build")
