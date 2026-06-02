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

from app.models.card import Identification, Variant, Confidence, GradingAssessment, Language


VARIANT_PROMPT = """This Pokémon card was already identified as "{name}" from "{set_name}" number {number}.
Classify the printing variant only. Look carefully for holographic/shimmering patterns:
- normal: completely matte, no holofoil or shimmer anywhere
- holo: holofoil shimmer ONLY on the main artwork/illustration
- reverse_holo: holofoil shimmer on the card BACKGROUND, borders, or text areas (NOT the artwork). Look for rainbow/prismatic sheen on yellow borders, text boxes, or card frame. Energy and Trainer cards with any holographic pattern are usually reverse_holo
- full_art: full-bleed art spanning the whole card face edge-to-edge
- secret_rare: number exceeds the set size (e.g. 200/197) with special treatment
- other: anything else (promo stamps, special borders, etc.)

Respond with JSON only: {{"variant": "...", "confidence": "high|medium|low"}}"""


FULL_ID_PROMPT = """Identify this Pokémon TCG card.

IMPORTANT: First check if the image is upside down. If the card text/name appears inverted, mentally rotate it 180° before reading. Report "rotated": true if the image was upside down.

Extract:
1. **Card name** - The Pokémon name (e.g. "Tapu Koko", "Charizard ex")
2. **Set code** - The 3-letter code near the card number (bottom right area when correctly oriented). Common codes:
   - ASR = Astral Radiance, LOR = Lost Origin, SIT = Silver Tempest, CRZ = Crown Zenith
   - SVI = Scarlet & Violet, PAL = Paldea Evolved, OBF = Obsidian Flames, PAR = Paradox Rift
   - TEF = Temporal Forces, TWM = Twilight Masquerade, SFA = Shrouded Fable, SCR = Stellar Crown
   - PRE = Prismatic Evolutions, JTG = Journey Together, ASC = Ascended Heroes, POR = Perfect Order
   - DRI = Destined Rivals, SSP = Surging Sparks, PAF = Paldean Fates
   Return the EXACT 3-letter code you see on the card. Read it carefully - codes like DRI and ASC look similar.
3. **Card number** - Format "067/217" near the set code (NOT the 4-digit Pokédex number)
4. **Variant** - Determine the card type:
   - normal: completely matte, no holofoil or shimmer anywhere
   - holo: holofoil shimmer ONLY on the main artwork/illustration area
   - reverse_holo: holofoil shimmer on the card BACKGROUND, borders, or text areas (NOT the artwork)
   - illustration_rare: textured artwork with unique artistic style, no standard Pokemon card frame, artwork extends edge-to-edge with minimal text box
   - special_art_rare: similar to illustration_rare but with alternate art, often featuring dynamic poses or unique backgrounds
   - full_art: artwork covers the entire card face, but retains text boxes and attack info
   - secret_rare: card number exceeds set size (e.g., 200/197)
5. **HP** - The HP value (may be in top right when correctly oriented)
6. **Language** - Detect the card's language from the text:
   - English, Japanese, Korean, Chinese (S), Chinese (T), German, French, Italian, Spanish, Portuguese

JSON only:
{{"name": "", "set": "", "number": "", "variant": "", "hp": "", "language": "English", "confidence": "high|medium|low", "rotated": false}}"""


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
        self.model = model or os.getenv("CLAUDE_MODEL", "claude-sonnet-4-5")

        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY is required")

        self.client = anthropic.Anthropic(api_key=self.api_key)

    def _encode_image(self, image_path: Path, rotation_angle: int = 0) -> tuple[str, str]:
        """Encode image to base64 and determine media type.

        Args:
            image_path: Path to the image file
            rotation_angle: Degrees to rotate the image (0, 90, 180, 270)
        """
        from PIL import Image
        import io

        suffix = image_path.suffix.lower()
        media_type = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }.get(suffix, "image/jpeg")

        if rotation_angle != 0:
            # Rotate image to correct orientation
            # PIL rotates counter-clockwise, so we negate for clockwise rotation
            img = Image.open(image_path)
            img_rotated = img.rotate(-rotation_angle, expand=True)
            buffer = io.BytesIO()
            img_format = "JPEG" if media_type == "image/jpeg" else "PNG"
            img_rotated.save(buffer, format=img_format, quality=95)
            data = base64.standard_b64encode(buffer.getvalue()).decode("utf-8")
        else:
            with open(image_path, "rb") as f:
                data = base64.standard_b64encode(f.read()).decode("utf-8")

        return data, media_type

    def _parse_json_response(self, text: str) -> dict:
        """Extract JSON from Claude's response."""
        import re

        text = text.strip()

        # Try to find JSON in code blocks first
        code_block_match = re.search(r'```(?:json)?\s*\n?([\s\S]*?)\n?```', text)
        if code_block_match:
            text = code_block_match.group(1).strip()
        else:
            # Try to find JSON object directly (starts with { ends with })
            json_match = re.search(r'\{[\s\S]*\}', text)
            if json_match:
                text = json_match.group(0)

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
        image_data, media_type = self._encode_image(image_path, rotation_angle=0)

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

        # Handle empty or invalid variant values
        variant_str = data.get("variant", "normal") or "normal"
        try:
            variant = Variant(variant_str)
        except ValueError:
            variant = Variant.NORMAL

        # Handle empty or invalid confidence values
        conf_str = data.get("confidence", "medium") or "medium"
        try:
            confidence = Confidence(conf_str)
        except ValueError:
            confidence = Confidence.LOW

        return variant, confidence

    def full_identify(self, image_path: Path, rotation_angle: int = 0) -> Identification:
        """
        Perform full card identification using Claude Vision.

        This is the "fallback path" - used when the recognizer has low
        confidence or fails entirely.

        Args:
            image_path: Path to the image file
            rotation_angle: Degrees to rotate the image (0, 90, 180, 270)
        """
        image_data, media_type = self._encode_image(image_path, rotation_angle=rotation_angle)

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

        # Handle empty or invalid variant values
        variant_str = data.get("variant", "normal") or "normal"
        try:
            variant = Variant(variant_str)
        except ValueError:
            variant = Variant.NORMAL

        # Handle empty or invalid confidence values
        conf_str = data.get("confidence", "medium") or "medium"
        try:
            confidence = Confidence(conf_str)
        except ValueError:
            confidence = Confidence.LOW

        # Handle language detection
        lang_str = data.get("language", "English") or "English"
        try:
            language = Language(lang_str)
        except ValueError:
            language = Language.ENGLISH

        return Identification(
            name=data.get("name") or "Unknown",
            set_name=data.get("set") or "Unknown",
            number=data.get("number") or "0",
            variant=variant,
            language=language,
            hp=data.get("hp"),
            confidence=confidence,
            source="claude",
        )

    def assess_grading(self, image_path: Path) -> GradingAssessment:
        """
        Assess card for grading candidacy.

        Analyzes centering, corners, edges, and surface condition.
        """
        image_data, media_type = self._encode_image(image_path, rotation_angle=0)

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
