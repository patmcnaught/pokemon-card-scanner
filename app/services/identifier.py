"""
Hybrid Card Identifier

Combines:
1. pokemon-card-recognizer (GPU, free) for name/set/number
2. Claude Vision (paid) for variant classification
3. Optional grading assessment for high-value cards
"""

import os
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

from card_recognizer.api.card_recognizer import CardRecognizer
from card_recognizer.api.operating_mode import OperatingMode

from app.models.card import Identification, Variant, Confidence, GradingAssessment
from app.services.claude_vision import ClaudeVisionService
from app.services.catalog import TCGCatalog


class HybridIdentifier:
    """
    Hybrid identification pipeline.

    Flow:
    1. Run pokemon-card-recognizer to get name, set, number
    2. Look up card in TCGCSV catalog
    3. If found and multiple variants exist, use Claude Vision for variant
    4. If not found or low confidence, fall back to full Claude Vision ID
    5. Optionally assess grading candidacy for high-value cards
    """

    def __init__(
        self,
        catalog: TCGCatalog,
        claude_service: Optional[ClaudeVisionService] = None,
        grading_threshold: float = 25.0,
    ):
        self.catalog = catalog
        self.claude = claude_service
        self.grading_threshold = grading_threshold

        # Initialize recognizer (this may take a moment)
        self._recognizer: Optional[CardRecognizer] = None
        self._executor = ThreadPoolExecutor(max_workers=2)

    def _get_recognizer(self) -> CardRecognizer:
        """Lazy-load the recognizer."""
        if self._recognizer is None:
            print("Initializing card recognizer (this may take a moment)...")
            self._recognizer = CardRecognizer(
                mode=OperatingMode.SINGLE_IMAGE,
                set_name="master"  # All sets
            )
            print("Card recognizer ready!")
        return self._recognizer

    def _run_recognizer(self, image_path: Path) -> Optional[dict]:
        """
        Run the recognizer on an image.

        Returns dict with name, set, number, or None if failed.
        """
        try:
            recognizer = self._get_recognizer()
            result = recognizer.recognize(str(image_path))

            if result is None or not result:
                return None

            # The recognizer returns different formats depending on version
            # Handle both list and dict returns
            if isinstance(result, list) and len(result) > 0:
                result = result[0]

            if isinstance(result, dict):
                return {
                    "name": result.get("name", ""),
                    "set": result.get("set", ""),
                    "number": result.get("number", ""),
                    "confidence": result.get("confidence", 0.5),
                }

            # Try to extract from result object attributes
            if hasattr(result, 'name'):
                return {
                    "name": getattr(result, 'name', ''),
                    "set": getattr(result, 'set', getattr(result, 'set_name', '')),
                    "number": getattr(result, 'number', ''),
                    "confidence": getattr(result, 'confidence', 0.5),
                }

            return None

        except Exception as e:
            print(f"Recognizer error: {e}")
            return None

    def identify(
        self,
        image_path: Path,
        use_grading: bool = False,
    ) -> tuple[Identification, Optional[GradingAssessment]]:
        """
        Identify a card from an image.

        Args:
            image_path: Path to the card image
            use_grading: Whether to assess grading candidacy

        Returns:
            Tuple of (Identification, optional GradingAssessment)
        """
        grading = None

        # Step 1: Try the recognizer
        recog_result = self._run_recognizer(image_path)

        if recog_result and recog_result.get("confidence", 0) >= 0.5:
            # Good confidence - use recognizer result
            name = recog_result["name"]
            set_name = recog_result["set"]
            number = recog_result["number"]

            # Step 2: Check catalog for variants
            variants = self.catalog.find_all_variants(set_name, number)

            if len(variants) > 1 and self.claude:
                # Multiple variants exist - use Claude for classification
                variant, conf = self.claude.classify_variant(
                    image_path, name, set_name, number
                )
                source = "hybrid"
            else:
                # Single variant or no Claude - default to normal
                variant = Variant.NORMAL
                conf = Confidence.HIGH
                source = "recognizer"

            identification = Identification(
                name=name,
                set_name=set_name,
                number=number,
                variant=variant,
                hp=None,
                confidence=conf,
                source=source,
            )

        elif self.claude:
            # Low confidence or failed - fall back to Claude Vision
            identification = self.claude.full_identify(image_path)

        else:
            # No Claude available and recognizer failed
            identification = Identification(
                name="Unknown",
                set_name="Unknown",
                number="0",
                variant=Variant.NORMAL,
                hp=None,
                confidence=Confidence.LOW,
                source="recognizer",
            )

        # Step 3: Grading assessment (if enabled and high-value)
        if use_grading and self.claude:
            # Look up market price
            catalog_entry = self.catalog.find(
                identification.set_name,
                identification.number,
                identification.variant.value
            )

            if catalog_entry and catalog_entry.market_price:
                if catalog_entry.market_price >= self.grading_threshold:
                    grading = self.claude.assess_grading(image_path)

        return identification, grading

    def identify_sync(
        self,
        image_path: Path,
        use_grading: bool = False,
    ) -> tuple[Identification, Optional[GradingAssessment]]:
        """Synchronous wrapper for identify()."""
        return self.identify(image_path, use_grading)
