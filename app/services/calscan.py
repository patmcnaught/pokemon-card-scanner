"""
Physical calibration scans (milestone 10): scan real cards to measure identification,
centering, condition and repeatability without touching inventory.

Isolation (every layer, so one failure cannot leak a batch into inventory):
- A calibration scan is started with POST /api/calscan/start; the Windows scan server's batch
  id is registered in the calibration store (its own SQLite file and folder, CALIBRATION_DIR,
  default `<folder of the inventory database>/calibration`, outside Git) before the batch can
  finish, plus a plain-text registry line.
- The transfer job pulls registered batches into the calibration folder (never the inventory
  scan folder), writes a marker file into it and queues calibration processing, never `ingest`.
- `Processing.ingest` skips calibration batches, and the inventory database refuses to create
  a session from a registered batch id, from a folder inside the calibration folder or from a
  folder carrying the marker (`DatabaseService.create_session`), whichever path asks.
- Calibration cards get temporary ids `cal-<batch id>-<scan position>`: no SKU, no storage
  slot (the slot counter is never read or advanced), no price, no draft, no eBay record; they
  exist only in the calibration store, which no inventory, listing or eBay code reads.
- Original images are never moved or changed; their SHA-256 from the scanner manifest is
  stored and checked on ingest.

Processing per card: identification (the same recognizer, writing its working files into the
calibration folder), centering-v2 on both sides, condition measurements without a model.

Reconciliation (`reconcile`): every calibration card against the inventory records and against
cards seen in earlier calibration runs, one-to-one (Hungarian assignment over the whole set).
Signals: catalog product, set and collector number, front image similarity (SIFT inliers and a
perceptual hash on the deskewed card), and border geometry (eight border widths and the cut
size, compared in both 180 degree orientations). Two copies of one product share the artwork
but not the cut, so geometry decides physical identity; a copy whose borders clearly differ is a
different physical card. Classes: existing (high confidence), possible (needs a person),
unseen, unresolved. Nothing is merged or written to inventory; a person's decisions are stored
in the calibration store and override the automatic result.

Dataset: cards matched to inventory are development; unseen cards (and their repeat scans)
are validation; possible and unresolved cards are excluded until a person resolves them.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

VERSION = "calscan-v2"
MARKER = ".pcs-calibration"
SIFT_SAME = 25            # front SIFT inliers: same artwork
PHASH_NEAR = 18           # perceptual hash distance considered for unidentified cards
# Border geometry, set on real scans (the 22 development cards scanned twice, and three physical
# copies of Mega Gardevoir ex): the same card differs by at most 0.127 mm per border and 0.03 mm
# on average, 0.11 mm in cut size; different copies differ by 0.199 mm or more on some border.
# The match rule passes 22 of 22 same-card pairs and 1 of 462 pairs of different cards.
GEO_MATCH_MAX_MM = 0.13   # match: every compared border within this
GEO_MATCH_MEAN_MM = 0.035 # ... and the mean difference within this
GEO_MIN_MATCH = 4         # ... over at least this many borders
GEO_MIN_HIGH = 5          # borders compared for a high-confidence (automatic) match
GEO_DIFF_MAX_MM = 0.18    # different copy: some border differs by more (with 4 or more compared)
GEO_DIFF_MEAN_MM = 0.08   # ... or the mean difference exceeds this
GEO_DIFF_MM = 0.30        # ... or two borders differ by more than this (any number compared)
CUT_MATCH_MM = 0.12       # card width and height within this for a match
CUT_DIFF_MM = 0.30        # cut size differs by more: a different card

_lock = threading.Lock()


class CalibrationIsolationError(ValueError):
    """A calibration batch was about to become inventory."""


def cal_root() -> Path:
    env = os.getenv("CALIBRATION_DIR")
    if env:
        return Path(env).expanduser()
    db = Path(os.getenv("SCANNER_DB_PATH") or "data/scanner.db").expanduser()
    return db.parent / "calibration"


def sha256_file(path) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


# ------------------------------------------------------------------ store

class CalStore:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or cal_root())
        self.root.mkdir(parents=True, exist_ok=True)
        self.scans = self.root / "scans"
        self.scans.mkdir(exist_ok=True)
        self.path = self.root / "calibration.db"
        with self._conn() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS cal_batches (batch_id TEXT PRIMARY KEY, run INTEGER NOT NULL, label TEXT,
                    expected_sheets INTEGER, registered_at REAL NOT NULL, status TEXT NOT NULL, folder TEXT,
                    transferred_at REAL, ingested_at REAL, reconciled_at REAL, summary TEXT);
                CREATE TABLE IF NOT EXISTS cal_cards (id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, run INTEGER NOT NULL,
                    position INTEGER NOT NULL, status TEXT NOT NULL, front_path TEXT, back_path TEXT, front_sha TEXT,
                    back_sha TEXT, checksums_ok INTEGER, pair_status TEXT, pair_method TEXT, error TEXT, dpi REAL,
                    ident TEXT, centering TEXT, condition TEXT, features TEXT, processed_at REAL);
                CREATE TABLE IF NOT EXISTS cal_reconcile (id TEXT PRIMARY KEY, data TEXT NOT NULL, at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS cal_resolutions (id TEXT PRIMARY KEY, decision TEXT NOT NULL, target TEXT,
                    note TEXT, at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS inv_features (card_id TEXT PRIMARY KEY, key TEXT NOT NULL, data TEXT NOT NULL);
            """)

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # batches
    def register_batch(self, batch_id: str, run: int, label: Optional[str] = None, expected: Optional[int] = None) -> None:
        # milestone 11: a third record in the inventory database itself, so the inventory side still
        # refuses the batch if the calibration folder is ever missing (fail closed). Written first:
        # if it fails, registration fails and the scan is cancelled.
        try:
            from app.services.database import get_database
            db = get_database()
        except Exception:
            db = None
        if db is not None and hasattr(db, "register_calibration_batch"):
            db.register_calibration_batch(batch_id)
        with _lock:
            with open(self.root / "registry.txt", "a") as f:       # redundant record, read by is_calibration
                f.write(f"{batch_id}\n")
            with self._conn() as c:
                c.execute("INSERT OR IGNORE INTO cal_batches (batch_id, run, label, expected_sheets, registered_at, status) "
                          "VALUES (?, ?, ?, ?, ?, 'registered')", (batch_id, int(run), label, expected, time.time()))

    def batch_ids(self) -> set:
        ids = set()
        reg = self.root / "registry.txt"
        if reg.exists():
            ids |= {l.strip() for l in reg.read_text().splitlines() if l.strip()}
        with self._conn() as c:
            ids |= {r[0] for r in c.execute("SELECT batch_id FROM cal_batches")}
        return ids

    def batch(self, batch_id: str) -> Optional[dict]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM cal_batches WHERE batch_id = ?", (batch_id,)).fetchone()
        return _row(r, ("summary",)) if r else None

    def batches(self) -> list[dict]:
        with self._conn() as c:
            return [_row(r, ("summary",)) for r in c.execute("SELECT * FROM cal_batches ORDER BY registered_at")]

    def update_batch(self, batch_id: str, **kw) -> None:
        if "summary" in kw:
            kw["summary"] = json.dumps(kw["summary"], default=float)
        sets = ", ".join(f"{k} = ?" for k in kw)
        with self._conn() as c:
            c.execute(f"UPDATE cal_batches SET {sets} WHERE batch_id = ?", (*kw.values(), batch_id))

    # cards
    def put_card(self, card: dict) -> None:
        cols = ["id", "batch_id", "run", "position", "status", "front_path", "back_path", "front_sha", "back_sha",
                "checksums_ok", "pair_status", "pair_method", "error", "dpi"]
        with self._conn() as c:
            c.execute(f"INSERT OR IGNORE INTO cal_cards ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                      [card.get(k) for k in cols])

    def update_card(self, cid: str, **kw) -> None:
        for k in ("ident", "centering", "condition", "features"):
            if k in kw:
                kw[k] = json.dumps(kw[k], default=float)
        sets = ", ".join(f"{k} = ?" for k in kw)
        with self._conn() as c:
            c.execute(f"UPDATE cal_cards SET {sets} WHERE id = ?", (*kw.values(), cid))

    def card(self, cid: str) -> Optional[dict]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM cal_cards WHERE id = ?", (cid,)).fetchone()
        return _row(r, ("ident", "centering", "condition", "features")) if r else None

    def cards(self, batch_id: Optional[str] = None) -> list[dict]:
        q, a = "SELECT c.* FROM cal_cards c JOIN cal_batches b ON b.batch_id = c.batch_id", ()
        if batch_id:
            q, a = q + " WHERE c.batch_id = ?", (batch_id,)
        with self._conn() as c:
            return [_row(r, ("ident", "centering", "condition", "features"))
                    for r in c.execute(q + " ORDER BY c.run, b.registered_at, c.position", a)]

    # reconciliation and a person's decisions
    def put_reconcile(self, rows: dict) -> None:
        now = time.time()
        with self._conn() as c:
            c.execute("DELETE FROM cal_reconcile")
            c.executemany("INSERT INTO cal_reconcile (id, data, at) VALUES (?, ?, ?)",
                          [(k, json.dumps(v, default=float), now) for k, v in rows.items()])

    def reconcile_rows(self) -> dict:
        with self._conn() as c:
            return {r["id"]: json.loads(r["data"]) for r in c.execute("SELECT * FROM cal_reconcile")}

    def resolve(self, cid: str, decision: Optional[str], target: Optional[str] = None, note: Optional[str] = None) -> None:
        with self._conn() as c:
            if decision is None:
                c.execute("DELETE FROM cal_resolutions WHERE id = ?", (cid,))
            else:
                c.execute("INSERT OR REPLACE INTO cal_resolutions (id, decision, target, note, at) VALUES (?, ?, ?, ?, ?)",
                          (cid, decision, target, note, time.time()))

    def resolutions(self) -> dict:
        with self._conn() as c:
            return {r["id"]: dict(r) for r in c.execute("SELECT * FROM cal_resolutions")}

    def inv_feature(self, card_id: str, key: str) -> Optional[dict]:
        with self._conn() as c:
            r = c.execute("SELECT data FROM inv_features WHERE card_id = ? AND key = ?", (card_id, key)).fetchone()
        return json.loads(r[0]) if r else None

    def put_inv_feature(self, card_id: str, key: str, data: dict) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO inv_features (card_id, key, data) VALUES (?, ?, ?)",
                      (card_id, key, json.dumps(data, default=float)))


