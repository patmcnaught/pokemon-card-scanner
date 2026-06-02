"""
eBay Listing Models

Pydantic models for eBay listing functionality.
"""

from enum import Enum
from typing import Optional
from pydantic import BaseModel


class EbayListingStatus(str, Enum):
    """Status of a card's eBay listing."""
    NOT_LISTED = "not_listed"
    INVENTORY_CREATED = "inventory_created"
    OFFER_CREATED = "offer_created"
    PUBLISHED = "published"
    FAILED = "failed"


class PublishResult(BaseModel):
    """Result from publishing cards to eBay."""
    total: int
    published: int
    failed: int
    skipped: int
    errors: list[dict]  # [{card_id, error}]


class EbayHealthCheck(BaseModel):
    """eBay configuration health check result."""
    configured: bool
    errors: list[str]
    warnings: list[str] = []


class PublishRequest(BaseModel):
    """Request to publish cards to eBay."""
    card_ids: Optional[list[str]] = None  # None = publish all matched cards


class EbayCardStatus(BaseModel):
    """eBay status for a single card."""
    id: str
    ebay_status: str
    ebay_error: Optional[str] = None
    ebay_listing_id: Optional[str] = None
    ebay_offer_id: Optional[str] = None


class EbaySessionStatus(BaseModel):
    """eBay status for all cards in a session."""
    cards: list[EbayCardStatus]


class PublishProgress(BaseModel):
    """Progress update during eBay publishing."""
    stage: str  # "uploading", "inventory", "offers", "publishing", "complete"
    current: int
    total: int
    card_id: Optional[str] = None
    message: Optional[str] = None
