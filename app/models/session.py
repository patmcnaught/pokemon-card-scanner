from typing import Optional
from pydantic import BaseModel

from .card import Card, Condition


class BulkSettings(BaseModel):
    """Default settings for bulk operations."""
    condition: Condition = Condition.NM
    price_percent: int = 90  # percentage of market price
    grading_enabled: bool = False
    grading_value_threshold: float = 25.00  # minimum market value to check for grading


class Session(BaseModel):
    """A card scanning/processing session."""
    id: str
    folder: Optional[str] = None  # None if using direct scanner
    cards: list[Card] = []
    bulk_settings: BulkSettings = BulkSettings()
    total_scanned: int = 0
    total_identified: int = 0
    total_matched: int = 0
    total_errors: int = 0

    class Config:
        from_attributes = True