def _row(r, json_cols=()) -> dict:
    d = dict(r)
    for k in json_cols:
        if d.get(k):
            d[k] = json.loads(d[k])
    return d


_store: Optional[CalStore] = None


def get_store() -> CalStore:
    global _store
    root = cal_root()
    if _store is None or _store.root != root:
        _store = CalStore(root)
    return _store


# ------------------------------------------------------------------ isolation guard

def is_calibration(batch_id: Optional[str] = None, folder=None) -> bool:
    """True for anything that belongs to a calibration scan: a registered batch id, a folder
    inside the calibration folder, or a folder carrying the calibration marker."""
    root = cal_root()
    if folder:
        f = Path(folder).expanduser()
        try:
            fr = f.resolve()
            if root.exists() and (fr == root.resolve() or root.resolve() in fr.parents):
                return True
        except OSError:
            pass
        if (f / MARKER).exists():
            return True
    if batch_id and _db_registered(batch_id):
        return True
    if batch_id and root.exists():
        reg = root / "registry.txt"
        if reg.exists() and batch_id in {l.strip() for l in reg.read_text().splitlines()}:
            return True
        if (root / "calibration.db").exists():
            return batch_id in get_store().batch_ids()
    return False


def _db_registered(batch_id: str) -> bool:
    """The inventory database's own record of calibration batch ids (milestone 11)."""
    try:
        import app.services.database as dbmod
        db = dbmod._db_service
    except Exception:
        return False
    return bool(db is not None and hasattr(db, "is_calibration_batch") and db.is_calibration_batch(batch_id))


