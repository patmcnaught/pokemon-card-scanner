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


LAYOUT_TYPES = {"sku_prefix": str, "rows_per_box": int, "cards_per_row": int, "divider_every": int}
REMOVE_REASONS = ("sold", "lost", "rescan_duplicate", "damaged", "other")


def configure(db_path, layout: dict | None = None, next_slot: dict | None = None) -> dict:
    """Change the storage layout and/or the next slot. The next slot may only move forward,
    so a slot that was handed out is never handed out again."""
    conn = sqlite3.connect(str(db_path), timeout=30, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        cur = get_layout(conn)
        if layout:
            for k, v in layout.items():
                if k not in LAYOUT_TYPES:
                    raise ValueError(f"unknown layout setting {k}")
                v = LAYOUT_TYPES[k](v)
                if isinstance(v, int) and v < 1:
                    raise ValueError(f"{k} must be at least 1")
                if k == "sku_prefix" and not (v.isalnum() and 1 <= len(v) <= 6):
                    raise ValueError("sku_prefix must be 1 to 6 letters or digits")
                cur[k] = v
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (SETTINGS_KEY_LAYOUT, json.dumps(cur)))
        r = conn.execute("SELECT value FROM settings WHERE key=?", (SETTINGS_KEY_NEXT,)).fetchone()
        nxt = json.loads(r[0]) if r else {"box": 1, "row": 1, "position": 1}
        if next_slot:
            new = {k: int(next_slot[k]) for k in ("box", "row", "position")}
            if (new["box"], new["row"], new["position"]) < (nxt["box"], nxt["row"], nxt["position"]):
                raise ValueError("the next slot can only move forward (earlier slots may already hold cards)")
            if new["row"] > cur["rows_per_box"] or new["position"] > cur["cards_per_row"] or min(new.values()) < 1:
                raise ValueError("next slot is outside the storage layout")
            nxt = new
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (SETTINGS_KEY_NEXT, json.dumps(nxt)))
        conn.execute("COMMIT")
        return {"layout": cur, "next_slot": nxt}
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _occupant(db, box: int, row: int, position: int, exclude: str):
    for s in db.list_sessions(100000, 0):
        for c in db.get_session_cards(s.id) or []:
            if c.id != exclude and (c.box, c.row, c.position) == (box, row, position) and not (c.details or {}).get("removed"):
                return c
    return None


def move(db, card_id: str, box: int, row: int, position: int, reason: str = "moved") -> dict:
    """Move a physical card to another slot. The SKU and inventory UUID are permanent (eBay
    listings refer to the SKU); the current location is tracked separately with history."""
    card = db.get_card(card_id)
    if not card:
        raise KeyError("card not found")
    conn = sqlite3.connect(str(db.db_path))
    try:
        layout = get_layout(conn)
    finally:
        conn.close()
    if row < 1 or row > layout["rows_per_box"] or position < 1 or position > layout["cards_per_row"] or box < 1:
        raise ValueError("location is outside the storage layout")
    other = _occupant(db, box, row, position, card_id)
    if other:
        raise ValueError(f"slot is occupied by {other.sku or other.id}")
    d = dict(card.details or {})
    d.setdefault("location_history", []).append({"from": [card.box, card.row, card.position], "to": [box, row, position],
                                                 "reason": reason, "at": __import__("time").time()})
    card.box, card.row, card.position = box, row, position
    card.divider = (position - 1) // max(1, layout["divider_every"]) + 1
    card.details = d
    db.update_card(card)
    return {"id": card.id, "sku": card.sku, "box": box, "row": row, "position": position, "divider": card.divider}


def remove(db, card_id: str, reason: str | None, note: str | None = None) -> dict:
    """Mark a card as no longer in storage (reason None restores it). The slot stays reserved."""
    card = db.get_card(card_id)
    if not card:
        raise KeyError("card not found")
    d = dict(card.details or {})
    if reason is None:
        if d.get("removed"):
            d.setdefault("location_history", []).append({"restored": d.pop("removed"), "at": __import__("time").time()})
    else:
        if reason not in REMOVE_REASONS:
            raise ValueError(f"reason must be one of {REMOVE_REASONS}")
        d["removed"] = {"reason": reason, "note": note, "at": __import__("time").time(),
                        "slot": [card.box, card.row, card.position]}
    card.details = d
    db.update_card(card)
    return {"id": card.id, "sku": card.sku, "removed": d.get("removed")}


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
