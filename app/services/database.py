"""
Database Service

SQLite-based persistence for sessions and cards.
"""

import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.models.card import (
    Card, CardStatus, Condition, Identification, GradingAssessment, CenteringAnalysis
)
from app.models.catalog import CatalogEntry
from app.models.session import Session, BulkSettings


class DatabaseService:
    """SQLite database for persisting sessions and cards."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or Path("data/scanner.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_conn(self):
        """Get a database connection with row factory."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # Additive columns. A backup of the DB file is taken before any is added.
    CARD_MIGRATIONS = [
        ("centering", "TEXT"),
        ("confirmed", "INTEGER DEFAULT 0"),
        ("ebay_sku", "TEXT"),
        ("ebay_listing_id", "TEXT"),
        ("ebay_offer_id", "TEXT"),
        ("ebay_status", "TEXT DEFAULT 'not_listed'"),
        ("ebay_error", "TEXT"),
        ("ebay_image_urls", "TEXT"),
        ("back_filename", "TEXT"),
        ("back_path", "TEXT"),
        ("pair_status", "TEXT DEFAULT 'unpaired'"),
        ("pair_method", "TEXT"),
        ("approved", "INTEGER DEFAULT 0"),
        ("inventory_uuid", "TEXT"),
        ("sku", "TEXT"),
        ("batch_id", "TEXT"),
        ("scan_seq", "INTEGER"),
        ("box", "INTEGER"),
        ("row_num", "INTEGER"),
        ("position", "INTEGER"),
        ("divider", "INTEGER"),
        ("location_provisional", "INTEGER DEFAULT 0"),
        ("details", "TEXT"),
    ]

    # (column, Card attribute) for the inventory/detail columns, handled generically.
    EXTRA = [("inventory_uuid", "inventory_uuid"), ("sku", "sku"), ("batch_id", "batch_id"),
             ("scan_seq", "scan_seq"), ("box", "box"), ("row_num", "row"), ("position", "position"),
             ("divider", "divider"), ("location_provisional", "location_provisional"), ("details", "details")]

    @staticmethod
    def _extra_value(card, attr):
        v = getattr(card, attr)
        if attr == "details":
            return json.dumps(v or {})
        if attr == "location_provisional":
            return 1 if v else 0
        return v

    def _backup_before_migration(self, conn) -> Optional[Path]:
        """Copy the DB file aside if a migration is about to change it."""
        cols = {r[1] for r in conn.execute("PRAGMA table_info(cards)")}
        if not cols:  # fresh database
            return None
        missing = [c for c, _ in self.CARD_MIGRATIONS if c not in cols]
        if not missing:
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = self.db_path.with_name(f"{self.db_path.name}.bak-{stamp}")
        src = sqlite3.connect(str(self.db_path))
        try:
            with sqlite3.connect(str(dest)) as out:
                src.backup(out)
        finally:
            src.close()
        print(f"Database backup before migration ({', '.join(missing)}): {dest}")
        return dest

    def _init_db(self):
        """Initialize database schema."""
        if self.db_path.exists():
            with self._get_conn() as conn:
                self.last_backup = self._backup_before_migration(conn)
        else:
            self.last_backup = None
        with self._get_conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    folder TEXT,
                    bulk_settings TEXT,
                    total_scanned INTEGER DEFAULT 0,
                    total_identified INTEGER DEFAULT 0,
                    total_matched INTEGER DEFAULT 0,
                    total_errors INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS cards (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    path TEXT NOT NULL,
                    status TEXT DEFAULT 'pending',
                    identification TEXT,
                    catalog_entry TEXT,
                    condition TEXT DEFAULT 'NM',
                    quantity INTEGER DEFAULT 1,
                    price_cents INTEGER,
                    grading_assessment TEXT,
                    error TEXT,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_cards_session_id ON cards(session_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_created_at ON sessions(created_at);
            """)

            for col_name, col_type in self.CARD_MIGRATIONS:
                try:
                    conn.execute(f"ALTER TABLE cards ADD COLUMN {col_name} {col_type}")
                except sqlite3.OperationalError:
                    pass  # Column already exists

            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_cards_uuid ON cards(inventory_uuid)")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_cards_sku ON cards(sku)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_batch ON cards(batch_id, scan_seq)")
            conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS pricing_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, card_id TEXT, source TEXT, printing TEXT,
                    market_cents INTEGER, suggested_cents INTEGER, expected_net_cents INTEGER,
                    strategy TEXT, retrieved_at TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)
            """)

            # Images that could not be paired with certainty. Never auto-assigned.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS quarantine (
                    id TEXT PRIMARY KEY,
                    session_id TEXT,
                    batch_dir TEXT,
                    files TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    resolved INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Audit trail of every external (eBay) operation attempted.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS external_ops (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    card_id TEXT,
                    environment TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Create image hash cache table for learned identifications
            conn.execute("""
                CREATE TABLE IF NOT EXISTS image_hashes (
                    hash TEXT PRIMARY KEY,
                    identification TEXT NOT NULL,
                    catalog_entry TEXT,
                    source_card_id TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Create queued images table for file watcher
            conn.execute("""
                CREATE TABLE IF NOT EXISTS queued_images (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    path TEXT UNIQUE NOT NULL,
                    detected_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    batch_hint TEXT,
                    status TEXT DEFAULT 'queued'
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_queued_status ON queued_images(status)")

            # Grading reservations (milestone 9): a table of their own, so no job, edit or
            # reprocessing that rewrites a card row can drop one; only release() removes it.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS grading_reservations (
                    card_id TEXT PRIMARY KEY,
                    reserved_at REAL NOT NULL,
                    note TEXT,
                    source TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS grading_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    card_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    at REAL NOT NULL,
                    note TEXT,
                    source TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_grading_events_card ON grading_events(card_id, id)")
            # Milestone 10: human-verified centering reference measurements (calibration). Their
            # own table, like reservations: reprocessing, re-measurement and upgrades rewrite card
            # rows and detail keys, never this. data holds guides, image geometry and ratios.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS centering_references (
                    card_id TEXT NOT NULL,
                    side TEXT NOT NULL,
                    image_sha256 TEXT,
                    split TEXT NOT NULL,
                    verified_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    data TEXT NOT NULL,
                    PRIMARY KEY (card_id, side)
                )
            """)
            # milestone 11: change tracking for caches (updated_at has one-second resolution). Each card
            # row carries a revision that every update raises; data_version counts all card changes.
            try:
                conn.execute("ALTER TABLE cards ADD COLUMN rev INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            conn.execute("CREATE TABLE IF NOT EXISTS data_version (name TEXT PRIMARY KEY, n INTEGER NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO data_version (name, n) VALUES ('cards', 0)")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS cards_rev_update AFTER UPDATE ON cards WHEN NEW.rev = OLD.rev
                            BEGIN UPDATE cards SET rev = OLD.rev + 1 WHERE id = NEW.id;
                                  UPDATE data_version SET n = n + 1 WHERE name = 'cards'; END""")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS cards_rev_insert AFTER INSERT ON cards
                            BEGIN UPDATE data_version SET n = n + 1 WHERE name = 'cards'; END""")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS cards_rev_delete AFTER DELETE ON cards
                            BEGIN UPDATE data_version SET n = n + 1 WHERE name = 'cards'; END""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_slot ON cards(box, row_num, position)")
            conn.execute("CREATE TABLE IF NOT EXISTS calibration_registry (batch_id TEXT PRIMARY KEY, registered_at REAL NOT NULL)")
        self._migrate_set_aside_decisions()
        self._migrate_reference_groups()

    def register_calibration_batch(self, batch_id: str) -> None:
        import time as _t
        with self._get_conn() as conn:
            conn.execute("INSERT OR IGNORE INTO calibration_registry (batch_id, registered_at) VALUES (?, ?)", (batch_id, _t.time()))

    def is_calibration_batch(self, batch_id: str) -> bool:
        with self._get_conn() as conn:
            return conn.execute("SELECT 1 FROM calibration_registry WHERE batch_id=?", (batch_id,)).fetchone() is not None

    def cards_version(self) -> int:
        """Counter raised by every card insert, update and delete (triggers)."""
        with self._get_conn() as conn:
            r = conn.execute("SELECT n FROM data_version WHERE name='cards'").fetchone()
        return int(r[0]) if r else 0

    def card_revisions(self) -> list[tuple]:
        """(id, rev) of every card, in storage order."""
        with self._get_conn() as conn:
            return [(r[0], r[1]) for r in conn.execute("SELECT id, rev FROM cards ORDER BY rowid")]

    def get_cards_by_ids(self, ids: list[str]) -> list[Card]:
        out = []
        with self._get_conn() as conn:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                out += [self._row_to_card(r) for r in conn.execute(
                    f"SELECT * FROM cards WHERE id IN ({','.join('?' * len(chunk))})", chunk)]
        return out

    # Session operations

    def create_session(self, session: Session) -> Session:
        """Create a new session. Milestone 10: a calibration scan can never become inventory,
        whichever path asks (CalibrationIsolationError)."""
        from app.services import calscan
        calscan.assert_not_calibration(session.id, session.folder, [c.path for c in (session.cards or [])])
        for name in {session.id, Path(session.folder).name if session.folder else None} - {None}:
            if self.is_calibration_batch(name):     # this database's own record (fail closed)
                raise calscan.CalibrationIsolationError(f"{name} is a calibration scan and can never become inventory")
        with self._get_conn() as conn:
            conn.execute("""
                INSERT INTO sessions (id, folder, bulk_settings, total_scanned,
                    total_identified, total_matched, total_errors)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                session.id,
                session.folder,
                session.bulk_settings.model_dump_json(),
                session.total_scanned,
                session.total_identified,
                session.total_matched,
                session.total_errors,
            ))

            # Insert cards
            for idx, card in enumerate(session.cards):
                self._insert_card(conn, session.id, card, idx)

        return session

    def get_session(self, session_id: str) -> Optional[Session]:
        """Get a session by ID."""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()

            if not row:
                return None

            # Get cards
            card_rows = conn.execute(
                "SELECT * FROM cards WHERE session_id = ? ORDER BY sort_order",
                (session_id,)
            ).fetchall()

            cards = [self._row_to_card(r) for r in card_rows]

            return Session(
                id=row["id"],
                folder=row["folder"],
                cards=cards,
                bulk_settings=BulkSettings.model_validate_json(row["bulk_settings"]) if row["bulk_settings"] else BulkSettings(),
                total_scanned=row["total_scanned"],
                total_identified=row["total_identified"],
                total_matched=row["total_matched"],
                total_errors=row["total_errors"],
            )

    def update_session(self, session: Session) -> Session:
        """Update an existing session."""
        with self._get_conn() as conn:
            conn.execute("""
                UPDATE sessions SET
                    folder = ?,
                    bulk_settings = ?,
                    total_scanned = ?,
                    total_identified = ?,
                    total_matched = ?,
                    total_errors = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (
                session.folder,
                session.bulk_settings.model_dump_json(),
                session.total_scanned,
                session.total_identified,
                session.total_matched,
                session.total_errors,
                session.id,
            ))

        return session

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and all its cards."""
        with self._get_conn() as conn:
            # Delete cards first (foreign key)
            conn.execute("DELETE FROM cards WHERE session_id = ?", (session_id,))
            result = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            return result.rowcount > 0

    def list_sessions(self, limit: int = 50, offset: int = 0) -> list[Session]:
        """List sessions, most recent first."""
        with self._get_conn() as conn:
            rows = conn.execute("""
                SELECT * FROM sessions
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
            """, (limit, offset)).fetchall()

            sessions = []
            for row in rows:
                # Get card count without loading all card data
                card_count = conn.execute(
                    "SELECT COUNT(*) FROM cards WHERE session_id = ?",
                    (row["id"],)
                ).fetchone()[0]

                sessions.append(Session(
                    id=row["id"],
                    folder=row["folder"],
                    cards=[],  # Don't load cards for list view
                    bulk_settings=BulkSettings.model_validate_json(row["bulk_settings"]) if row["bulk_settings"] else BulkSettings(),
                    total_scanned=row["total_scanned"],
                    total_identified=row["total_identified"],
                    total_matched=row["total_matched"],
                    total_errors=row["total_errors"],
                ))
                # Store card count for display
                sessions[-1].total_scanned = card_count

            return sessions

    # Card operations

    def _insert_card(self, conn, session_id: str, card: Card, sort_order: int):
        """Insert a card (internal, uses existing connection)."""
        conn.execute("""
            INSERT INTO cards (id, session_id, filename, path, status, identification,
                catalog_entry, condition, quantity, price_cents, grading_assessment,
                centering, error, sort_order, confirmed, ebay_sku, ebay_listing_id,
                ebay_offer_id, ebay_status, ebay_error, ebay_image_urls,
                back_filename, back_path, pair_status, pair_method, approved """ + "".join(f", {c}" for c, _ in self.EXTRA) + """)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?""" + ", ?" * len(self.EXTRA) + """)
        """, (
            card.id,
            session_id,
            card.filename,
            card.path,
            card.status.value,
            card.identification.model_dump_json() if card.identification else None,
            card.catalog_entry.model_dump_json() if card.catalog_entry else None,
            card.condition.value,
            card.quantity,
            card.price_cents,
            card.grading_assessment.model_dump_json() if card.grading_assessment else None,
            card.centering.model_dump_json() if card.centering else None,
            card.error,
            sort_order,
            1 if card.confirmed else 0,
            card.ebay_sku,
            card.ebay_listing_id,
            card.ebay_offer_id,
            card.ebay_status,
            card.ebay_error,
            json.dumps(card.ebay_image_urls) if card.ebay_image_urls else None,
            card.back_filename,
            card.back_path,
            card.pair_status,
            card.pair_method,
            1 if card.approved else 0,
            *[self._extra_value(card, a) for _, a in self.EXTRA],
        ))

    def add_card(self, session_id: str, card: Card) -> Card:
        """Add a card to a session."""
        with self._get_conn() as conn:
            # Get next sort order
            result = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM cards WHERE session_id = ?",
                (session_id,)
            ).fetchone()
            sort_order = result[0]

            self._insert_card(conn, session_id, card, sort_order)

        return card

    def get_card(self, card_id: str) -> Optional[Card]:
        """Get a card by ID."""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM cards WHERE id = ?", (card_id,)
            ).fetchone()

            if not row:
                return None

            return self._row_to_card(row)

    def merge_details(self, card_id: str, set_keys: Optional[dict] = None, pop_keys=(), guard=None) -> Optional[dict]:
        """Atomically change only the named keys of a card's details (read and write in one
        IMMEDIATE transaction). Background jobs use this so that two jobs on the same card cannot
        overwrite each other's fields with a stale copy (a draft lost to a concurrent condition job
        was the intermittent test failure). guard(details) -> False skips the write.
        Returns the new details, or None when the card is missing or the guard refused."""
        conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT details FROM cards WHERE id = ?", (card_id,)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            d = json.loads(row[0] or "{}")
            if guard is not None and not guard(d):
                conn.execute("ROLLBACK")
                return None
            d.update(set_keys or {})
            for k in pop_keys:
                d.pop(k, None)
            conn.execute("UPDATE cards SET details = ?, updated_at = ? WHERE id = ?",
                         (json.dumps(d, default=str), datetime.now().isoformat(), card_id))
            conn.execute("COMMIT")
            return d
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def update_card(self, card: Card) -> Card:
        """Update an existing card."""
        with self._get_conn() as conn:
            conn.execute("""
                UPDATE cards SET
                    status = ?,
                    identification = ?,
                    catalog_entry = ?,
                    condition = ?,
                    quantity = ?,
                    price_cents = ?,
                    grading_assessment = ?,
                    centering = ?,
                    error = ?,
                    confirmed = ?,
                    ebay_sku = ?,
                    ebay_listing_id = ?,
                    ebay_offer_id = ?,
                    ebay_status = ?,
                    ebay_error = ?,
                    ebay_image_urls = ?,
                    path = ?,
                    back_filename = ?,
                    back_path = ?,
                    pair_status = ?,
                    pair_method = ?,
                    approved = CASE WHEN EXISTS (SELECT 1 FROM grading_reservations r WHERE r.card_id = cards.id)
                                    THEN 0 ELSE ? END,""" + "".join(f" {c} = ?," for c, _ in self.EXTRA) + """
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (
                card.status.value,
                card.identification.model_dump_json() if card.identification else None,
                card.catalog_entry.model_dump_json() if card.catalog_entry else None,
                card.condition.value,
                card.quantity,
                card.price_cents,
                card.grading_assessment.model_dump_json() if card.grading_assessment else None,
                card.centering.model_dump_json() if card.centering else None,
                card.error,
                1 if card.confirmed else 0,
                card.ebay_sku,
                card.ebay_listing_id,
                card.ebay_offer_id,
                card.ebay_status,
                card.ebay_error,
                json.dumps(card.ebay_image_urls) if card.ebay_image_urls else None,
                card.path,
                card.back_filename,
                card.back_path,
                card.pair_status,
                card.pair_method,
                1 if card.approved else 0,
                *[self._extra_value(card, a) for _, a in self.EXTRA],
                card.id,
            ))
        if card.approved and self.get_reservation(card.id):
            card.approved = False          # reserved for grading: the database refused the approval
        return card

    def delete_card(self, card_id: str) -> bool:
        """Delete a card."""
        with self._get_conn() as conn:
            result = conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
            return result.rowcount > 0

    def get_session_cards(self, session_id: str) -> list[Card]:
        """Get all cards for a session."""
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM cards WHERE session_id = ? ORDER BY sort_order",
                (session_id,)
            ).fetchall()

            return [self._row_to_card(r) for r in rows]

    def bulk_update_cards(self, session_id: str, condition: Optional[Condition] = None,
                          price_percent: Optional[int] = None) -> int:
        """Bulk update cards in a session."""
        updated = 0
        with self._get_conn() as conn:
            if condition:
                result = conn.execute(
                    "UPDATE cards SET condition = ?, approved = 0, details = json_set(COALESCE(details, '{}'), "
                    "'$.condition_reviewed', json('true')), updated_at = CURRENT_TIMESTAMP WHERE session_id = ?",
                    (condition.value, session_id)
                )
                updated = result.rowcount

            if price_percent is not None:
                # Update prices based on market price
                rows = conn.execute(
                    "SELECT id, catalog_entry FROM cards WHERE session_id = ? AND catalog_entry IS NOT NULL",
                    (session_id,)
                ).fetchall()

                for row in rows:
                    entry = CatalogEntry.model_validate_json(row["catalog_entry"])
                    if entry.market_price:
                        price_cents = int(entry.market_price * price_percent)
                        conn.execute(
                            "UPDATE cards SET price_cents = ?, approved = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                            (price_cents, row["id"])
                        )
                        updated += 1

        return updated

    def _row_to_card(self, row: sqlite3.Row) -> Card:
        """Convert a database row to a Card object."""
        # Parse eBay image URLs from JSON
        ebay_image_urls = []
        if "ebay_image_urls" in row.keys() and row["ebay_image_urls"]:
            try:
                ebay_image_urls = json.loads(row["ebay_image_urls"])
            except (json.JSONDecodeError, TypeError):
                ebay_image_urls = []

        keys = set(row.keys())

        def col(name, default=None):
            # sqlite3.Row has no .get(); the previous code crashed on every read.
            return row[name] if name in keys and row[name] is not None else default

        return Card(
            id=row["id"],
            filename=row["filename"],
            path=row["path"],
            status=CardStatus(row["status"]),
            identification=Identification.model_validate_json(row["identification"]) if row["identification"] else None,
            catalog_entry=CatalogEntry.model_validate_json(row["catalog_entry"]) if row["catalog_entry"] else None,
            condition=Condition(row["condition"]),
            quantity=row["quantity"],
            price_cents=row["price_cents"],
            grading_assessment=GradingAssessment.model_validate_json(row["grading_assessment"]) if row["grading_assessment"] else None,
            centering=CenteringAnalysis.model_validate_json(row["centering"]) if row["centering"] else None,
            error=row["error"],
            confirmed=bool(row["confirmed"]) if row["confirmed"] is not None else False,
            ebay_sku=col("ebay_sku"),
            ebay_listing_id=col("ebay_listing_id"),
            ebay_offer_id=col("ebay_offer_id"),
            ebay_status=col("ebay_status", "not_listed"),
            ebay_error=col("ebay_error"),
            ebay_image_urls=ebay_image_urls,
            back_filename=col("back_filename"),
            back_path=col("back_path"),
            pair_status=col("pair_status", "unpaired"),
            pair_method=col("pair_method"),
            approved=bool(col("approved", 0)),
            inventory_uuid=col("inventory_uuid"),
            sku=col("sku"),
            batch_id=col("batch_id"),
            scan_seq=col("scan_seq"),
            box=col("box"),
            row=col("row_num"),
            position=col("position"),
            divider=col("divider"),
            location_provisional=bool(col("location_provisional", 0)),
            details=json.loads(col("details") or "{}"),
        )

    def get_processed_image_paths(self) -> dict[str, str]:
        """
        Get all CONFIRMED image paths mapped to their session IDs.

        Only returns cards that have been confirmed by the user.

        Returns:
            Dict mapping image path -> session_id
        """
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT path, session_id FROM cards WHERE confirmed = 1"
            ).fetchall()

            return {row["path"]: row["session_id"] for row in rows}

    def confirm_card(self, card_id: str) -> bool:
        """Mark a card as confirmed."""
        with self._get_conn() as conn:
            result = conn.execute(
                "UPDATE cards SET confirmed = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (card_id,)
            )
            return result.rowcount > 0

    def confirm_all_cards(self, session_id: str) -> int:
        """Confirm all cards in a session. Returns count of confirmed cards."""
        with self._get_conn() as conn:
            result = conn.execute(
                "UPDATE cards SET confirmed = 1, updated_at = CURRENT_TIMESTAMP WHERE session_id = ?",
                (session_id,)
            )
            return result.rowcount

    def store_image_hash(
        self,
        image_hash: str,
        identification: Identification,
        catalog_entry: Optional[CatalogEntry] = None,
        source_card_id: Optional[str] = None
    ) -> None:
        """Store an image hash with its confirmed identification."""
        with self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO image_hashes (hash, identification, catalog_entry, source_card_id)
                VALUES (?, ?, ?, ?)
            """, (
                image_hash,
                identification.model_dump_json(),
                catalog_entry.model_dump_json() if catalog_entry else None,
                source_card_id,
            ))

    def get_identification_by_hash(self, image_hash: str) -> Optional[tuple[Identification, Optional[CatalogEntry]]]:
        """Look up a cached identification by image hash."""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT identification, catalog_entry FROM image_hashes WHERE hash = ?",
                (image_hash,)
            ).fetchone()

            if not row:
                return None

            identification = Identification.model_validate_json(row["identification"])
            catalog_entry = None
            if row["catalog_entry"]:
                catalog_entry = CatalogEntry.model_validate_json(row["catalog_entry"])

            return (identification, catalog_entry)

    def get_all_cards(
        self,
        status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Card]:
        """
        Get all cards across all sessions.

        Args:
            status: Filter by status (matched, review, error, etc.)
            limit: Max cards to return
            offset: Pagination offset

        Returns:
            List of Card objects
        """
        with self._get_conn() as conn:
            if status:
                rows = conn.execute(
                    """SELECT * FROM cards
                       WHERE status = ?
                       ORDER BY updated_at DESC
                       LIMIT ? OFFSET ?""",
                    (status, limit, offset)
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM cards
                       ORDER BY updated_at DESC
                       LIMIT ? OFFSET ?""",
                    (limit, offset)
                ).fetchall()

            return [self._row_to_card(row) for row in rows]

    def get_card_count(self, status: Optional[str] = None) -> int:
        """Get total card count, optionally filtered by status."""
        with self._get_conn() as conn:
            if status:
                result = conn.execute(
                    "SELECT COUNT(*) FROM cards WHERE status = ?",
                    (status,)
                ).fetchone()
            else:
                result = conn.execute("SELECT COUNT(*) FROM cards").fetchone()

            return result[0]

    def get_collection_stats(self) -> dict:
        """Get statistics for the collection view."""
        with self._get_conn() as conn:
            total = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            matched = conn.execute(
                "SELECT COUNT(*) FROM cards WHERE status = 'matched'"
            ).fetchone()[0]
            review = conn.execute(
                "SELECT COUNT(*) FROM cards WHERE status = 'review'"
            ).fetchone()[0]
            error = conn.execute(
                "SELECT COUNT(*) FROM cards WHERE status = 'error'"
            ).fetchone()[0]

            # Get total value of matched cards
            value_result = conn.execute(
                """SELECT SUM(price_cents) FROM cards
                   WHERE status = 'matched' AND price_cents IS NOT NULL"""
            ).fetchone()
            total_value_cents = value_result[0] or 0

            return {
                "total": total,
                "matched": matched,
                "review": review,
                "error": error,
                "total_value_cents": total_value_cents,
            }

    # Queued images operations (for file watcher)

    def add_queued_image(self, path: str, filename: str, batch_hint: Optional[str] = None) -> str:
        """Add an image to the queue. Returns the generated ID."""
        import uuid
        image_id = str(uuid.uuid4())[:8]
        with self._get_conn() as conn:
            try:
                conn.execute("""
                    INSERT INTO queued_images (id, filename, path, batch_hint)
                    VALUES (?, ?, ?, ?)
                """, (image_id, filename, path, batch_hint))
                return image_id
            except sqlite3.IntegrityError:
                # Already exists (path is unique)
                return ""

    def get_queued_images(self, status: str = 'queued') -> list[dict]:
        """Get queued images by status."""
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM queued_images WHERE status = ? ORDER BY detected_at DESC",
                (status,)
            ).fetchall()
            return [dict(row) for row in rows]

    def get_queued_count(self, status: str = 'queued') -> int:
        """Get count of queued images."""
        with self._get_conn() as conn:
            result = conn.execute(
                "SELECT COUNT(*) FROM queued_images WHERE status = ?",
                (status,)
            ).fetchone()
            return result[0]

    def update_queued_status(self, path: str, status: str) -> bool:
        """Update the status of a queued image."""
        with self._get_conn() as conn:
            result = conn.execute(
                "UPDATE queued_images SET status = ? WHERE path = ?",
                (status, path)
            )
            return result.rowcount > 0

    def remove_queued_image(self, path: str) -> bool:
        """Remove an image from the queue."""
        with self._get_conn() as conn:
            result = conn.execute(
                "DELETE FROM queued_images WHERE path = ?",
                (path,)
            )
            return result.rowcount > 0

    def is_image_queued_or_processed(self, path: str) -> bool:
        """Check if an image is already queued or has been processed (confirmed card)."""
        with self._get_conn() as conn:
            # Check queued_images table
            queued = conn.execute(
                "SELECT 1 FROM queued_images WHERE path = ?",
                (path,)
            ).fetchone()
            if queued:
                return True

            # Check cards table (confirmed = processed)
            processed = conn.execute(
                "SELECT 1 FROM cards WHERE path = ? AND confirmed = 1",
                (path,)
            ).fetchone()
            return processed is not None


    # Settings -------------------------------------------------------------

    def get_setting(self, key: str, default=None):
        with self._get_conn() as conn:
            r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(r["value"]) if r else default

    def set_setting(self, key: str, value) -> None:
        with self._get_conn() as conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value)))

    def add_pricing_history(self, card_id: str, rec: dict) -> None:
        with self._get_conn() as conn:
            conn.execute(
                "INSERT INTO pricing_history (card_id, source, printing, market_cents, suggested_cents, "
                "expected_net_cents, strategy, retrieved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (card_id, rec.get("source"), rec.get("printing"), rec.get("market_cents"),
                 rec.get("suggested_cents"), rec.get("expected_net_cents"), rec.get("strategy"),
                 rec.get("retrieved_at")))

    # Quarantine (uncertain pairing) -------------------------------------

    def add_quarantine(self, item_id: str, session_id: Optional[str], batch_dir: str,
                       files: list[str], reason: str) -> None:
        with self._get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO quarantine (id, session_id, batch_dir, files, reason) "
                "VALUES (?, ?, ?, ?, ?)",
                (item_id, session_id, batch_dir, json.dumps(files), reason),
            )

    def list_quarantine(self, session_id: Optional[str] = None, include_resolved: bool = False) -> list[dict]:
        q = "SELECT * FROM quarantine WHERE 1=1"
        args: list = []
        if session_id:
            q += " AND session_id = ?"
            args.append(session_id)
        if not include_resolved:
            q += " AND resolved = 0"
        with self._get_conn() as conn:
            rows = conn.execute(q + " ORDER BY created_at, id", args).fetchall()
        return [{**dict(r), "files": json.loads(r["files"])} for r in rows]

    # Grading reservations ----------------------------------------------

    def _migrate_set_aside_decisions(self) -> int:
        """Milestone 9 first stored a reservation as details.grading_decision = set_aside, which
        any later decision overwrote. Each such card becomes a row in grading_reservations (with
        a 'migrated' event), its approval is withdrawn and the old key removed. Idempotent; the
        database file is backed up first when there is anything to migrate."""
        import time as _t
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT id, details FROM cards WHERE json_extract(details, '$.grading_decision.action') = 'set_aside' "
                "AND id NOT IN (SELECT card_id FROM grading_reservations)").fetchall()
            stale = conn.execute(
                "SELECT id FROM cards WHERE json_extract(details, '$.grading_decision.action') = 'set_aside' "
                "AND id IN (SELECT card_id FROM grading_reservations)").fetchall()
        if not rows and not stale:
            return 0
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = self.db_path.with_name(f"{self.db_path.name}.bak-{stamp}-reservations")
        src = sqlite3.connect(str(self.db_path))
        try:
            with sqlite3.connect(str(dest)) as out:
                src.backup(out)
        finally:
            src.close()
        print(f"Database backup before migrating grading reservations: {dest}")
        now = _t.time()
        with self._get_conn() as conn:
            for r in rows:
                dec = (json.loads(r["details"] or "{}").get("grading_decision") or {})
                conn.execute("INSERT OR IGNORE INTO grading_reservations (card_id, reserved_at, note, source) VALUES (?, ?, ?, ?)",
                             (r["id"], float(dec.get("at") or now), dec.get("note"), "migrated"))
                conn.execute("INSERT INTO grading_events (card_id, event, at, note, source) VALUES (?, 'migrated', ?, ?, 'migration')",
                             (r["id"], now, "reservation from the earlier set_aside decision"))
            for r in list(rows) + list(stale):
                conn.execute("UPDATE cards SET approved = 0, details = json_remove(details, '$.grading_decision') WHERE id = ?",
                             (r["id"],))
        self.last_reservation_backup = dest
        return len(rows)

    # Centering reference measurements (calibration)
    def _migrate_reference_groups(self) -> int:
        """Calibration references are split by physical card (group), not by scan: the front,
        the back and every rescan of one card must be in the same split, or tuning on one of
        them leaks into the validation of another. Adds the group column, gives references
        without a group the default group of their card (calibration.group_key), and puts any
        group whose references sit in both splits into development (some of it may already have
        been used for tuning), recording the change in the reference."""
        import json as _j
        from app.services import calibration as _cal
        with self._get_conn() as conn:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(centering_references)")]
            if "group_key" not in cols:
                conn.execute("ALTER TABLE centering_references ADD COLUMN group_key TEXT")
            rows = conn.execute("SELECT card_id, side, data, group_key FROM centering_references").fetchall()
            changed = 0
            for r in rows:
                if r["group_key"]:
                    continue
                ref = _j.loads(r["data"])
                c = conn.execute("SELECT catalog_entry FROM cards WHERE id = ?", (r["card_id"],)).fetchone()
                pid = (_j.loads(c["catalog_entry"] or "{}") or {}).get("product_id") if c else None
                key, src = _cal.group_key(r["card_id"], pid, ref.get("group") if ref.get("group_source") == "manual" else None)
                ref.update(group=key, group_source=src)
                conn.execute("UPDATE centering_references SET group_key = ?, data = ? WHERE card_id = ? AND side = ?",
                             (key, _j.dumps(ref), r["card_id"], r["side"]))
                changed += 1
            for g in [x[0] for x in conn.execute("SELECT group_key FROM centering_references GROUP BY group_key "
                                                 "HAVING COUNT(DISTINCT split) > 1")]:
                for r in conn.execute("SELECT card_id, side, data, split FROM centering_references WHERE group_key = ?", (g,)).fetchall():
                    if r["split"] == "development":
                        continue
                    ref = _j.loads(r["data"])
                    ref.update(split="development", split_changed={"from": r["split"], "reason": "group was in both splits"})
                    conn.execute("UPDATE centering_references SET split = 'development', data = ? WHERE card_id = ? AND side = ?",
                                 (_j.dumps(ref), r["card_id"], r["side"]))
                    changed += 1
        return changed

    def put_reference(self, ref: dict) -> None:
        import json as _j
        import time as _t
        now = _t.time()
        with self._get_conn() as conn:
            conn.execute("INSERT INTO centering_references (card_id, side, image_sha256, split, verified_at, updated_at, data, group_key) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(card_id, side) DO UPDATE SET image_sha256 = excluded.image_sha256, "
                         "split = excluded.split, verified_at = excluded.verified_at, updated_at = ?, data = excluded.data, "
                         "group_key = excluded.group_key",
                         (ref["card_id"], ref["side"], ref.get("image_sha256"), ref["split"], ref.get("verified_at") or now, now,
                          _j.dumps(ref), ref.get("group"), now))

    def group_splits(self, group: str, exclude: Optional[tuple] = None) -> set:
        """Splits used by a group's references (other than exclude = (card_id, side))."""
        with self._get_conn() as conn:
            rows = conn.execute("SELECT card_id, side, split FROM centering_references WHERE group_key = ?", (group,)).fetchall()
        return {r["split"] for r in rows if not exclude or (r["card_id"], r["side"]) != tuple(exclude)}

    def set_group_split(self, group: str, split: str, reason: str) -> int:
        """Move every reference of a group to one split (the group moves as a whole)."""
        import json as _j
        n = 0
        with self._get_conn() as conn:
            for r in conn.execute("SELECT card_id, side, data, split FROM centering_references WHERE group_key = ?", (group,)).fetchall():
                if r["split"] == split:
                    continue
                ref = _j.loads(r["data"])
                ref.update(split=split, split_changed={"from": r["split"], "reason": reason})
                conn.execute("UPDATE centering_references SET split = ?, data = ? WHERE card_id = ? AND side = ?",
                             (split, _j.dumps(ref), r["card_id"], r["side"]))
                n += 1
        return n

    def reference_group_conflicts(self) -> list[str]:
        """Groups with references in more than one split (must always be empty)."""
        with self._get_conn() as conn:
            return [r[0] for r in conn.execute("SELECT group_key FROM centering_references GROUP BY group_key "
                                               "HAVING COUNT(DISTINCT split) > 1")]

    def get_reference(self, card_id: str, side: str) -> Optional[dict]:
        import json as _j
        with self._get_conn() as conn:
            r = conn.execute("SELECT data FROM centering_references WHERE card_id = ? AND side = ?", (card_id, side)).fetchone()
        return _j.loads(r["data"]) if r else None

    def references(self, split: Optional[str] = None) -> list[dict]:
        import json as _j
        q, args = "SELECT data FROM centering_references", ()
        if split:
            q, args = q + " WHERE split = ?", (split,)
        with self._get_conn() as conn:
            return [_j.loads(r["data"]) for r in conn.execute(q + " ORDER BY verified_at", args)]

    def delete_reference(self, card_id: str, side: str) -> bool:
        with self._get_conn() as conn:
            return conn.execute("DELETE FROM centering_references WHERE card_id = ? AND side = ?", (card_id, side)).rowcount > 0

    def get_reservation(self, card_id: str) -> Optional[dict]:
        with self._get_conn() as conn:
            r = conn.execute("SELECT * FROM grading_reservations WHERE card_id = ?", (card_id,)).fetchone()
        return dict(r) if r else None

    def reservations(self) -> dict:
        with self._get_conn() as conn:
            return {r["card_id"]: dict(r) for r in conn.execute("SELECT * FROM grading_reservations")}

    def grading_event(self, card_id: str, event: str, note: Optional[str] = None, source: Optional[str] = None) -> None:
        import time as _t
        with self._get_conn() as conn:
            conn.execute("INSERT INTO grading_events (card_id, event, at, note, source) VALUES (?, ?, ?, ?, ?)",
                         (card_id, event, _t.time(), note, source))

    def reserve_for_grading(self, card_id: str, note: Optional[str] = None, source: Optional[str] = None) -> bool:
        """Reserve (idempotent). Withdraws any listing approval in the same transaction.
        Returns True when a new reservation was created."""
        import time as _t
        now = _t.time()
        with self._get_conn() as conn:
            cur = conn.execute("INSERT OR IGNORE INTO grading_reservations (card_id, reserved_at, note, source) VALUES (?, ?, ?, ?)",
                               (card_id, now, note, source))
            created = cur.rowcount == 1
            conn.execute("UPDATE cards SET approved = 0 WHERE id = ?", (card_id,))
            conn.execute("INSERT INTO grading_events (card_id, event, at, note, source) VALUES (?, ?, ?, ?, ?)",
                         (card_id, "reserved" if created else "reserve_repeated", now, note, source))
        return created

    def release_reservation(self, card_id: str, event: str = "released", note: Optional[str] = None,
                            source: Optional[str] = None) -> bool:
        """The only way a reservation is removed. Returns True when one existed."""
        import time as _t
        with self._get_conn() as conn:
            cur = conn.execute("DELETE FROM grading_reservations WHERE card_id = ?", (card_id,))
            if cur.rowcount:
                conn.execute("INSERT INTO grading_events (card_id, event, at, note, source) VALUES (?, ?, ?, ?, ?)",
                             (card_id, event, _t.time(), note, source))
            return cur.rowcount > 0

    def grading_events(self, card_id: str) -> list[dict]:
        with self._get_conn() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT event, at, note, source FROM grading_events WHERE card_id = ? ORDER BY id", (card_id,))]

    # Approval -----------------------------------------------------------

    def set_approved(self, card_ids: list[str], approved: bool) -> int:
        if not card_ids:
            return 0
        marks = ",".join("?" * len(card_ids))
        with self._get_conn() as conn:
            cur = conn.execute(
                f"UPDATE cards SET approved = CASE WHEN EXISTS (SELECT 1 FROM grading_reservations r "
                f"WHERE r.card_id = cards.id) THEN 0 ELSE ? END, updated_at = CURRENT_TIMESTAMP WHERE id IN ({marks})",
                [1 if approved else 0, *card_ids],
            )
            return cur.rowcount

    # External operation audit --------------------------------------------

    def log_external_op(self, card_id: Optional[str], environment: str, operation: str,
                        status: str, detail: Optional[str] = None) -> None:
        with self._get_conn() as conn:
            conn.execute(
                "INSERT INTO external_ops (card_id, environment, operation, status, detail) "
                "VALUES (?, ?, ?, ?, ?)",
                (card_id, environment, operation, status, (detail or "")[:2000]),
            )

    def list_external_ops(self, card_id: Optional[str] = None) -> list[dict]:
        with self._get_conn() as conn:
            if card_id:
                rows = conn.execute("SELECT * FROM external_ops WHERE card_id = ? ORDER BY id", (card_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM external_ops ORDER BY id").fetchall()
        return [dict(r) for r in rows]


# Singleton instance
_db_service: Optional[DatabaseService] = None


def get_database() -> DatabaseService:
    """Get or create the database service singleton."""
    global _db_service
    if _db_service is None:
        env = os.getenv("SCANNER_DB_PATH")   # e.g. the synthetic demo inventory (scripts/demo_fixtures.py)
        _db_service = DatabaseService(Path(env) if env else None)
    return _db_service