def assert_not_calibration(session_id: str, folder=None, paths=()) -> None:
    """Refuse a would-be inventory session that is (or contains images of) a calibration scan:
    by session id, by folder, by the folder's name (the batch id, wherever the folder is), and
    by the folder of every image."""
    names = {session_id}
    if folder:
        names.add(Path(folder).name)
    names |= {Path(p).parent.name for p in paths if p}
    if any(is_calibration(n) for n in names) or is_calibration(None, folder) or \
            any(p and is_calibration(None, Path(p).parent) for p in paths):
        raise CalibrationIsolationError(f"{session_id} is a calibration scan and can never become inventory")


# ------------------------------------------------------------------ processing

class CalProcessing:
    """Job handlers for calibration scans (registered next to the inventory handlers)."""

    def __init__(self, db, queue, pipeline=None, library=None, store: Optional[CalStore] = None):
        self.db, self.q, self.library = db, queue, library
        self._store = store
        self.pipeline = None
        if pipeline is not None:
            # the same recognizer, writing its working files into the calibration folder
            self.pipeline = copy.copy(pipeline)
            self.pipeline.dir = self.store.root / "recognition"

    @property
    def store(self) -> CalStore:
        return self._store or get_store()

    def handlers(self) -> dict:
        return {"cal_ingest": self.cal_ingest, "cal_process": self.cal_process, "cal_reconcile": self.cal_reconcile}

    def cal_ingest(self, folder: str):
        from app.services.jobs import TransientError
        from app.services.pairing import pair_folder
        folder = Path(folder)
        if not folder.exists():
            raise TransientError(f"calibration folder not available: {folder}")
        if not is_calibration(None, folder):
            raise CalibrationIsolationError(f"{folder} is not inside the calibration folder")
        batch_id = folder.name
        b = self.store.batch(batch_id)
        if not b:
            raise CalibrationIsolationError(f"{batch_id} is not a registered calibration batch")
        if self.store.cards(batch_id):
            return {"skipped": "already ingested", "batch": batch_id}
        manifest = json.loads((folder / "manifest.json").read_text())
        shas = {p["file"]: p.get("sha256") for p in manifest.get("pages", [])}
        res = pair_folder(folder, library=self.library, learn=False)
        pairs = {p.key: p for p in res.pairs}
        quar = {q.key: q for q in res.quarantined if q.order is not None}
        n = {"paired": 0, "quarantined": 0, "missing": 0, "checksum_mismatch": 0}
        for sheet in res.sheets:
            pos = sheet.order + 1                    # 1 = the first card fed (physical feed order)
            cid = f"cal-{batch_id}-{pos:04d}"
            card = {"id": cid, "batch_id": batch_id, "run": b["run"], "position": pos, "dpi": manifest.get("dpi")}
            if sheet.status == "paired":
                p = pairs[sheet.key]
                fs, bs = sha256_file(p.front), sha256_file(p.back)
                ok = fs == shas.get(p.front.name) and bs == shas.get(p.back.name)
                n["checksum_mismatch"] += not ok
                card.update(status="paired" if ok else "checksum_mismatch", front_path=str(p.front), back_path=str(p.back),
                            front_sha=fs, back_sha=bs, checksums_ok=int(ok), pair_status=p.status, pair_method=p.method)
                n["paired"] += ok
            elif sheet.status == "quarantined":
                q = quar.get(sheet.key)
                files = [str(f) for f in q.files] if q else []
                card.update(status="quarantined", front_path=files[0] if files else None, pair_status="quarantined",
                            error=q.reason if q else "quarantined")
                n["quarantined"] += 1
            else:
                card.update(status="missing", pair_status="missing", error="scanner skipped this sheet")
                n["missing"] += 1
            self.store.put_card(card)
            if card["status"] == "paired":
                self.q.enqueue("cal_process", cid, priority=0)
        self.store.update_batch(batch_id, status="ingested", ingested_at=time.time(), folder=str(folder),
                                summary={**n, "sheets": len(res.sheets), "pages": len(manifest.get("pages", [])),
                                         "scanner_status": manifest.get("status"), "expected_sheets": b.get("expected_sheets"),
                                         "warnings": res.warnings})
        self.q.enqueue("cal_reconcile", "all", priority=-3, force=True)
        return {"batch": batch_id, **n, "sheets": len(res.sheets)}

    def cal_process(self, target: str):
        import cv2
        from app.services import centering, print_layout
        from app.services import condition as cond
        from app.services.card_visual import crop_card
        from app.services.visual_match import phash
        cid, _, flag = target.partition("|")
        c = self.store.card(cid)
        if not c or c["status"] != "paired":
            return {"skipped": "not a paired calibration card"}
        dpi = c.get("dpi")
        ident = c.get("ident") or {}
        if self.pipeline is None:
            ident = {"status": "unavailable", "why": "identification pipeline not configured"}
        else:
            kw = {"mode": "thorough"} if flag == "thorough" else {}
            if dpi and "dpi" in inspect.signature(self.pipeline.identify).parameters:
                kw["dpi"] = dpi
            r = self.pipeline.identify(Path(c["front_path"]), key=cid, **kw)
            p = r.product
            ident = {"status": r.status, "confidence": r.confidence, "mode": flag or getattr(self.pipeline, "mode", None),
                     "product": ({"product_id": p.product_id, "name": p.name, "set_name": p.set_name, "number": p.number,
                                  "rarity": p.rarity} if p else None),
                     "printing": r.printing, "needs": r.needs, "seconds": r.seconds,
                     "candidates": [x.summary() for x in (r.candidates or [])[:5]], "evidence": (r.evidence or [])[-6:]}
            if not flag and r.status != "matched" and getattr(self.pipeline, "mode", None) == "unattended":
                self.q.enqueue("cal_process", f"{cid}|thorough", priority=-1)
        pid = ((ident.get("product") or {}).get("product_id"))
        out = {"ident": ident, "processed_at": time.time()}
        if not flag or not c.get("centering"):
            cen = centering.measure_card(c["front_path"], c["back_path"], dpi, print_layout=print_layout.for_product(pid))
            try:
                ca = cond.assess(c["front_path"], c["back_path"], dpi, None)
                ca = {k: ca.get(k) for k in ("version", "suggested", "confidence", "reasons", "observations", "measured")}
            except Exception as e:
                ca = {"error": type(e).__name__}
            img = cv2.imread(c["front_path"])
            ph = format(phash(crop_card(img, dpi)), "016x") if img is not None else None
            out.update(centering=cen, condition=ca, features={"phash": ph, **geometry(cen)})
        self.store.update_card(cid, **out)
        return {"card": cid, "status": ident.get("status")}

    def cal_reconcile(self, _target: str = "all"):
        from app.services.jobs import TransientError
        if hasattr(self.q, "count") and self.q.count("cal_process"):
            raise TransientError("waiting for calibration processing to finish")
        rows = reconcile(self.db, self.store)
        for b in self.store.batches():
            if b["status"] == "ingested":
                self.store.update_batch(b["batch_id"], status="reconciled", reconciled_at=time.time())
        return {"cards": len(rows)}


