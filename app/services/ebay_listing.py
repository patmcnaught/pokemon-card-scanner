"""
eBay Listing Orchestration

High-level service for publishing cards to eBay.
"""

import asyncio
from pathlib import Path
from typing import Optional, Callable
from app.models.card import Card, CardStatus
from app.models.ebay import PublishResult, EbayListingStatus
from app.services.database import DatabaseService
from app.services.ebay_client import EbayClient
from app.services.ebay_mapping import EbayMapper
from app.services.publish_guard import publish_problems


class EbayListingService:
    """Orchestrates the publishing of cards to eBay."""

    def __init__(
        self,
        client: EbayClient,
        mapper: EbayMapper,
        db: DatabaseService,
    ):
        self.client = client
        self.mapper = mapper
        self.db = db

    # Serialises publishing: one job at a time in this process.
    _lock = asyncio.Lock()

    def _log(self, card_id, operation, status, detail=""):
        self.db.log_external_op(card_id, self.client.env, operation, status, str(detail))

    async def publish_session_to_ebay(
        self,
        session_id: str,
        card_ids: list[str],
        progress_callback: Optional[Callable] = None,
    ) -> PublishResult:
        """
        Publish exactly the selected, approved cards of a session.

        Safeguards:
        - card_ids is required and must be non-empty (no "whole session" mode).
        - Every card is re-checked with publish_guard right before any eBay call.
        - Each card resumes from its last persisted step (images, inventory
          item, offer, publish), so a retry after a partial failure never
          creates a second offer, and an existing offer for the SKU is reused.
        - A card is marked "publishing" before publishOffer and persisted, so a
          crash mid-call leaves it blocked from re-publishing until reconciled.
        - Every external call is written to the external_ops audit table.
        """
        if not card_ids:
            raise ValueError("No cards selected")
        if self._lock.locked():
            raise RuntimeError("A publish job is already running")

        async with self._lock:
            return await self._publish(session_id, list(dict.fromkeys(card_ids)), progress_callback)

    async def _publish(self, session_id, card_ids, progress) -> PublishResult:
        async def emit(**kw):
            if progress:
                await progress(kw)

        errors: list[dict] = []
        cards: list[Card] = []
        for cid in card_ids:
            card = self.db.get_card(cid)
            problems = (["card not in this session"] if not card or not cid.startswith(f"{session_id}-")
                        else publish_problems(card))
            if problems:
                errors.append({"card_id": cid, "error": "; ".join(problems)})
            else:
                cards.append(card)
        total = len(card_ids)
        skipped = total - len(cards)

        def fail(card, step, exc):
            card.ebay_status = EbayListingStatus.FAILED
            card.ebay_error = f"{step} failed: {exc}"
            self.db.update_card(card)
            self._log(card.id, step, "error", exc)
            errors.append({"card_id": card.id, "error": card.ebay_error})

        # 1. Images: front and back, both required.
        await emit(stage="uploading", current=0, total=len(cards))
        ready = []
        for i, card in enumerate(cards):
            try:
                if len(card.ebay_image_urls) < 2:
                    urls = []
                    for side_path in (card.path, card.back_path):
                        url = await self.client.upload_image_from_file(Path(side_path))
                        self._log(card.id, "upload_image", "ok", Path(side_path).name)
                        urls.append(url)
                    card.ebay_image_urls = urls
                    card.ebay_error = None
                    self.db.update_card(card)
                ready.append(card)
            except Exception as e:
                fail(card, "image upload", e)
            await emit(stage="uploading", current=i + 1, total=len(cards), card_id=card.id)

        # 2. Inventory items (createOrReplace is idempotent per SKU).
        await emit(stage="inventory", current=0, total=len(ready))
        need_inv = [c for c in ready if not c.ebay_offer_id]
        by_sku: dict[str, Card] = {}
        requests = []
        for c in need_inv:
            try:
                c.ebay_sku = c.ebay_sku or self.mapper.build_sku(c)
                requests.append(self.mapper.build_inventory_item(c))
                by_sku[c.ebay_sku] = c
            except Exception as e:
                fail(c, "inventory item build", e)
        if requests:
            try:
                result = await self.client.bulk_create_inventory_items(requests)
                self._log(None, "bulk_create_or_replace_inventory_item", "ok", f"{len(requests)} items")
                for resp in result.get("responses", []):
                    c = by_sku.get(resp.get("sku"))
                    if not c:
                        continue
                    if resp.get("statusCode") in (200, 201, 204):
                        c.ebay_status = EbayListingStatus.INVENTORY_CREATED
                        self.db.update_card(c)
                    else:
                        fail(c, "inventory item", resp.get("errors"))
            except Exception as e:
                for c in by_sku.values():
                    fail(c, "inventory item", e)
        ready = [c for c in ready if c.ebay_offer_id or c.ebay_status == EbayListingStatus.INVENTORY_CREATED]

        # 3. Offers: reuse an existing offer for the SKU before creating one.
        await emit(stage="offers", current=0, total=len(ready))
        to_create = []
        for c in ready:
            if c.ebay_offer_id:
                continue
            try:
                existing = await self.client.get_offers_for_sku(c.ebay_sku)
                if existing:
                    c.ebay_offer_id = existing[0].get("offerId")
                    c.ebay_status = EbayListingStatus.OFFER_CREATED
                    self.db.update_card(c)
                    self._log(c.id, "reuse_offer", "ok", c.ebay_offer_id)
                else:
                    to_create.append(c)
            except Exception as e:
                fail(c, "offer lookup", e)
        if to_create:
            by_sku = {c.ebay_sku: c for c in to_create}
            try:
                result = await self.client.bulk_create_offers(
                    [self.mapper.build_offer(c, c.ebay_sku) for c in to_create])
                self._log(None, "bulk_create_offer", "ok", f"{len(to_create)} offers")
                for resp in result.get("responses", []):
                    c = by_sku.get(resp.get("sku"))
                    if not c:
                        continue
                    if resp.get("statusCode") in (200, 201) and resp.get("offerId"):
                        c.ebay_offer_id = resp["offerId"]
                        c.ebay_status = EbayListingStatus.OFFER_CREATED
                        self.db.update_card(c)
                    else:
                        fail(c, "offer", resp.get("errors"))
            except Exception as e:
                for c in to_create:
                    fail(c, "offer", e)
        ready = [c for c in ready if c.ebay_offer_id and c.ebay_status != EbayListingStatus.FAILED]

        # 4. Publish.
        await emit(stage="publishing", current=0, total=len(ready))
        published = 0
        if ready:
            by_offer = {c.ebay_offer_id: c for c in ready}
            for c in ready:
                c.ebay_status = EbayListingStatus.PUBLISHING
                self.db.update_card(c)
            try:
                result = await self.client.bulk_publish_offers(list(by_offer))
                self._log(None, "bulk_publish_offer", "ok", f"{len(by_offer)} offers")
                for resp in result.get("responses", []):
                    c = by_offer.pop(resp.get("offerId"), None)
                    if not c:
                        continue
                    if resp.get("statusCode") == 200 and resp.get("listingId"):
                        c.ebay_listing_id = resp["listingId"]
                        c.ebay_status = EbayListingStatus.PUBLISHED
                        c.ebay_error = None
                        self.db.update_card(c)
                        self._log(c.id, "publish_offer", "ok", c.ebay_listing_id)
                        published += 1
                    else:
                        fail(c, "publish", resp.get("errors"))
                # Offers with no response stay "publishing": reconcile before retrying.
                for c in by_offer.values():
                    c.ebay_error = "no publish response; reconcile before retrying"
                    self.db.update_card(c)
                    errors.append({"card_id": c.id, "error": c.ebay_error})
            except Exception as e:
                # Outcome unknown (timeout etc.): leave "publishing" so nothing re-publishes.
                for c in by_offer.values():
                    c.ebay_error = f"publish outcome unknown ({e}); reconcile before retrying"
                    self.db.update_card(c)
                    self._log(c.id, "publish_offer", "unknown", e)
                    errors.append({"card_id": c.id, "error": c.ebay_error})

        await emit(stage="complete", current=published, total=total)
        return PublishResult(total=total, published=published, failed=len(errors) - skipped,
                             skipped=skipped, errors=errors)

    async def reconcile_card(self, card_id: str) -> Card:
        """Resolve a card stuck in 'publishing' by reading its offer from eBay."""
        card = self.db.get_card(card_id)
        if not card or not card.ebay_offer_id:
            raise ValueError("card has no offer to reconcile")
        offer = await self.client.get_offer(card.ebay_offer_id)
        listing_id = (offer.get("listing") or {}).get("listingId")
        if offer.get("status") == "PUBLISHED" and listing_id:
            card.ebay_status, card.ebay_listing_id, card.ebay_error = EbayListingStatus.PUBLISHED, listing_id, None
        else:
            card.ebay_status, card.ebay_error = EbayListingStatus.OFFER_CREATED, None
        self.db.update_card(card)
        self._log(card.id, "reconcile", "ok", offer.get("status"))
        return card

    async def end_listing(self, card_id: str) -> bool:
        """End an active eBay listing for a card."""
        card = self.db.get_card(card_id)
        if not card:
            raise ValueError(f"Card {card_id} not found")

        if not card.ebay_offer_id:
            raise ValueError(f"Card {card_id} has no active listing")

        try:
            await self.client.end_listing(card.ebay_offer_id)
            # Keep ids for history; "ended" blocks accidental relisting (publish_guard).
            card.ebay_status = EbayListingStatus.ENDED
            self.db.update_card(card)
            self._log(card.id, "withdraw_offer", "ok", card.ebay_offer_id)
            return True
        except Exception as e:
            card.ebay_error = f"Failed to end listing: {str(e)}"
            self.db.update_card(card)
            return False

    async def reprice_listing(self, card_id: str, new_price_cents: int) -> bool:
        """Update the price of an active eBay listing."""
        card = self.db.get_card(card_id)
        if not card:
            raise ValueError(f"Card {card_id} not found")

        if not card.ebay_offer_id:
            raise ValueError(f"Card {card_id} has no active listing")

        try:
            price_dollars = new_price_cents / 100.0
            await self.client.update_offer_price(card.ebay_offer_id, price_dollars,
                                                 sku=card.ebay_sku or card.id, quantity=card.quantity)
            self._log(card.id, "update_price", "ok", price_dollars)
            card.price_cents = new_price_cents
            self.db.update_card(card)
            return True
        except Exception as e:
            card.ebay_error = f"Failed to update price: {str(e)}"
            self.db.update_card(card)
            return False
