"""
eBay Mapping Service

Maps Pokemon cards to eBay API payloads.
"""

from typing import Optional
from app.models.card import Card, Condition
from app.services.ebay_client import EbayClient


class EbayMapper:
    """Maps Pokemon Card data to eBay listing payloads."""

    def __init__(
        self,
        client: EbayClient,
        category_id: str,
        payment_policy_id: str,
        return_policy_id: str,
        fulfillment_policy_id: str,
        merchant_location_key: str,
        listing_duration: str = "GTC",
    ):
        self.client = client
        self.category_id = category_id
        self.payment_policy_id = payment_policy_id
        self.return_policy_id = return_policy_id
        self.fulfillment_policy_id = fulfillment_policy_id
        self.merchant_location_key = merchant_location_key
        self.listing_duration = listing_duration

        # Metadata cache
        self._condition_descriptors: Optional[dict] = None
        self._item_aspects: Optional[dict] = None

    async def init_metadata(self):
        """Load eBay metadata (aspects and condition descriptors)."""
        self._item_aspects = await self.client.get_item_aspects_for_category(
            self.category_id
        )
        self._condition_descriptors = await self.client.get_condition_descriptors(
            self.category_id
        )

    def build_sku(self, card: Card) -> str:
        """Permanent inventory SKU (falls back to the card id for legacy records)."""
        return card.sku or card.id

    def build_title(self, card: Card) -> str:
        """Build eBay listing title."""
        if not card.identification or not card.catalog_entry:
            return f"Pokemon Card - {card.filename}"

        parts = []

        # Name
        parts.append(card.identification.name)

        # Number
        if card.identification.number:
            parts.append(card.identification.number)

        # Set
        if card.identification.set_name:
            parts.append(card.identification.set_name)

        # Variant (if not normal)
        if card.identification.variant and card.identification.variant != "normal":
            variant_name = card.identification.variant.replace("_", " ").title()
            parts.append(variant_name)

        # Language (if not English)
        if card.identification.language and card.identification.language != "English":
            parts.append(card.identification.language)

        # Add "Pokemon TCG"
        parts.append("Pokemon TCG")

        # Condition
        parts.append(card.condition.value)

        # Build title (eBay max: 80 chars)
        title = " ".join(parts)
        if len(title) > 80:
            title = title[:77] + "..."

        return title

    def build_description(self, card: Card) -> str:
        """Build HTML description for the listing."""
        if not card.identification or not card.catalog_entry:
            return "<p>Pokemon trading card</p>"

        parts = [
            "<div style='font-family: Arial, sans-serif;'>",
            f"<h2>{card.identification.name}</h2>",
            f"<p><strong>Set:</strong> {card.identification.set_name}</p>",
            f"<p><strong>Number:</strong> {card.identification.number}</p>",
            f"<p><strong>Condition:</strong> {card.condition.to_tcgplayer()}</p>",
        ]

        # Add variant info
        if card.identification.variant and card.identification.variant != "normal":
            variant_name = card.identification.variant.replace("_", " ").title()
            parts.append(f"<p><strong>Variant:</strong> {variant_name}</p>")

        # Add HP if available
        if card.identification.hp:
            parts.append(f"<p><strong>HP:</strong> {card.identification.hp}</p>")

        # Add centering info for high-grade cards
        if card.centering and card.grading_assessment:
            if "PSA 9" in card.centering.grade_estimate or "PSA 10" in card.centering.grade_estimate:
                parts.append(f"<p><strong>Centering:</strong> {card.centering.left_right} L/R, {card.centering.top_bottom} T/B</p>")
                parts.append(f"<p><em>{card.centering.grade_estimate}</em></p>")

        parts.append("<p>Authentic Pokemon trading card from a smoke-free collection.</p>")
        parts.append("</div>")

        return "\n".join(parts)

    # Ungraded trading cards (category 183454). Verified 2026-12-28 against
    # developer.ebay.com mip-enum-condition-descriptor-ids-for-trading-cards:
    # condition USED_VERY_GOOD, descriptor 40001 "Card Condition".
    # 400011-400013 are not valid for 183454. There is no value for Damaged.
    CARD_CONDITION_DESCRIPTOR = "40001"
    CARD_CONDITION_VALUES = {
        Condition.NM: "400010",  # Near Mint or Better
        Condition.LP: "400015",  # Lightly Played (Excellent)
        Condition.MP: "400016",  # Moderately Played (Very Good)
        Condition.HP: "400017",  # Heavily Played (Poor)
    }

    def map_condition(self, condition: Condition) -> tuple[str, list[dict]]:
        """
        Map card condition to the eBay condition enum and descriptors.

        The previous mapping sent condition "3000" with free-text descriptor
        names, which the Inventory API does not accept for this category.
        """
        if condition not in self.CARD_CONDITION_VALUES:
            raise ValueError(f"No eBay ungraded card-condition value for {condition.value}; list manually")
        return "USED_VERY_GOOD", [{
            "name": self.CARD_CONDITION_DESCRIPTOR,
            "values": [self.CARD_CONDITION_VALUES[condition]],
        }]

    def build_aspects(self, card: Card) -> dict:
        """Build item specifics (aspects) from card identification."""
        if not card.identification:
            return {}

        aspects = {}

        # Card Name
        aspects["Card Name"] = [card.identification.name]

        # Set
        if card.identification.set_name:
            aspects["Set"] = [card.identification.set_name]

        # Card Number
        if card.identification.number:
            aspects["Card Number"] = [card.identification.number]

        # Language
        aspects["Language"] = [card.identification.language or "English"]

        # Variant/Finish
        if card.identification.variant and card.identification.variant != "normal":
            variant_map = {
                "holo": "Holofoil",
                "reverse_holo": "Reverse Holofoil",
                "full_art": "Full Art",
                "illustration_rare": "Illustration Rare",
                "special_art_rare": "Special Art Rare",
                "secret_rare": "Secret Rare",
            }
            variant_name = variant_map.get(card.identification.variant, "Standard")
            aspects["Finish"] = [variant_name]

        # Game
        aspects["Game"] = ["Pokémon TCG"]

        return aspects

    def build_inventory_item(self, card: Card) -> dict:
        """Build InventoryItem payload for eBay."""
        sku = self.build_sku(card)
        condition_id, condition_descriptors = self.map_condition(card.condition)

        payload = {
            "sku": sku,
            "product": {
                "title": self.build_title(card),
                "description": self.build_description(card),
                "aspects": self.build_aspects(card),
                "imageUrls": card.ebay_image_urls,
            },
            "condition": condition_id,
            "conditionDescriptors": condition_descriptors,
            "availability": {
                "shipToLocationAvailability": {
                    "quantity": card.quantity,
                }
            },
        }

        return payload

    def build_offer(self, card: Card, sku: str) -> dict:
        """Build Offer payload for eBay."""
        # Calculate price in dollars
        price_dollars = (card.price_cents or 0) / 100.0

        payload = {
            "sku": sku,
            "marketplaceId": self.client.marketplace_id,
            "format": "FIXED_PRICE",
            "listingDuration": self.listing_duration,
            "availableQuantity": card.quantity,
            "categoryId": self.category_id,
            "merchantLocationKey": self.merchant_location_key,
            "pricingSummary": {
                "price": {
                    "value": f"{price_dollars:.2f}",
                    "currency": "USD",
                }
            },
            "listingPolicies": {
                "paymentPolicyId": self.payment_policy_id,
                "returnPolicyId": self.return_policy_id,
                "fulfillmentPolicyId": self.fulfillment_policy_id,
            },
        }

        return payload