def route_transfer(store_root: Optional[Path] = None):
    """For ScanTransfer.pull_all(route=...): calibration batches go to the calibration folder."""
    def route(batch_id: str):
        st = get_store() if store_root is None else CalStore(store_root)
        return st.scans if batch_id in st.batch_ids() else None
    return route


def mark_folder(folder: Path) -> None:
    (Path(folder) / MARKER).write_text(f"calibration scan, never inventory ({VERSION})\n")


# ------------------------------------------------------------------ features

EDGES = ("left", "right", "top", "bottom")
FLIP = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}


def geometry(cen: dict) -> dict:
    """Border widths (mm) of both sides and the cut size, from a centering measurement."""
    out = {"borders": {}, "cut": {}}
    for side in ("front", "back"):
        m = (cen or {}).get(side) or {}
        out["borders"][side] = {e: b.get("width_mm") for e, b in (m.get("borders") or {}).items()
                                if b.get("measured") and b.get("width_mm") is not None}
        if m.get("card_mm"):
            out["cut"][side] = m["card_mm"]
    return out


def compare_geometry(a: dict, b: dict) -> dict:
    """Border and cut differences between two scans, in the better of the two orientations
    (a card fed the other way round is rotated 180 degrees on both sides)."""
    best = None
    for flip in (False, True):
        diffs = []
        for side in ("front", "back"):
            ba, bb = (a.get("borders") or {}).get(side) or {}, (b.get("borders") or {}).get(side) or {}
            for e, w in ba.items():
                o = FLIP[e] if flip else e
                if bb.get(o) is not None:
                    diffs.append(abs(w - bb[o]))
        cut = []
        for side in ("front", "back"):
            ca, cb = (a.get("cut") or {}).get(side), (b.get("cut") or {}).get(side)
            if ca and cb:
                cut.append(max(abs(ca[0] - cb[0]), abs(ca[1] - cb[1])))
        r = {"flipped": flip, "n": len(diffs), "diffs": sorted(round(d, 3) for d in diffs),
             "max": round(max(diffs), 3) if diffs else None, "mean": round(sum(diffs) / len(diffs), 3) if diffs else None,
             "cut": round(min(cut), 3) if cut else None}
        key = (r["mean"] if r["mean"] is not None else 9, -r["n"])
        if best is None or key < best[0]:
            best = (key, r)
    r = best[1]
    d = r["diffs"]
    if (len(d) >= 2 and (d[-2] > GEO_DIFF_MM or d[-1] > 2 * GEO_DIFF_MM)) or \
            (len(d) >= GEO_MIN_MATCH and (d[-1] > GEO_DIFF_MAX_MM or r["mean"] > GEO_DIFF_MEAN_MM)) or \
            (r["cut"] is not None and r["cut"] > CUT_DIFF_MM):
        r["verdict"] = "different"
    elif len(d) >= GEO_MIN_MATCH and d[-1] <= GEO_MATCH_MAX_MM and r["mean"] <= GEO_MATCH_MEAN_MM and \
            (r["cut"] is None or r["cut"] <= CUT_MATCH_MM):
        r["verdict"] = "match"
    else:
        r["verdict"] = "insufficient"
    return r


def _norm_number(n) -> Optional[str]:
    if not n:
        return None
    s = str(n).split("/")[0].strip().lstrip("0").upper()
    return s or "0"


def _phash_dist(a, b) -> Optional[int]:
    if not a or not b:
        return None
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# ------------------------------------------------------------------ reconciliation

