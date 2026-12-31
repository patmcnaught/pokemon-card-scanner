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
import inspect
import json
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


def _manifest_dpi(folder: Path):
    """Scan DPI recorded by the scanner service, validated later against each image."""
    try:
        return json.loads((Path(folder) / "manifest.json").read_text()).get("dpi")
    except Exception:
        return None


class Processing:
    def __init__(self, db, queue: JobQueue, pipeline=None, catalog=None, transfer=None,
                 data_dir: Path = Path("data"), backup_dir: Optional[Path] = None, library=None, notifier=None):
        self.db, self.q, self.pipeline, self.catalog = db, queue, pipeline, catalog
        self.notifier = notifier
        self.transfer_client = transfer
        self.data_dir = Path(data_dir)
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.library = library

    def handlers(self) -> dict:
        return {"transfer": self.transfer, "ingest": self.ingest, "identify": self.identify,
                "reidentify": self.reidentify, "condition": self.condition, "grading": self.grading,
                "price": self.price, "draft": self.draft, "backup": self.backup}

    # ------------------------------------------------------------ transfer
    def _check_disk(self, path: Path) -> None:
        from app.services.operations import MIN_FREE_GB, disk_free_gb
        free = disk_free_gb(path)
        if free is not None and free < MIN_FREE_GB:
            if self.notifier:
                self.notifier.notify("storage_critical", "Low disk space on Sol",
                                     f"{path}: {free:.1f} GB free (minimum {MIN_FREE_GB:g} GB): transfers and "
                                     f"ingest wait until space is freed", key="disk")
            raise TransientError(f"insufficient disk space: {free:.1f} GB free at {path}")

    def transfer(self, _target: str):
        if not self.transfer_client:
            return {"skipped": "scanner transfer not configured"}
        self._check_disk(self.transfer_client.dest_root)
        from app.services import calscan
        try:
            results = self.transfer_client.pull_all(route=calscan.route_transfer())
        except Exception as e:
            if self.notifier:
                self.notifier.notify("scanner_unavailable", "Scanner PC not reachable",
                                     f"Sol could not reach the scanner service ({type(e).__name__}); it keeps "
                                     f"retrying. Scans already on the scanner PC are not lost.", key="scanner")
            raise TransientError(f"scanner unreachable: {type(e).__name__}")
        if self.notifier:
            self.notifier.resolve("scanner")
            for r in results:
                if r.status == "failed":
                    self.notifier.notify("transfer_failed", f"Transfer of {r.batch_id} incomplete",
                                         "; ".join(r.errors[:3]) + " (the next pull resumes; nothing is ingested "
                                         "until every file matches its checksum)", key=f"transfer:{r.batch_id}")
                elif r.status == "transferred":
                    self.notifier.resolve(f"transfer:{r.batch_id}")
        for r in results:
            if r.status not in ("transferred", "already_present"):
                continue
            folder = Path(r.dest_root or self.transfer_client.dest_root) / r.batch_id
            if calscan.is_calibration(r.batch_id, folder):
                # calibration scan: its own folder and jobs, never inventory
                if folder.parent.resolve() != calscan.get_store().scans.resolve():
                    raise calscan.CalibrationIsolationError(f"calibration batch {r.batch_id} landed outside the calibration folder")
                calscan.mark_folder(folder)
                if r.status == "transferred":
                    calscan.get_store().update_batch(r.batch_id, status="transferred", transferred_at=__import__("time").time(),
                                                     folder=str(folder))
                self.q.enqueue("cal_ingest", str(folder), priority=5)
            else:
                self.q.enqueue("ingest", str(folder), priority=5)
        return [r.__dict__ for r in results]

    # ------------------------------------------------------------ ingest
    def ingest(self, batch_dir: str):
        from app.services.pairing import pair_folder
        folder = Path(batch_dir)
        if not folder.exists():
            raise TransientError(f"batch folder not available: {folder}")
        session_id = folder.name
        from app.services import calscan
        if calscan.is_calibration(session_id, folder):
            return {"skipped": "calibration scan: never inventory", "batch": session_id}
        if self.db.get_session(session_id):
            return {"skipped": "already ingested", "session": session_id}
        self._check_disk(folder)
        res = pair_folder(folder, library=self.library, learn=True)
        scan_dpi = _manifest_dpi(folder)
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
                                  status=CardStatus.PENDING,
                                  details={"pairing_warnings": p.warnings, "scan_dpi": scan_dpi}))
            elif sheet.status == "quarantined":
                q = quarantined.get(sheet.key)
                files = [str(f) for f in q.files] if q else []
                cards.append(Card(**base, filename=Path(files[0]).name if files else "", path=files[0] if files else "",
                                  pair_status="quarantined", status=CardStatus.QUARANTINED,
                                  error=q.reason if q else "quarantined",
                                  details={"quarantine_files": files, "scan_dpi": scan_dpi}))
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
        self._maybe_complete(session_id)
        return {"session": session_id, "sheets": len(cards), "paired": len(res.pairs),
                "quarantined": len(res.quarantined), "warnings": res.warnings}

    # ------------------------------------------------------------ identify
    def _derivatives(self, src: str, card_id: str, side: str, dpi=None) -> dict:
        """Customer-facing derivatives of one side, all from the immutable original scan:
        condition_<side> (lossless PNG) and listing_<side> (JPEG) show the whole card, edges
        and corners, plus about 4 mm of real scanner background (an axis-aligned crop of the
        original pixels: no warp, trim, padding or retouching); thumb_<side> is a small JPEG of
        the same view for the UI. When the card edge cannot be located reliably, the original
        image is used unchanged. The recognition crop is the recognizer's own derivative."""
        import shutil
        from app.services.card_visual import customer_crop
        img = cv2.imread(src)
        if img is None:
            return {}
        d = self.data_dir / "derivatives" / card_id
        d.mkdir(parents=True, exist_ok=True)
        view, info = customer_crop(img, dpi)
        out = {f"original_{side}": src}
        cond = d / f"condition_{side}.png"
        cv2.imwrite(str(cond), view, [cv2.IMWRITE_PNG_COMPRESSION, 3])
        out[f"condition_{side}"] = str(cond)
        if not info["cropped"] and Path(src).suffix.lower() in (".jpg", ".jpeg"):
            listing = d / f"listing_{side}.jpg"
            shutil.copyfile(src, listing)                 # the original JPEG, byte for byte
        else:
            listing = d / f"listing_{side}.jpg"
            cv2.imwrite(str(listing), view, [cv2.IMWRITE_JPEG_QUALITY, 95])
        out[f"listing_{side}"] = str(listing)
        h, w = view.shape[:2]
        s = 480 / max(h, w)
        thumb = d / f"thumb_{side}.jpg"
        cv2.imwrite(str(thumb), cv2.resize(view, (max(1, round(w * s)), max(1, round(h * s))),
                                           interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 85])
        out[f"thumb_{side}"] = str(thumb)
        out["_info"] = {**info, "dpi": dpi}
        return out

    def reidentify(self, card_id: str):
        """Second pass on an unresolved card (thorough mode) on the same inventory record:
        no rescan, no new slot. Human-confirmed identities are never overwritten. In
        unattended mode it waits until no first pass is queued, so straightforward cards finish
        first and the deep passes run afterwards."""
        if getattr(self.pipeline, "mode", None) == "unattended" and hasattr(self.q, "count") \
                and self.q.count("identify"):
            raise TransientError("waiting for first passes to finish")
        return self.identify(card_id, mode="thorough", second_pass=True)

    def condition(self, card_id: str):
        """Condition suggestion (measurements + local vision model) for a person to confirm.
        Never sets the condition itself."""
        from app.services import condition as cond
        card = self.db.get_card(card_id)
        if not card or not card.path:
            return {"skipped": "no image"}
        d = dict(card.details or {})
        if d.get("condition_reviewed"):
            return {"skipped": "condition already reviewed by a person"}
        if not hasattr(self, "_cond_model"):
            self._cond_model = cond.condition_model()
        try:
            res = cond.assess(card.path, card.back_path, d.get("scan_dpi"), self._cond_model)
        except Exception as e:
            raise TransientError(f"condition assessment failed: {type(e).__name__}")
        res["at"] = __import__("time").time()
        # atomic: only this key changes, so a draft, price or review written meanwhile is kept;
        # a condition a person set meanwhile wins (the suggestion is then not stored)
        if self.db.merge_details(card_id, {"condition_assessment": res},
                                 guard=lambda cur: not cur.get("condition_reviewed")) is None:
            return {"skipped": "condition reviewed by a person meanwhile"}
        return {"suggested": res.get("suggested"), "confidence": res.get("confidence")}

    def grading(self, card_id: str):
        """Centering from the original scans (both sides) and, when no condition assessment exists
        yet, the deterministic corner and edge measurements (no model): the evidence for the
        grading candidate classification (grading.classify, computed when read). Writes only its
        own detail keys. A card whose centering is within the target tolerance and whose value is
        at or above the grading threshold also gets a full condition assessment queued."""
        from app.services import centering, grading
        from app.services import condition as cond
        card = self.db.get_card(card_id)
        if not card or not card.path:
            return {"skipped": "no image"}
        d = dict(card.details or {})
        try:
            from app.services import print_layout
            cen = centering.measure_card(card.path, card.back_path, d.get("scan_dpi"),
                                         layout=d.get("centering_layout") or "standard",
                                         print_layout=print_layout.for_card(card))
        except Exception as e:
            raise TransientError(f"centering failed: {type(e).__name__}")
        cen["at"] = __import__("time").time()
        keys = {"centering": cen}
        if d.get("centering_manual"):
            # a person's guides refer to the previous measurement's image: move them along
            keys["centering_manual"] = centering.carry_manual(d["centering_manual"], cen)
        if not d.get("condition_assessment"):
            try:
                gc = cond.assess(card.path, card.back_path, d.get("scan_dpi"), None)
                gc["at"] = cen["at"]
                keys["grading_condition"] = gc
            except Exception as e:
                keys["grading_condition"] = {"error": type(e).__name__}
        self.db.merge_details(card_id, keys)
        d.update(keys)
        card.details = d
        from app.services.review import Economics
        settings = grading.GradingSettings.load(self.db)
        ev = grading.centering_eval(d, grading.load_profiles(self.db), settings.company)
        tgt = ev["grades"].get(settings.target_grade) or {}
        market = (d.get("pricing") or {}).get("market")
        if tgt.get("verdict") in ("pass", "borderline") and market is not None \
                and market >= Economics.load(self.db).grading_usd and not d.get("condition_assessment") \
                and not d.get("condition_reviewed"):
            self.q.enqueue("condition", card_id, priority=-1, max_attempts=3)
        return {"front": (cen.get("front") or {}).get("status"), "back": (cen.get("back") or {}).get("status")}

    def after_job(self, job) -> None:
        """Runner hook, called after a job's outcome is recorded. The in-handler completion check
        runs while the job itself is still 'running'; when the last two jobs of a batch finished
        together each saw the other running and no notice was sent (third intermittent test, M7).
        Checking again here, with nothing of this job left running, closes that gap; the notifier
        and the batch_notified setting keep it to one notice."""
        if not self.notifier:
            return
        if job.kind in ("identify", "reidentify", "price", "draft", "condition"):
            card = self.db.get_card(job.target)
            session_id = card.batch_id if card else None
        elif job.kind == "ingest":
            session_id = Path(job.target).name
        else:
            return
        self._maybe_complete(session_id)

    def _maybe_complete(self, session_id: Optional[str], card_id: Optional[str] = None) -> None:
        if self.notifier and session_id:
            try:
                from app.services.operations import check_completion
                check_completion(self.db, self.notifier, session_id, ignore_running=card_id)
            except Exception:
                pass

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
        dpi = (card.details or {}).get("scan_dpi")
        kw = {"mode": mode} if mode else {}
        if dpi and "dpi" in inspect.signature(self.pipeline.identify).parameters:
            kw["dpi"] = dpi
        r = self.pipeline.identify(Path(card.path), key=card_id, **kw)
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
                    d["phash"] = format(phash(crop_card(img, dpi)), "016x")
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
        for side, src in (("front", card.path), ("back", card.back_path)):
            if src:
                made = self._derivatives(src, card_id, side, dpi)
                crop_notes[side] = made.pop("_info", None)
                der.update(made)
        # inspection regions as fractions of the card: OCR boxes are in original-image fractions
        # (converted with the card's position in the scan); the stamp box is already card-relative
        reg = (r.signals or {}).get("regions") or {}
        cb = ((crop_notes.get("front") or {}).get("card_box_in_original")) or [0, 0, 1, 1]
        tocard = lambda b: [round((b[0] - cb[0]) / (cb[2] - cb[0]), 4), round((b[1] - cb[1]) / (cb[3] - cb[1]), 4),
                            round((b[2] - cb[0]) / (cb[2] - cb[0]), 4), round((b[3] - cb[1]) / (cb[3] - cb[1]), 4)]
        regions = {k: tocard(v) for k, v in reg.items() if k in ("number", "set_code") and v}
        if reg.get("stamp"):
            regions["stamp"] = reg["stamp"]
        d["regions"] = regions
        rec_crop = Path(getattr(self.pipeline, "dir", "") or "") / card_id / "rec_card.jpg"
        if rec_crop.exists():
            der["recognition_front"] = str(rec_crop)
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
        deep = None
        if not second_pass and r.status != "matched" and \
                (mode or getattr(self.pipeline, "mode", None)) == "unattended":
            # deferred deep pass: a separate low-priority job on the same record
            deep = self.q.enqueue("reidentify", card_id, priority=-1, max_attempts=3)
        if not r.product and not deep:
            self._maybe_complete(card.batch_id, card_id)
        return {"status": r.status, "product": r.product.product_id if r.product else None,
                **({"deep_pass_queued": True} if deep else {})}

    # ------------------------------------------------------------ price
    def price(self, card_id: str):
        from app.services.pricing import suggest
        card = self.db.get_card(card_id)
        if not card or not card.catalog_entry:
            return {"skipped": "not identified"}
        d = dict(card.details or {})
        rec = suggest(card.catalog_entry.market_price, d.get("price_printing"), bool(d.get("printing")),
                      retrieved_at=self.catalog.built_at() if self.catalog else None)
        from app.services import collection_profile as cp
        from app.services import routing
        profile = getattr(self.pipeline, "profile", None) or cp.load(self.db)
        product = self.catalog.get(card.catalog_entry.product_id) if (self.catalog and card.catalog_entry) else None
        r = routing.route(card, product, routing.RoutingRules.load(self.db), profile, self.catalog)
        d["route"] = r
        want_condition = bool(r.get("condition_required") and not d.get("condition_reviewed")
                              and not d.get("condition_assessment"))
        # the route is the only recommendation: the price model's own low-value "bulk" label is
        # kept as price_recommendation and never classifies a held or listing card as bulk
        rec = {**rec, "price_recommendation": rec.get("recommendation"), "recommendation": r["route"],
               "route_reason": r["reason"]}
        if r["route"] in routing.FINAL_LOW_ROUTES:
            # bulk or lot: kept in inventory with its photos; not listed individually, so no
            # individual condition assessment unless the owner asks for one
            d["bulk_route"] = f"{r['label']}: {r['reason']}"
        else:
            d.pop("bulk_route", None)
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
        if want_condition:      # after the write above, so the suggestion cannot be overwritten by it
            self.q.enqueue("condition", card_id, priority=-1, max_attempts=3)
        if not d.get("centering"):     # grading evidence (centering, corner and edge measurements)
            self.q.enqueue("grading", card_id, priority=-2, max_attempts=2)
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
        draft = build_draft(card, product, card.sku or card.id, os.getenv("EBAY_ENV", "sandbox"))
        if d.get("bulk_route"):
            draft["ready"] = False
            draft["problems"] = list(draft.get("problems") or []) + [d["bulk_route"]]
        # atomic: only the draft key changes (a whole-card write here could drop a condition
        # assessment or review stored by another job meanwhile)
        self.db.merge_details(card_id, {"listing_draft": draft})
        self._maybe_complete(card.batch_id, card_id)
        return {"ready": draft["ready"], "problems": draft["problems"]}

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
