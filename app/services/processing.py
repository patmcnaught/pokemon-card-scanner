"""
Background processing: each stage is an independent, persistent job.

  transfer  (scanner)    pull finished batches from the Windows PC  -> ingest
  ingest    (batch dir)  pair, create one record per physical sheet,
                         assign storage slots in feed order          -> identify, backup
  identify  (card id)    local pipeline (OCR, catalog, local LLM)    -> price
  price     (card id)    liquidation pricing                         -> draft
  draft     (card id)    local eBay listing draft (no eBay call)
  backup    (batch dir)  copy originals to the NAS, sha256-verified (retries while the NAS is offline)

Scanning, transfer and processing never wait for each other. Scan order is
kept in scan_seq/sort_order, so records stay in physical order whatever order
the jobs finish in.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import Optional

import cv2

from app.models import Card, CardStatus, Session
from app.models.catalog import CatalogEntry
from app.models.card import Confidence, Identification, Language, Variant
from app.services import inventory
from app.services.jobs import JobQueue, TransientError


class Processing:
    def __init__(self, db, queue: JobQueue, pipeline=None, catalog=None, transfer=None,
                 data_dir: Path = Path("data"), backup_dir: Optional[Path] = None, library=None):
        self.db, self.q, self.pipeline, self.catalog = db, queue, pipeline, catalog
        self.transfer_client = transfer
        self.data_dir = Path(data_dir)
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.library = library

    def handlers(self) -> dict:
        return {"transfer": self.transfer, "ingest": self.ingest, "identify": self.identify,
                "reidentify": self.reidentify,
                "price": self.price, "draft": self.draft, "backup": self.backup}

    # ------------------------------------------------------------ transfer
    def transfer(self, _target: str):
        if not self.transfer_client:
            return {"skipped": "scanner transfer not configured"}
        try:
            results = self.transfer_client.pull_all()
        except Exception as e:
            raise TransientError(f"scanner unreachable: {type(e).__name__}")
        for r in results:
            if r.status in ("transferred", "already_present"):
                self.q.enqueue("ingest", str(self.transfer_client.dest_root / r.batch_id), priority=5)
        return [r.__dict__ for r in results]

    # ------------------------------------------------------------ ingest
    def ingest(self, batch_dir: str):
        from app.services.pairing import pair_folder
        folder = Path(batch_dir)
        if not folder.exists():
            raise TransientError(f"batch folder not available: {folder}")
        session_id = folder.name
        if self.db.get_session(session_id):
            return {"skipped": "already ingested", "session": session_id}
        res = pair_folder(folder, library=self.library, learn=True)
        pairs = {p.key: p for p in res.pairs}
        quarantined = {q.key: q for q in res.quarantined if q.order is not None}
        slots = inventory.allocate(self.db.db_path, len(res.sheets)) if res.sheets else []
        cards = []
        for sheet, slot in zip(res.sheets, slots):
            base = dict(id=f"{session_id}-{sheet.order:04d}", batch_id=session_id, scan_seq=sheet.order,
                        inventory_uuid=slot.inventory_uuid, sku=slot.sku, box=slot.box, row=slot.row,
                        position=slot.position, divider=slot.divider,
                        location_provisional=sheet.provisional_location)
            if sheet.status == "paired":
                p = pairs[sheet.key]
                cards.append(Card(**base, filename=p.front.name, path=str(p.front), back_filename=p.back.name,
                                  back_path=str(p.back), pair_status=p.status, pair_method=p.method,
                                  status=CardStatus.PENDING, details={"pairing_warnings": p.warnings}))
            elif sheet.status == "quarantined":
                q = quarantined.get(sheet.key)
                files = [str(f) for f in q.files] if q else []
                cards.append(Card(**base, filename=Path(files[0]).name if files else "", path=files[0] if files else "",
                                  pair_status="quarantined", status=CardStatus.QUARANTINED,
                                  error=q.reason if q else "quarantined", details={"quarantine_files": files}))
            else:  # missing: the driver skipped this sheet number
                cards.append(Card(**base, filename="", path="", pair_status="missing", status=CardStatus.MISSING_SCAN,
                                  error="scanner skipped this sheet: card is in the stack but has no images"))
        session = Session(id=session_id, folder=str(folder), cards=cards)
        session.total_scanned = len(cards)
        self.db.create_session(session)
        for q in res.quarantined:
            self.db.add_quarantine(f"{session_id}:{q.key}", session_id, str(folder), [str(f) for f in q.files], q.reason)
        for c in cards:
            if c.status == CardStatus.PENDING:
                self.q.enqueue("identify", c.id, priority=1)
        self.q.enqueue("backup", str(folder), max_attempts=10)
        return {"session": session_id, "sheets": len(cards), "paired": len(res.pairs),
                "quarantined": len(res.quarantined), "warnings": res.warnings}

    # ------------------------------------------------------------ identify
    def _listing_photo(self, src: str, card_id: str, name: str, notes: Optional[dict] = None) -> Optional[str]:
        """Cropped listing photo; when the crop is not trustworthy the original scan is copied
        byte for byte instead (never a misleading partial image). notes[name] records how."""
        from app.services.card_visual import crop_card_checked
        img = cv2.imread(src)
        if img is None:
            return None
        out = self.data_dir / "derivatives" / card_id / name
        out.parent.mkdir(parents=True, exist_ok=True)
        card, how = crop_card_checked(img)
        if how.startswith("detected"):
            cv2.imwrite(str(out), card, [cv2.IMWRITE_JPEG_QUALITY, 92])
        else:
            import shutil
            out = out.with_suffix(Path(src).suffix.lower() or ".jpg")
            shutil.copyfile(src, out)
            how += " (listing photo is the original scan)"
        if notes is not None:
            notes[name] = how
        return str(out)

    def reidentify(self, card_id: str):
        """Second pass on an unresolved card (thorough mode) on the same inventory record:
        no rescan, no new slot. Human-confirmed identities are never overwritten."""
        return self.identify(card_id, mode="thorough", second_pass=True)

    def identify(self, card_id: str, mode: Optional[str] = None, second_pass: bool = False):
        card = self.db.get_card(card_id)
        if not card or card.status in (CardStatus.QUARANTINED, CardStatus.MISSING_SCAN):
            return {"skipped": "not identifiable"}
        if (card.details or {}).get("identity_confirmed") or (card.identification and card.identification.source == "manual"):
            return {"skipped": "identity confirmed by a person"}
        if second_pass and card.status == CardStatus.MATCHED and not (card.details or {}).get("needs"):
            return {"skipped": "already resolved"}
        if not self.pipeline:
            raise TransientError("identification pipeline not configured")
        # Pairing associates a back image with this front; it says nothing about the back's
        # design, so no back-based exclusion is passed (Codex M3 review). Owner-confirmed
        # exclusions come from the collection profile inside the recognizer.
        r = self.pipeline.identify(Path(card.path), key=card_id, **({"mode": mode} if mode else {}))
        prev_product = card.catalog_entry.product_id if card.catalog_entry else None
        d = dict(card.details or {})
        if second_pass:
            d.setdefault("passes", []).append({"mode": mode, "status": r.status, "at": __import__("time").time()})
        if (r.product.product_id if r.product else None) != prev_product or r.printing != d.get("printing"):
            from app.services.review import invalidate_listing
            card.details = d
            invalidate_listing(card, "identification changed")
            d = dict(card.details)
            if not r.product:
                card.catalog_entry = card.identification = None
        try:
            if not d.get("phash"):   # duplicate / rescan detection (review queue), never merged automatically
                from app.services.card_visual import crop_card
                from app.services.visual_match import phash
                img = cv2.imread(card.path)
                if img is not None:
                    d["phash"] = format(phash(crop_card(img)), "016x")
        except Exception:
            pass
        d.update({
            "id_status": r.status, "id_version": r.version, "id_readers": r.readers, "id_seconds": r.seconds,
            "id_confidence": r.confidence, "id_evidence": r.evidence[-8:],
            "candidates": [c.summary() for c in r.candidates[:5]],
            "printing": r.printing, "price_printing": r.price_printing,
            "needs": r.needs, "base_identity": r.base_identity, "bulk_review": r.bulk_review,
        })
        der = d.setdefault("derivatives", {})
        crop_notes = der.setdefault("crop", {})
        der["listing_front"] = self._listing_photo(card.path, card_id, "listing_front.jpg", crop_notes)
        if card.back_path:
            der["listing_back"] = self._listing_photo(card.back_path, card_id, "listing_back.jpg", crop_notes)
        card.details = d
        card.approved = False
        if r.product:
            p = r.product
            market = (p.printings.get(r.price_printing or "") or {}).get("market")
            card.catalog_entry = CatalogEntry(product_id=p.product_id, set_name=p.set_name, product_name=p.name,
                                              number=p.number, rarity=p.rarity, market_price=market)
            lang = Language.JAPANESE if p.language == "Japanese" else Language.ENGLISH
            card.identification = Identification(
                name=p.name.split(" - ")[0], set_name=p.set_name, number=p.number, variant=Variant.NORMAL,
                language=lang, confidence=Confidence.HIGH if r.confidence >= 0.9 else Confidence.MEDIUM,
                source=f"{r.version}:{'+'.join(r.readers)}")
        card.status = CardStatus.MATCHED if r.status == "matched" else CardStatus.REVIEW
        card.error = None
        self.db.update_card(card)
        if r.product:
            self.q.enqueue("price", card_id, force=True)
        return {"status": r.status, "product": r.product.product_id if r.product else None}

    # ------------------------------------------------------------ price
    def price(self, card_id: str):
        from app.services.pricing import suggest
        card = self.db.get_card(card_id)
        if not card or not card.catalog_entry:
            return {"skipped": "not identified"}
        d = dict(card.details or {})
        rec = suggest(card.catalog_entry.market_price, d.get("price_printing"), bool(d.get("printing")),
                      retrieved_at=self.catalog.built_at() if self.catalog else None)
        d["pricing"] = rec
        card.details = d
        if not d.get("price_manual") and rec.get("suggested_price"):
            card.price_cents = int(round(rec["suggested_price"] * 100))
            card.approved = False
        self.db.update_card(card)
        self.db.add_pricing_history(card_id, {
            "source": rec.get("source"), "printing": rec.get("printing"),
            "market_cents": int(round(rec["market"] * 100)) if rec.get("market") is not None else None,
            "suggested_cents": card.price_cents, "expected_net_cents":
                int(round(rec["expected_net"] * 100)) if rec.get("expected_net") is not None else None,
            "strategy": rec.get("strategy"), "retrieved_at": rec.get("retrieved_at")})
        self.q.enqueue("draft", card_id, force=True)
        return {"price": card.price_cents, "recommendation": rec.get("recommendation")}

    # ------------------------------------------------------------ draft
    def draft(self, card_id: str):
        from app.services.listing_draft import build_draft
        card = self.db.get_card(card_id)
        if not card:
            return {"skipped": "missing"}
        product = self.catalog.get(card.catalog_entry.product_id) if (self.catalog and card.catalog_entry) else None
        d = dict(card.details or {})
        d["listing_draft"] = build_draft(card, product, card.sku or card.id, os.getenv("EBAY_ENV", "sandbox"))
        card.details = d
        self.db.update_card(card)
        return {"ready": d["listing_draft"]["ready"], "problems": d["listing_draft"]["problems"]}

    # ------------------------------------------------------------ backup
    def backup(self, batch_dir: str):
        if not self.backup_dir:
            return {"skipped": "NAS_BACKUP_DIR not set"}
        src = Path(batch_dir)
        try:
            if not self.backup_dir.exists():
                raise OSError("backup location not mounted")
            dest = self.backup_dir / src.name
            dest.mkdir(parents=True, exist_ok=True)
            copied = 0
            for f in sorted(src.iterdir()):
                if not f.is_file():
                    continue
                target = dest / f.name
                digest = hashlib.sha256(f.read_bytes()).hexdigest()
                if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
                    continue
                tmp = target.with_name(target.name + ".part")
                shutil.copyfile(f, tmp)
                if hashlib.sha256(tmp.read_bytes()).hexdigest() != digest:
                    tmp.unlink(missing_ok=True)
                    raise OSError(f"verification failed for {f.name}")
                os.replace(tmp, target)
                copied += 1
            return {"copied": copied, "dest": str(dest)}
        except OSError as e:
            raise TransientError(f"NAS unavailable: {e}")