def _inventory_items(db, store: CalStore) -> list[dict]:
    """Read-only features of every inventory card with a scan (cached by scan hash)."""
    import cv2
    from app.services import centering, print_layout
    from app.services.card_visual import crop_card
    from app.services.visual_match import phash
    items = []
    for s in db.list_sessions(100000, 0):
        for c in db.get_session_cards(s.id) or []:
            d = c.details or {}
            if d.get("removed") or not c.path or not c.back_path:
                continue
            key = f"{sha256_file(c.path)}:{sha256_file(c.back_path)}:{centering.VERSION}"
            f = store.inv_feature(c.id, key)
            pid = c.catalog_entry.product_id if c.catalog_entry else None
            if f is None:
                cen = centering.measure_card(c.path, c.back_path, d.get("scan_dpi"), print_layout=print_layout.for_product(pid))
                img = cv2.imread(c.path)
                f = {"phash": format(phash(crop_card(img, d.get("scan_dpi"))), "016x") if img is not None else None,
                     **geometry(cen), "axes": _axes(cen)}
                store.put_inv_feature(c.id, key, f)
            items.append({"ref": f"inv:{c.id}", "physical": f"inv:{c.id}", "kind": "inventory", "card_id": c.id, "sku": c.sku,
                          "path": c.path, "back_path": c.back_path, "dpi": d.get("scan_dpi"),
                          "name": c.identification.name if c.identification else None,
                          "set": c.identification.set_name if c.identification else None,
                          "number": c.identification.number if c.identification else None, "product_id": pid,
                          "slot": [c.box, c.row, c.position], "features": f})
    return items


def _axes(cen: dict) -> dict:
    return {s: {k: {"status": v.get("status"), "first_pct": v.get("first_pct"), "unc": v.get("uncertainty_pts")}
                for k, v in (((cen or {}).get(s) or {}).get("axes") or {}).items()} for s in ("front", "back")}


def _cal_item(c: dict) -> dict:
    p = ((c.get("ident") or {}).get("product")) or {}
    f = dict(c.get("features") or {})
    f["axes"] = _axes(c.get("centering"))
    return {"ref": f"cal:{c['id']}", "kind": "calibration", "card_id": c["id"], "path": c["front_path"],
            "back_path": c.get("back_path"), "dpi": c.get("dpi"),
            "name": (p.get("name") or "").split(" - ")[0] or None, "set": p.get("set_name"), "number": p.get("number"),
            "product_id": p.get("product_id"), "run": c["run"], "position": c["position"], "features": f}


class _Sift:
    def __init__(self):
        self.cache = {}

    def __call__(self, a: dict, b: dict) -> int:
        from app.services.visual_match import normalized_card, sift_features, sift_inliers
        fa, fb = (self.cache.get(x["path"]) or self.cache.setdefault(x["path"], _sf(x["path"])) for x in (a, b))
        return sift_inliers(fa, fb) if fa and fb else 0


def _sf(path):
    from app.services.visual_match import normalized_card, sift_features
    img = normalized_card(Path(path))
    return sift_features(img) if img is not None else None


def _surface(c: dict, p: dict, cohort=()) -> dict:
    from app.services import fingerprint
    return fingerprint.compare_with_cohort(c.get("back_path"), p.get("back_path"), list(cohort), c.get("dpi"), p.get("dpi"),
                                           p.get("dpi"))


def score_pair(c: dict, p: dict, sift: _Sift, surface=_surface) -> Optional[dict]:
    """Evidence that calibration card c is pool card p, or None when they cannot be the same
    physical card for identity reasons (different product and artwork). A different cut or a
    clearly different back surface marks the pair rejected: another physical copy."""
    same_product = bool(c["product_id"] and p["product_id"] and c["product_id"] == p["product_id"])
    same_number = bool(c["number"] and p["number"] and _norm_number(c["number"]) == _norm_number(p["number"])
                       and (c["set"] or "") == (p["set"] or ""))
    unknown = not c["product_id"] or not p["product_id"]
    ph = _phash_dist((c["features"] or {}).get("phash"), (p["features"] or {}).get("phash"))
    if not (same_product or same_number) and not unknown:
        return None
    # an unidentified card is compared by artwork (SIFT) with every candidate: identification can
    # fail on one scan and succeed on the next, and a perceptual hash is too fragile to pre-filter
    inl = sift(c, p)
    if not (same_product or same_number) and inl < SIFT_SAME:
        return None
    geo = compare_geometry(c["features"] or {}, p["features"] or {})
    surf = surface(c, p) if surface else {"verdict": "unavailable", "score": None}
    ev = {"same_product": same_product, "same_set_number": same_number, "sift_inliers": inl, "phash_distance": ph,
          "geometry": geo, "surface": {k: surf.get(k) for k in ("verdict", "score", "flipped", "cohort_margin")}}
    if geo["verdict"] == "different":
        ev["rejected"] = "different cut: another physical copy"
        return ev
    score = (3.0 * same_product + 2.0 * same_number + min(1.0, inl / 100) + (4.0 if geo["verdict"] == "match" else 0.0)
             + (3.0 if surf.get("verdict") == "match" else 0.0))
    if geo["max"] is not None:
        score -= min(1.0, geo["max"])
    ev["score"] = round(score, 3)
    return ev


def _strong_id(e: dict) -> bool:
    return bool(e["same_product"] or e["same_set_number"] or e["sift_inliers"] >= SIFT_SAME)


def _physical_ok(e: Optional[dict]) -> bool:
    """Independent physical evidence that two scans are one card (feed position never counts):
    the cut and borders agree over enough borders, or over fewer borders together with a
    matching back surface."""
    if not e or e.get("rejected"):
        return False
    geo, surf = e["geometry"], (e.get("surface") or {}).get("verdict")
    if geo["verdict"] != "match" or surf == "different":
        # a back surface that clearly disagrees never rejects a candidate (a blurred rescan can
        # score low) but it does stop an automatic match: a person decides
        return False
    return geo["n"] >= GEO_MIN_HIGH or (geo["n"] >= GEO_MIN_MATCH and surf == "match")


