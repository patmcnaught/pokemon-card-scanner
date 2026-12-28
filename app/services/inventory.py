"""
Physical inventory: permanent IDs, SKUs and storage locations.

Locations are handed out in physical feed order, one per physical sheet,
including sheets that were quarantined or skipped by the scanner, so the box
position of every later card stays correct. Allocation is a single SQLite
transaction (BEGIN IMMEDIATE), so concurrent ingests cannot hand out the same
slot. Slots are never reused.

SKU: <prefix>-B<box:03>-R<row:02>-<position:04>, e.g. PKM-B001-R02-0047.
Position counts within the row; the divider is position-based (every N cards).
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass

DEFAULT_LAYOUT = {
    "sku_prefix": "PKM",
    "rows_per_box": 4,
    "cards_per_row": 250,
    "divider_every": 50,
}
SETTINGS_KEY_LAYOUT = "storage_layout"
SETTINGS_KEY_NEXT = "storage_next_slot"   # {"box": 1, "row": 1, "position": 1}


@dataclass
class Slot:
    box: int
    row: int
    position: int
    divider: int
    sku: str
    inventory_uuid: str


def get_layout(conn: sqlite3.Connection) -> dict:
    r = conn.execute("SELECT value FROM settings WHERE key=?", (SETTINGS_KEY_LAYOUT,)).fetchone()
    return {**DEFAULT_LAYOUT, **(json.loads(r[0]) if r else {})}


def allocate(db_path, n: int) -> list[Slot]:
    """Reserve the next n storage slots atomically."""
    conn = sqlite3.connect(str(db_path), timeout=30, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        layout = get_layout(conn)
        r = conn.execute("SELECT value FROM settings WHERE key=?", (SETTINGS_KEY_NEXT,)).fetchone()
        nxt = json.loads(r[0]) if r else {"box": 1, "row": 1, "position": 1}
        box, row, pos = nxt["box"], nxt["row"], nxt["position"]
        out = []
        for _ in range(n):
            div = (pos - 1) // max(1, layout["divider_every"]) + 1
            sku = f"{layout['sku_prefix']}-B{box:03d}-R{row:02d}-{pos:04d}"
            out.append(Slot(box, row, pos, div, sku, str(uuid.uuid4())))
            pos += 1
            if pos > layout["cards_per_row"]:
                pos, row = 1, row + 1
                if row > layout["rows_per_box"]:
                    row, box = 1, box + 1
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                     (SETTINGS_KEY_NEXT, json.dumps({"box": box, "row": row, "position": pos})))
        conn.execute("COMMIT")
        return out
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def label_html(cards: list[dict], title: str = "Inventory labels") -> str:
    """Printable labels (box/row/divider headers and per-card SKU lines)."""
    from html import escape
    rows, last = [], None
    for c in cards:
        head = (c.get("box"), c.get("row"), c.get("divider"))
        if head != last:
            rows.append(f'<div class="div">Box {c.get("box")} · Row {c.get("row")} · Divider {c.get("divider")}</div>')
            last = head
        rows.append(f'<div class="lab"><b>{escape(c.get("sku") or "")}</b> {escape(c.get("name") or "")}'
                    f'{" (provisional)" if c.get("location_provisional") else ""}</div>')
    return (f"<!doctype html><meta charset=utf-8><title>{escape(title)}</title>"
            "<style>body{font:12px system-ui;margin:12mm}.div{font-weight:700;margin:8px 0 4px;"
            "border-top:1px solid #000;padding-top:4px}.lab{padding:1px 0}@media print{.div{break-before:auto}}</style>"
            + "".join(rows))
