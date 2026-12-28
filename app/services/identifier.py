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

# pokemon-card-recognizer is optional: it pins pillow==9.5.0 and pulls torch,
# so it is not installed on sol by default (see DECISIONS.md). Import lazily.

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
        local_vision=None,
    ):
        self.catalog = catalog
        self.claude = claude_service  # only set when CLOUD_AI_ENABLED=true
        self.local = local_vision
        self.grading_threshold = grading_threshold

        # Initialize recognizer (this may take a moment)
        self._recognizer = None
        self._executor = ThreadPoolExecutor(max_workers=2)

    def _get_recognizer(self):
        """Lazy-load the recognizer (raises ImportError when not installed)."""
        if self._recognizer is None:
            from card_recognizer.api.card_recognizer import CardRecognizer
            from card_recognizer.api.operating_mode import OperatingMode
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
            result = recognizer.exec(str(image_path))

            # result is a CardPredictionResult object
            if result is None:
                return None

            # Check if we have any predictions
            if not hasattr(result, 'predictions') or len(result.predictions) == 0:
                print(f"Recognizer returned no predictions for {image_path}")
                return None

            # Get the best prediction (first one, sorted by confidence)
            prediction = result.predictions[0]
            card_index = prediction.card_index_in_reference
            confidence = prediction.conf

            # Look up the card data from the reference
            reference = recognizer.classifier.reference
            if card_index < 0 or card_index >= len(reference.cards):
                print(f"Invalid card index {card_index}")
                return None

            card = reference.cards[card_index]

            # Extract card info
            return {
                "name": card.name,
                "set": card.set.name if hasattr(card, 'set') and card.set else "",
                "number": card.number,
                "confidence": confidence,
            }

        except Exception as e:
            print(f"Recognizer error: {e}")
            import traceback
            traceback.print_exc()
            return None

    def identify(
        self,
        image_path: Path,
        use_grading: bool = False,
        rotation_angle: int = 0,
    ) -> tuple[Identification, Optional[GradingAssessment]]:
        """
        Identify a card from an image.

        Args:
            image_path: Path to the card image
            use_grading: Whether to assess grading candidacy
            rotation_angle: Degrees to rotate the image (0, 90, 180, 270)

        Returns:
            Tuple of (Identification, optional GradingAssessment)
        """
        grading = None

        # Local first. Cloud (if explicitly enabled) only for unresolved cards.
        identification = None
        if self.local:
            try:
                identification = self.local.identify(image_path, rotation_angle=rotation_angle)
            except Exception as e:
                print(f"Local vision failed for {image_path.name}: {e}")
        if self.claude and (identification is None or identification.confidence == Confidence.LOW):
            identification = self.claude.full_identify(image_path, rotation_angle=rotation_angle)
        if identification is not None:
            pass
        else:
            # No Claude available - try the recognizer as fallback
            try:
                recog_result = self._run_recognizer(image_path)
            except ImportError:
                recog_result = None  # optional recognizer not installed

            if recog_result and recog_result.get("confidence", 0) >= 0.5:
                name = recog_result["name"]
                set_name = recog_result["set"]
                number = recog_result["number"]

                identification = Identification(
                    name=name,
                    set_name=set_name,
                    number=number,
                    variant=Variant.NORMAL,
                    hp=None,
                    confidence=Confidence.MEDIUM,
                    source="recognizer",
                )
            else:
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
                identification.variant.value,
                identification.name,
            )

            if catalog_entry and catalog_entry.market_price:
                if catalog_entry.market_price >= self.grading_threshold:
                    grading = self.claude.assess_grading(image_path)

        return identification, grading

    def identify_sync(
        self,
        image_path: Path,
        use_grading: bool = False,
        rotation_angle: int = 0,
    ) -> tuple[Identification, Optional[GradingAssessment]]:
        """Synchronous wrapper for identify()."""
        return self.identify(image_path, use_grading, rotation_angle)