def _positive(e: Optional[dict]) -> bool:
    """Some positive physical evidence (borders or back surface agree)."""
    return bool(e and not e.get("rejected") and (e["geometry"]["verdict"] == "match"
                                                 or (e.get("surface") or {}).get("verdict") == "match"))


ORDER_BONUS = 0.5   # feed-order consistency: a tie-break between candidates, never proof


def _hungarian(score: list[list[float]]) -> list[int]:
    """Maximum-score one-to-one assignment (Kuhn-Munkres). score[i][j] <= 0 means not allowed;
    any row may stay unassigned (-1)."""
    n_r = len(score)
    n_c = len(score[0]) if score else 0
    if not n_r or not n_c:
        return [-1] * n_r
    N, BIG = n_r + n_c, 1e9
    cost = [[0.0] * N for _ in range(N)]
    for i in range(N):
        for j in range(N):
            if i < n_r and j < n_c:
                cost[i][j] = -score[i][j] if score[i][j] > 0 else BIG
            elif i < n_r:
                cost[i][j] = 0.0 if j - n_c == i else BIG      # row i left unassigned
            else:
                cost[i][j] = 0.0                                # column left unassigned
    INF = float("inf")
    u, v, p, way = [0.0] * (N + 1), [0.0] * (N + 1), [0] * (N + 1), [0] * (N + 1)
    for i in range(1, N + 1):
        p[0], j0 = i, 0
        minv, used = [INF] * (N + 1), [False] * (N + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], INF, 0
            for j in range(1, N + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(N + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    out = [-1] * n_r
    for j in range(1, n_c + 1):
        i = p[j] - 1
        if 0 <= i < n_r and score[i][j - 1] > 0:
            out[i] = j - 1
    return out


def reconcile(db, store: CalStore) -> dict:
    """Reconcile every calibration card (all runs, in order) with the inventory and with cards
    of earlier runs. Writes only the calibration store."""
    inv = _inventory_items(db, store)
    cards = [c for c in store.cards() if c["status"] == "paired" and c.get("features")]
    runs = {}
    for c in cards:
        runs.setdefault(c["run"], []).append(_cal_item(c))
    rows = reconcile_items(inv, runs, store.resolutions())
    store.put_reconcile(rows)
    return rows


def _order_consistent(items, pool, assign, ok) -> dict:
    """Candidate pairs (i, k) whose earlier feed position fits the order of the confident
    matches around card i (forward or reversed stack, cards missing or added in between)."""
    anchors = sorted((items[i]["position"], pool[j]["position"], pool[j].get("run"))
                     for i, j in enumerate(assign) if j >= 0 and ok[i] and pool[j]["kind"] == "calibration")
    out = {}
    if len(anchors) < 2:
        return out
    for i, c in enumerate(items):
        for k, p in enumerate(pool):
            if p["kind"] != "calibration" or p.get("position") is None:
                continue
            same_run = [a for a in anchors if a[2] == p.get("run") and a[0] != c["position"]]
            lo = [a for a in same_run if a[0] < c["position"]]
            hi = [a for a in same_run if a[0] > c["position"]]
            if not lo or not hi:
                continue
            a, b = lo[-1][1], hi[0][1]
            if min(a, b) < p["position"] < max(a, b):
                out[(i, k)] = True
    return out


def reconcile_items(inv: list, runs: dict, res_by: dict, sift=None, surface=_surface) -> dict:
    """The reconciliation itself, on prepared items (pure: no store access), so that offline
    rehearsals can run it. Runs are processed in order; each run's cards join the pool as
    candidates for later runs and stand for their physical card."""
    sift = sift or _Sift()
    pool = list(inv)
    rows = {}
    if surface is _surface:
        # cohort for the back-surface margin: backs of other cards (inventory first, then the
        # earliest calibration scans when the inventory has too few)
        cohort = [x["back_path"] for x in inv if x.get("back_path")][:8]
        for run in sorted(runs):
            cohort += [x["back_path"] for x in runs[run] if x.get("back_path")][:8 - len(cohort)]
        surface = lambda c, p: _surface(c, p, cohort)  # noqa: E731
    for run in sorted(runs):
        items = runs[run]
        ev = [[score_pair(c, p, sift, surface) for p in pool] for c in items]
        S = [[e["score"] if e and not e.get("rejected") else 0 for e in row] for row in ev]
        # a person's decisions are fixed before the automatic assignment
        forced = {}
        for i, c in enumerate(items):
            r = res_by.get(c["card_id"])
            if r and r["decision"] in ("existing", "same_as"):
                tgt = ("inv:" if r["decision"] == "existing" else "cal:") + (r["target"] or "")
                j = next((j for j, p in enumerate(pool) if p["ref"] == tgt), None)
                if j is not None:
                    forced[i] = j
            if r and r["decision"] in ("unseen", "unresolved"):
                forced[i] = -1

        def solve(S):
            S = [row[:] for row in S]
            for i, j in forced.items():
                for jj in range(len(pool)):
                    S[i][jj] = (10.0 if jj == j else 0.0)
            return _hungarian(S) if items and pool else [-1] * len(items)
        assign = solve(S)
        # feed order only breaks ties: a small bonus for candidates that fit the order of the
        # matches already supported by independent evidence, then assign again
        ok = [assign[i] >= 0 and _physical_ok(ev[i][assign[i]]) and _strong_id(ev[i][assign[i]]) for i in range(len(items))]
        order = _order_consistent(items, pool, assign, ok)
        if order:
            for (i, k) in order:
                if S[i][k] > 0:
                    S[i][k] += ORDER_BONUS
                    ev[i][k]["order_consistent"] = True
            assign = solve(S)
        new_pool = []
        for i, c in enumerate(items):
            j = assign[i]
            cands = sorted([(pool[k], e) for k, e in enumerate(ev[i]) if e], key=lambda x: -(x[1].get("score") or -1))
            competing = [{"ref": p["ref"], "sku": p.get("sku"), "name": p.get("name"), **_brief(e)} for p, e in cands
                         if j < 0 or p["ref"] != pool[j]["ref"]][:4]
            row = {"id": c["card_id"], "run": run, "position": c.get("position"), "name": c["name"],
                   "product_id": c["product_id"], "set": c["set"], "number": c["number"], "competing": competing}
            r = res_by.get(c["card_id"])
            if j >= 0:
                p, e = pool[j], ev[i][j]
                if e is None:          # a person's match the automatic evidence did not propose
                    e = {"same_product": False, "same_set_number": False, "sift_inliers": 0, "phash_distance": None,
                         "geometry": {"verdict": "insufficient", "n": 0, "mean": None, "max": None, "cut": None, "flipped": False},
                         "surface": {"verdict": "unavailable", "score": None}}
                # margin: how far the chosen candidate's score is ahead of the best other physical card
                others = [e2["score"] for k, e2 in enumerate(ev[i]) if k != j and e2 and not e2.get("rejected")
                          and pool[k].get("physical") != p.get("physical")]
                margin = round((e.get("score") or 0) - max(others), 3) if others else None
                row.update(match=p["ref"], match_kind=p["kind"], match_card=p["card_id"], match_sku=p.get("sku"),
                           match_name=p.get("name"), match_slot=p.get("slot"), evidence={**_brief(e), "margin": margin})
                # another pool card with positive physical evidence of its own (earlier scans of
                # the same physical card are not rivals), or another scan in this run that fits
                rivals = [k for k, e2 in enumerate(ev[i]) if k != j and pool[k].get("physical") != p.get("physical")
                          and _positive(e2)]
                twins = [ii for ii in range(len(items)) if ii != i and _positive(ev[ii][j])]
                geo, surf = e["geometry"], (e.get("surface") or {})
                if i in forced:
                    row["class"], row["why"] = "existing", "confirmed by a person"
                elif _physical_ok(e) and _strong_id(e) and not rivals and not twins:
                    row["class"] = "existing"
                    row["why"] = (f"same {'product' if e['same_product'] else 'set and number' if e['same_set_number'] else 'artwork'}"
                                  f", {geo['n']} borders agree (mean {geo['mean']} mm, largest {geo['max']} mm)"
                                  + (f", cut within {geo['cut']} mm" if geo["cut"] is not None else "")
                                  + (f", back surface agrees ({surf.get('score')})" if surf.get("verdict") == "match" else ""))
                else:
                    why = []
                    if geo["verdict"] == "match" and surf.get("verdict") == "different":
                        why.append(f"borders agree but the back surface differs ({surf.get('score')})")
                    elif geo["verdict"] == "match" and not _physical_ok(e):
                        why.append("borders agree but too few were measured" +
                                   (" and the back surface does not confirm it" if surf.get("verdict") != "match" else ""))
                    elif geo["verdict"] == "insufficient":
                        why.append("borders not measurable enough to tell copies apart"
                                   + ("; back surface agrees" if surf.get("verdict") == "match" else ""))
                    if rivals:
                        why.append("another record fits as well")
                    if twins:
                        why.append("another scan in this run fits the same record")
                    if not _strong_id(e):
                        why.append("identity not confirmed")
                    row["class"], row["why"] = "possible", "; ".join(why)
                if e.get("order_consistent"):
                    row["why"] += "; feed order consistent (supporting only)"
                row["physical_id"] = (p.get("physical") or p["ref"]) if row["class"] == "existing" else None
            else:
                if r and r["decision"] == "unseen":
                    row["class"], row["why"] = "unseen", "marked unseen by a person"
                elif r and r["decision"] == "unresolved":
                    row["class"], row["why"] = "unresolved", "marked unresolved by a person"
                elif any(not e.get("rejected") for _, e in cands):
                    row["class"], row["why"] = "possible", "a candidate fits but could not be assigned one to one"
                elif c["product_id"]:
                    row["class"] = "unseen"
                    rej = [e for _, e in cands if e.get("rejected")]
                    row["why"] = (f"same product in inventory, but {rej[0]['rejected'].split(':')[0]}: another physical copy"
                                  if rej else "no inventory record or earlier scan of this card")
                else:
                    row["class"], row["why"] = "unresolved", "not identified and no image match"
                row["physical_id"] = c["ref"] if row["class"] == "unseen" else None
            row["decision"] = r
            row.update(_dataset(row, rows))
            rows[c["card_id"]] = row
            new_pool.append({**c, "physical": row.get("physical_id") or c["ref"]})
        pool.extend(new_pool)
    return rows


def _brief(e: Optional[dict]) -> dict:
    if not e:
        return {}
    g = e.get("geometry") or {}
    return {"score": e.get("score"), "same_product": e.get("same_product"), "same_set_number": e.get("same_set_number"),
            "sift_inliers": e.get("sift_inliers"), "phash_distance": e.get("phash_distance"),
            "geometry": {k: g.get(k) for k in ("verdict", "n", "mean", "max", "cut", "flipped")},
            "surface": {k: (e.get("surface") or {}).get(k) for k in ("verdict", "score")},
            "order_consistent": bool(e.get("order_consistent")), "rejected": e.get("rejected")}


def _dataset(row: dict, earlier: dict) -> dict:
    """Calibration group and split of a card: matched inventory cards are development, unseen
    physical cards (and their repeat scans) validation, the rest excluded until resolved."""
    pid = row.get("physical_id")
    if row["class"] == "existing" and pid and pid.startswith("inv:"):
        return {"group": f"inventory:{pid[4:]}", "split": "development"}
    if row["class"] == "existing" and pid and pid.startswith("cal:"):
        first = earlier.get(pid[4:]) or {}
        return {"group": first.get("group") or f"pending:{pid[4:]}", "split": first.get("split") or "excluded"}
    if row["class"] == "unseen":
        return {"group": f"physical:{row['id']}", "split": "validation"}
    return {"group": f"pending:{row['id']}", "split": "excluded"}


# ------------------------------------------------------------------ report

def report(db, store: CalStore) -> dict:
    cards, rec, batches = store.cards(), store.reconcile_rows(), store.batches()
    runs = sorted({c["run"] for c in cards} | {b["run"] for b in batches})
    out = {"version": VERSION, "batches": batches, "runs": {}}
    for run in runs:
        cs = [c for c in cards if c["run"] == run]
        paired = [c for c in cs if c["status"] == "paired"]
        ident = [c for c in paired if (c.get("ident") or {}).get("status") == "matched"]
        cls = {k: sum(1 for c in cs if (rec.get(c["id"]) or {}).get("class") == k)
               for k in ("existing", "possible", "unseen", "unresolved")}
        cov, conf, manual = {}, {}, []
        for c in paired:
            cen = c.get("centering") or {}
            needs = []
            for side in ("front", "back"):
                m = cen.get(side) or {}
                conf[m.get("confidence") or "none"] = conf.get(m.get("confidence") or "none", 0) + 1
                for k in ("left_right", "top_bottom"):
                    a = (m.get("axes") or {}).get(k) or {}
                    t = cov.setdefault(f"{side} {k}", [0, 0])
                    t[1] += 1
                    if a.get("status") == "measured":
                        t[0] += 1
                    else:
                        needs.append(f"{side} {k}")
            if needs:
                manual.append({"id": c["id"], "position": c["position"], "name": (rec.get(c["id"]) or {}).get("name"), "axes": needs})
        condsug = {}
        for c in paired:
            s = (c.get("condition") or {}).get("suggested") or "no suggestion"
            condsug[s] = condsug.get(s, 0) + 1
        out["runs"][run] = {
            "sheets": len(cs), "paired": len(paired),
            "quarantined": sum(1 for c in cs if c["status"] == "quarantined"),
            "missing": sum(1 for c in cs if c["status"] == "missing"),
            "checksum_mismatch": sum(1 for c in cs if c["status"] == "checksum_mismatch"),
            "identified": len(ident), "identification_rate": round(len(ident) / len(paired), 3) if paired else None,
            "classes": cls, "physical_cards": len(paired),
            "centering_coverage": cov, "centering_confidence": conf, "manual_calibration": manual,
            "condition": condsug,
            "split": {k: sum(1 for c in cs if (rec.get(c["id"]) or {}).get("split") == k) for k in ("development", "validation", "excluded")},
        }
    seen_inv = {(r.get("match") or "")[4:] for r in rec.values() if r.get("class") == "existing" and (r.get("match") or "").startswith("inv:")}
    inv_ids = [c.id for s in db.list_sessions(100000, 0) for c in (db.get_session_cards(s.id) or []) if c.path]
    out["inventory_not_seen"] = [i for i in inv_ids if i not in seen_inv]
    out["repeat"] = _repeat(cards, rec)
    return out


def _repeat(cards: list[dict], rec: dict) -> dict:
    """Consistency between two scans of the same physical card (a later run matched to a card of
    an earlier run, or a calibration scan matched to its inventory record's scan)."""
    by_id = {c["id"]: c for c in cards}
    # scans of one physical card in different runs: same calibration group (an inventory record
    # or an unseen card), groups still pending a person's decision left out
    groups = {}
    for cid, r in rec.items():
        if cid in by_id and r.get("group") and not r["group"].startswith("pending:"):
            groups.setdefault(r["group"], []).append(by_id[cid])
    pairs = []
    for members in groups.values():
        runs = sorted({c["run"] for c in members})
        for a_run, b_run in zip(runs, runs[1:]):
            a = next(c for c in members if c["run"] == a_run)
            b = next(c for c in members if c["run"] == b_run)
            pairs.append((a, b))
    same_id = cen_n = cen_agree = cond_same = order_same = 0
    diffs = []
    for a, b in pairs:
        pa = ((a.get("ident") or {}).get("product") or {}).get("product_id")
        pb = ((b.get("ident") or {}).get("product") or {}).get("product_id")
        same_id += bool(pa and pa == pb)
        cond_same += (a.get("condition") or {}).get("suggested") == (b.get("condition") or {}).get("suggested")
        order_same += a["position"] == b["position"]
        for side in ("front", "back"):
            for k in ("left_right", "top_bottom"):
                x = (((a.get("centering") or {}).get(side) or {}).get("axes") or {}).get(k) or {}
                y = (((b.get("centering") or {}).get(side) or {}).get("axes") or {}).get(k) or {}
                if x.get("status") == "measured" and y.get("status") == "measured":
                    d = min(abs(x["first_pct"] - y["first_pct"]), abs(x["first_pct"] - (100 - y["first_pct"])))
                    cen_n += 1
                    diffs.append(d)
                    cen_agree += d <= max(1.0, (x["uncertainty_pts"] ** 2 + y["uncertainty_pts"] ** 2) ** 0.5)
    diffs.sort()
    return {"pairs": len(pairs), "same_identification": same_id, "same_condition_suggestion": cond_same,
            "same_position": order_same, "centering_axes_both": cen_n, "centering_agree": cen_agree,
            "centering_mean_diff": round(sum(diffs) / len(diffs), 2) if diffs else None,
            "centering_p95_diff": diffs[int(0.95 * (len(diffs) - 1))] if diffs else None,
            "centering_max_diff": diffs[-1] if diffs else None}
