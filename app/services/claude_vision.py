"""
Claude Vision Service

Uses Claude Sonnet for:
1. Variant classification (normal/holo/reverse_holo/full_art/secret_rare)
2. Full card identification (fallback when recognizer confidence is low)
3. Grading candidacy assessment (optional)
"""

import base64
import json
import os
from pathlib import Path
from typing import Optional

import anthropic

from app.models.card import Identification, Variant, Confidence, GradingAssessment


VARIANT_PROMPT = """This Pokémon card was already identified as "{name}" from "{set_name}" number {number}.
Classify the printing variant only:
- normal: no holofoil anywhere
- holo: holofoil on the artwork only
- reverse_holo: holofoil on the card body/border, not the artwork
- full_art: full-bleed art spanning the whole card face
- secret_rare: number exceeds the set size (e.g. 200/197) with special treatment
- other: anything else (promo stamps, special borders, etc.)

Respond with JSON only: {{"variant": "...", "confidence": "high|medium|low"}}"""


FULL_ID_PROMPT = """Look at this Pokémon card scan. Extract these fields exactly as printed:
1. Card name (e.g. "Charizard ex")
2. Set name (e.g. "Obsidian Flames") - look for set symbol/logo
3. Card number (e.g. "125/197") - bottom of card
4. Variant: normal, holo, reverse_holo, full_art, secret_rare, or other
5. HP if visible

Respond with JSON only:
{{"name": "", "set": "", "number": "", "variant": "", "hp": "", "confidence": "high|medium|low"}}"""


GRADING_PROMPT = """Analyze this Pokémon card scan for PSA/BGS grading potential.

Evaluate:
1. **Centering** - Estimate left/right and top/bottom border ratios (e.g., "55/45 L/R, 50/50 T/B"). Perfect is 50/50.
2. **Corners** - Any whitening, dings, or wear visible?
3. **Edges** - Any nicks, whitening, roughness, or chipping?
4. **Surface** - Any scratches, print lines, debris, or cloudiness?

Based on your analysis, rate the likelihood of achieving PSA 9 or higher:
- high: Card appears pristine, likely 9+
- medium: Minor issues visible, could grade 8-9
- low: Noticeable flaws, likely below 8

Respond with JSON only:
{{"centering": "...", "corners": "...", "edges": "...", "surface": "...", "likelihood": "high|medium|low", "notes": "..."}}"""


class ClaudeVisionService:
    """Claude Vision API wrapper for card analysis."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        self.model = model or os.getenv("CLAUDE_MODEL", "claude-sonnet-4-5-20241022")

        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY is required")

        self.client = anthropic.Anthropic(api_key=self.api_key)

    def _encode_image(self, image_path: Path) -> tuple[str, str]:
        """Encode image to base64 and determine media type."""
        suffix = image_path.suffix.lower()
        media_type = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }.get(suffix, "image/jpeg")

        with open(image_path, "rb") as f:
            data = base64.standard_b64encode(f.read()).decode("utf-8")

        return data, media_type

    def _parse_json_response(self, text: str) -> dict:
        """Extract JSON from Claude's response."""
        # Try to find JSON in the response
        text = text.strip()

        # Remove markdown code blocks if present
        if text.startswith("```"):
            lines = text.split("\n")
            # Remove first and last lines (```json and ```)
            lines = [l for l in lines if not l.startswith("```")]
            text = "\n".join(lines)

        return json.loads(text)

    def classify_variant(
        self,
        image_path: Path,
        name: str,
        set_name: str,
        number: str
    ) -> tuple[Variant, Confidence]:
        """
        Classify card variant using Claude Vision.

        This is the "fast path" - used when the recognizer already identified
        the card but we need to determine the variant.
        """
        image_data, media_type = self._encode_image(image_path)

        prompt = VARIANT_PROMPT.format(name=name, set_name=set_name, number=number)

        message = self.client.messages.create(
            model=self.model,
            max_tokens=256,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": image_data,
                            },
                        },
                        {
                            "type": "text",
                            "text": prompt,
                        },
                    ],
                }
            ],
        )

        response_text = message.content[0].text
        data = self._parse_json_response(response_text)

        variant = Variant(data.get("variant", "normal"))
        confidence = Confidence(data.get("confidence", "medium"))

        return variant, confidence

    def full_identify(self, image_path: Path) -> Identification:
        """
        Perform full card identification using Claude Vision.

        This is the "fallback path" - used when the recognizer has low
        confidence or fails entirely.
        """
        image_data, media_type = self._encode_image(image_path)

        message = self.client.messages.create(
            model=self.model,
            max_tokens=512,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": image_data,
                            },
                        },
                        {
                            "type": "text",
                            "text": FULL_ID_PROMPT,
                        },
                    ],
                }
            ],
        )

        response_text = message.content[0].text
        data = self._parse_json_response(response_text)

        return Identification(
            name=data.get("name", "Unknown"),
            set_name=data.get("set", "Unknown"),
            number=data.get("number", "0"),
            variant=Variant(data.get("variant", "normal")),
            hp=data.get("hp"),
            confidence=Confidence(data.get("confidence", "medium")),
            source="claude",
        )

    def assess_grading(self, image_path: Path) -> GradingAssessment:
        """
        Assess card for grading candidacy.

        Analyzes centering, corners, edges, and surface condition.
        """
        image_data, media_type = self._encode_image(image_path)

        message = self.client.messages.create(
            model=self.model,
            max_tokens=512,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": image_data,
                            },
                        },
                        {
                            "type": "text",
                            "text": GRADING_PROMPT,
                        },
                    ],
                }
            ],
        )

        response_text = message.content[0].text
        data = self._parse_json_response(response_text)

        return GradingAssessment(
            centering_score=data.get("centering"),
            corners=data.get("corners"),
            edges=data.get("edges"),
            surface=data.get("surface"),
            likelihood=data.get("likelihood", "low"),
            notes=data.get("notes"),
        )
