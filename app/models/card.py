from enum import Enum
from typing import Optional
from pydantic import BaseModel
from pathlib import Path


class CardStatus(str, Enum):
    PENDING = "pending"
    IDENTIFYING = "identifying"
    MATCHED = "matched"
    REVIEW = "review"  # needs manual review (low confidence or no catalog match)
    ERROR = "error"
    QUARANTINED = "quarantined"    # physical sheet whose images could not be paired with certainty
    MISSING_SCAN = "missing_scan"  # physical sheet the scanner skipped (driver sheet-number gap)


class Condition(str, Enum):
    NM = "NM"
    LP = "LP"
    MP = "MP"
    HP = "HP"
    DMG = "DMG"

    def to_tcgplayer(self) -> str:
        """Convert to TCGPlayer condition string."""
        mapping = {
            "NM": "Near Mint",
            "LP": "Lightly Played",
            "MP": "Moderately Played",
            "HP": "Heavily Played",
            "DMG": "Damaged",
        }
        return mapping[self.value]


class Variant(str, Enum):
    NORMAL = "normal"
    HOLO = "holo"
    REVERSE_HOLO = "reverse_holo"
    FULL_ART = "full_art"
    ILLUSTRATION_RARE = "illustration_rare"
    SPECIAL_ART_RARE = "special_art_rare"
    SECRET_RARE = "secret_rare"
    OTHER = "other"


class Language(str, Enum):
    ENGLISH = "English"
    JAPANESE = "Japanese"
    KOREAN = "Korean"
    CHINESE_S = "Chinese (S)"
    CHINESE_T = "Chinese (T)"
    GERMAN = "German"
    FRENCH = "French"
    ITALIAN = "Italian"
    SPANISH = "Spanish"
    PORTUGUESE = "Portuguese"

    def to_tcgplayer(self) -> str:
        """Return TCGPlayer-compatible language string."""
        return self.value


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Identification(BaseModel):
    """Result from the card identifier."""
    name: str
    set_name: str
    number: str
    variant: Variant
    language: Language = Language.ENGLISH
    hp: Optional[str] = None
    confidence: Confidence
    source: str  # "recognizer", "claude", "hybrid"


class CenteringAnalysis(BaseModel):
    """Result from OpenCV centering analysis."""
    left_right: str  # e.g., "55/45"
    top_bottom: str  # e.g., "50/50"
    left_pct: int
    right_pct: int
    top_pct: int
    bottom_pct: int
    grade_estimate: str  # e.g., "PSA 10 eligible"


class GradingAssessment(BaseModel):
    """Result from grading candidacy analysis."""
    centering_score: Optional[str] = None  # e.g., "60/40 L/R, 55/45 T/B"
    corners: Optional[str] = None
    edges: Optional[str] = None
    surface: Optional[str] = None
    likelihood: str  # "high", "medium", "low"
    notes: Optional[str] = None


class Card(BaseModel):
    """A single card in a scanning session."""
    id: str
    filename: str
    path: str  # stored as string for JSON serialization
    status: CardStatus = CardStatus.PENDING
    identification: Optional[Identification] = None
    catalog_entry: Optional["CatalogEntry"] = None
    condition: Condition = Condition.NM
    quantity: int = 1
    price_cents: Optional[int] = None
    centering: Optional[CenteringAnalysis] = None
    grading_assessment: Optional[GradingAssessment] = None
    error: Optional[str] = None
    confirmed: bool = False  # Must be confirmed before counting as processed
    rotation_angle: int = 0  # Pre-processing rotation (0, 90, 180, 270)

    # eBay listing fields
    ebay_sku: Optional[str] = None
    ebay_listing_id: Optional[str] = None
    ebay_offer_id: Optional[str] = None
    ebay_status: str = "not_listed"
    ebay_error: Optional[str] = None
    ebay_image_urls: list[str] = []

    # Physical card pairing (front = filename/path above)
    back_filename: Optional[str] = None
    back_path: Optional[str] = None
    pair_status: str = "unpaired"  # paired | unpaired | missing_back | uncertain
    pair_method: Optional[str] = None  # manifest | filename | alternating_validated
    # Explicit publish approval; cleared whenever listing-relevant data changes
    approved: bool = False

    # Physical inventory (assigned at ingest in feed order; never reused)
    inventory_uuid: Optional[str] = None
    sku: Optional[str] = None
    batch_id: Optional[str] = None
    scan_seq: Optional[int] = None          # physical order within the batch (0-based)
    box: Optional[int] = None
    row: Optional[int] = None
    position: Optional[int] = None
    divider: Optional[int] = None
    location_provisional: bool = False      # sheet count uncertain: recount before trusting

    # Identification, pricing and draft details (JSON): candidates, evidence,
    # printing, pricing, listing_draft, derivatives, condition_reviewed ...
    details: dict = {}

    class Config:
        from_attributes = True


# Forward reference resolution
from .catalog import CatalogEntry
Card.model_rebuild()
