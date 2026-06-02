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

    async def publish_session_to_ebay(
        self,
        session_id: str,
        card_ids: Optional[list[str]] = None,
        progress_callback: Optional[Callable] = None,
    ) -> PublishResult:
        """
        Publish cards from a session to eBay.

        Args:
            session_id: Session ID
            card_ids: Optional list of specific card IDs to publish (None = all matched cards)
            progress_callback: Optional async callback for progress updates

        Returns:
            PublishResult with counts and errors
        """
        # Get session
        session = self.db.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")

        # Filter cards to publish
        cards_to_publish = []
        for card in session.cards:
            # Skip if specific card_ids provided and this card is not in the list
            if card_ids and card.id not in card_ids:
                continue

            # Only publish matched cards with prices
            if card.status != CardStatus.MATCHED:
                continue

            if not card.price_cents or card.price_cents <= 0:
                continue

            # Skip already published cards
            if card.ebay_status == EbayListingStatus.PUBLISHED:
                continue

            cards_to_publish.append(card)

        total = len(cards_to_publish)
        published = 0
        failed = 0
        skipped = 0
        errors = []

        if total == 0:
            return PublishResult(
                total=0,
                published=0,
                failed=0,
                skipped=len(session.cards) if not card_ids else 0,
                errors=[]
            )

        # Step 1: Upload images to EPS
        if progress_callback:
            await progress_callback({
                "stage": "uploading",
                "current": 0,
                "total": total,
                "message": "Uploading images to eBay Picture Services"
            })

        for idx, card in enumerate(cards_to_publish):
            try:
                # Skip if images already uploaded
                if not card.ebay_image_urls:
                    image_path = Path(card.path)
                    if not image_path.exists():
                        raise Exception(f"Image file not found: {card.path}")

                    # Upload image
                    image_url = await self.client.upload_image_from_file(image_path)
                    card.ebay_image_urls = [image_url]

                    # Update card in database
                    self.db.update_card(card)

                if progress_callback:
                    await progress_callback({
                        "stage": "uploading",
                        "current": idx + 1,
                        "total": total,
                        "card_id": card.id,
                    })

            except Exception as e:
                card.ebay_status = EbayListingStatus.FAILED
                card.ebay_error = f"Image upload failed: {str(e)}"
                self.db.update_card(card)
                errors.append({"card_id": card.id, "error": card.ebay_error})
                failed += 1

        # Remove failed cards from the publishing list
        cards_to_publish = [c for c in cards_to_publish if c.ebay_status != EbayListingStatus.FAILED]

        if not cards_to_publish:
            return PublishResult(
                total=total,
                published=0,
                failed=failed,
                skipped=skipped,
                errors=errors
            )

        # Step 2: Create inventory items
        if progress_callback:
            await progress_callback({
                "stage": "inventory",
                "current": 0,
                "total": len(cards_to_publish),
                "message": "Creating inventory items"
            })

        inventory_requests = []
        for card in cards_to_publish:
            card.ebay_sku = self.mapper.build_sku(card)
            inventory_item = self.mapper.build_inventory_item(card)
            inventory_requests.append({
                "sku": card.ebay_sku,
                "product": inventory_item["product"],
                "condition": inventory_item["condition"],
                "conditionDescriptors": inventory_item.get("conditionDescriptors", []),
                "availability": inventory_item["availability"],
            })

        try:
            inventory_result = await self.client.bulk_create_inventory_items(inventory_requests)

            # Process results
            for idx, response in enumerate(inventory_result.get("responses", [])):
                if idx >= len(cards_to_publish):
                    break

                card = cards_to_publish[idx]
                status_code = response.get("statusCode", 0)

                if status_code in [200, 201]:
                    card.ebay_status = EbayListingStatus.INVENTORY_CREATED
                    self.db.update_card(card)
                else:
                    error_msg = response.get("errors", [{}])[0].get("message", "Unknown error")
                    card.ebay_status = EbayListingStatus.FAILED
                    card.ebay_error = f"Inventory creation failed: {error_msg}"
                    self.db.update_card(card)
                    errors.append({"card_id": card.id, "error": card.ebay_error})
                    failed += 1

        except Exception as e:
            # Mark all cards as failed
            for card in cards_to_publish:
                card.ebay_status = EbayListingStatus.FAILED
                card.ebay_error = f"Inventory creation failed: {str(e)}"
                self.db.update_card(card)
                errors.append({"card_id": card.id, "error": card.ebay_error})
                failed += 1

            return PublishResult(
                total=total,
                published=0,
                failed=failed,
                skipped=skipped,
                errors=errors
            )

        # Remove failed cards
        cards_to_publish = [c for c in cards_to_publish if c.ebay_status == EbayListingStatus.INVENTORY_CREATED]

        if not cards_to_publish:
            return PublishResult(
                total=total,
                published=0,
                failed=failed,
                skipped=skipped,
                errors=errors
            )

        # Step 3: Create offers
        if progress_callback:
            await progress_callback({
                "stage": "offers",
                "current": 0,
                "total": len(cards_to_publish),
                "message": "Creating offers"
            })

        offer_requests = []
        for card in cards_to_publish:
            offer = self.mapper.build_offer(card, card.ebay_sku)
            offer_requests.append(offer)

        try:
            offer_result = await self.client.bulk_create_offers(offer_requests)

            # Process results
            for idx, response in enumerate(offer_result.get("responses", [])):
                if idx >= len(cards_to_publish):
                    break

                card = cards_to_publish[idx]
                status_code = response.get("statusCode", 0)

                if status_code in [200, 201]:
                    card.ebay_offer_id = response.get("offerId", "")
                    card.ebay_status = EbayListingStatus.OFFER_CREATED
                    self.db.update_card(card)
                else:
                    error_msg = response.get("errors", [{}])[0].get("message", "Unknown error")
                    card.ebay_status = EbayListingStatus.FAILED
                    card.ebay_error = f"Offer creation failed: {error_msg}"
                    self.db.update_card(card)
                    errors.append({"card_id": card.id, "error": card.ebay_error})
                    failed += 1

        except Exception as e:
            # Mark all cards as failed
            for card in cards_to_publish:
                card.ebay_status = EbayListingStatus.FAILED
                card.ebay_error = f"Offer creation failed: {str(e)}"
                self.db.update_card(card)
                errors.append({"card_id": card.id, "error": card.ebay_error})
                failed += 1

            return PublishResult(
                total=total,
                published=0,
                failed=failed,
                skipped=skipped,
                errors=errors
            )

        # Remove failed cards
        cards_to_publish = [c for c in cards_to_publish if c.ebay_status == EbayListingStatus.OFFER_CREATED]

        if not cards_to_publish:
            return PublishResult(
                total=total,
                published=0,
                failed=failed,
                skipped=skipped,
                errors=errors
            )

        # Step 4: Publish offers
        if progress_callback:
            await progress_callback({
                "stage": "publishing",
                "current": 0,
                "total": len(cards_to_publish),
                "message": "Publishing offers"
            })

        offer_ids = [card.ebay_offer_id for card in cards_to_publish if card.ebay_offer_id]

        try:
            publish_result = await self.client.bulk_publish_offers(offer_ids)

            # Process results
            for idx, response in enumerate(publish_result.get("responses", [])):
                if idx >= len(cards_to_publish):
                    break

                card = cards_to_publish[idx]
                status_code = response.get("statusCode", 0)

                if status_code in [200, 201]:
                    card.ebay_listing_id = response.get("listingId", "")
                    card.ebay_status = EbayListingStatus.PUBLISHED
                    self.db.update_card(card)
                    published += 1
                else:
                    error_msg = response.get("errors", [{}])[0].get("message", "Unknown error")
                    card.ebay_status = EbayListingStatus.FAILED
                    card.ebay_error = f"Publishing failed: {error_msg}"
                    self.db.update_card(card)
                    errors.append({"card_id": card.id, "error": card.ebay_error})
                    failed += 1

        except Exception as e:
            # Mark all cards as failed
            for card in cards_to_publish:
                card.ebay_status = EbayListingStatus.FAILED
                card.ebay_error = f"Publishing failed: {str(e)}"
                self.db.update_card(card)
                errors.append({"card_id": card.id, "error": card.ebay_error})
                failed += 1

        if progress_callback:
            await progress_callback({
                "stage": "complete",
                "current": total,
                "total": total,
                "message": f"Published {published} cards"
            })

        return PublishResult(
            total=total,
            published=published,
            failed=failed,
            skipped=skipped,
            errors=errors
        )

    async def end_listing(self, card_id: str) -> bool:
        """End an active eBay listing for a card."""
        card = self.db.get_card(card_id)
        if not card:
            raise ValueError(f"Card {card_id} not found")

        if not card.ebay_offer_id:
            raise ValueError(f"Card {card_id} has no active listing")

        try:
            await self.client.end_listing(card.ebay_offer_id)
            card.ebay_status = EbayListingStatus.NOT_LISTED
            card.ebay_listing_id = None
            card.ebay_offer_id = None
            self.db.update_card(card)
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
            await self.client.update_offer_price(card.ebay_offer_id, price_dollars)
            card.price_cents = new_price_cents
            self.db.update_card(card)
            return True
        except Exception as e:
            card.ebay_error = f"Failed to update price: {str(e)}"
            self.db.update_card(card)
            return False
