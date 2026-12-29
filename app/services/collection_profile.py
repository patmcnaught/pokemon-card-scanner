"""
Collection profile: owner-confirmed facts about the physical collection that
narrow the identification candidate pool (COLLECTION_PROFILE.md).

Only exclusions the owner has confirmed belong here. An exclusion removes
products from the candidate pool; it never adds evidence for the products that
remain (Recognizer.gate requires positive visual support when an exclusion is
what made a candidate unique). Catalog records are never deleted.

Current exclusions:
- exclude_world_championship (owner-confirmed 2026-12-28: "I do not own any
  Pokemon World Championship Deck cards"). Default from the environment variable
  EXCLUDE_WORLD_CHAMPIONSHIP (default true); the persisted setting wins.
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field
from typing import Optional

SETTINGS_KEY = "collection_profile"

WORLD_CHAMPIONSHIP = re.compile(r"(?i)world championship")

# name -> (pattern on "set name + product name", human label)
EXCLUSIONS = {
    "exclude_world_championship": (WORLD_CHAMPIONSHIP, "World Championship Deck"),
}


def _env_bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class CollectionProfile:
    exclude_world_championship: bool = field(default_factory=lambda: _env_bool("EXCLUDE_WORLD_CHAMPIONSHIP", True))
    # Routing (not an identification exclusion): reverse holos are not sold individually
    # (owner, milestone 5). Only a confirmed Reverse Holofoil printing is routed; an uncertain
    # finish is never assumed. The inventory record, price reference and images are kept.
    route_reverse_holo_to_bulk: bool = field(default_factory=lambda: _env_bool("ROUTE_REVERSE_HOLO_TO_BULK", True))

    def excluded_by(self, set_name: str, product_name: str = "") -> Optional[str]:
        """Label of the exclusion that removes this product, or None."""
        text = f"{set_name} {product_name}"
        for key, (pattern, label) in EXCLUSIONS.items():
            if getattr(self, key) and pattern.search(text):
                return label
        return None

    def active(self) -> list[str]:
        return [label for key, (_, label) in EXCLUSIONS.items() if getattr(self, key)]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "CollectionProfile":
        p = cls()
        for k, v in (d or {}).items():
            if k in EXCLUSIONS or k in ROUTING:
                setattr(p, k, bool(v))
        return p

    def update(self, d: dict) -> None:
        """In place, so a recognizer holding this object sees the change immediately."""
        unknown = set(d) - set(EXCLUSIONS) - set(ROUTING)
        if unknown:
            raise ValueError(f"unknown collection profile settings: {sorted(unknown)}")
        for k, v in d.items():
            setattr(self, k, bool(v))


ROUTING = {"route_reverse_holo_to_bulk": "Reverse holos go to bulk (not listed individually)"}


def bulk_routing(profile: CollectionProfile, printing: Optional[str], product=None) -> Optional[str]:
    """Owner routing rule, or None. Only an ordinary reverse holo qualifies: the printing must be
    exactly "Reverse Holofoil" and the product must carry no collectible-variant marker in a
    regular set (app/services/variants.py). Without the product nothing qualifies. Prefer
    routing.route(), which also checks same-number variants and prices."""
    if not profile.route_reverse_holo_to_bulk or product is None:
        return None
    from app.services.variants import ordinary_reverse
    ok, _ = ordinary_reverse(product, printing)
    return "routed to bulk: reverse holos are not listed individually (collection profile setting)" if ok else None


def load(db) -> CollectionProfile:
    """db: anything with get_setting(key, default)."""
    return CollectionProfile.from_dict(db.get_setting(SETTINGS_KEY, None) if db else None)


def save(db, profile: CollectionProfile) -> None:
    db.set_setting(SETTINGS_KEY, profile.to_dict())
