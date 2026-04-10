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
    SECRET_RARE = "secret_rare"
    OTHER = "other"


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
    hp: Optional[str] = None
    confidence: Confidence
    source: str  # "recognizer", "claude", "hybrid"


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
    grading_assessment: Optional[GradingAssessment] = None
    error: Optional[str] = None

    class Config:
        from_attributes = True


# Forward reference resolution
from .catalog import CatalogEntry
Card.model_rebuild()
