"""
TCGCSV Catalog Service

Downloads and searches the TCGPlayer Pokemon catalog via TCGCSV.
This is the ONLY reliable source for TCGPlayer product IDs.
"""

import csv
import re
import httpx
import asyncio
from pathlib import Path
from typing import Optional
from dataclasses import dataclass

from app.models.catalog import CatalogEntry


# Set name aliases for common mismatches between recognizer output and TCGCSV
SET_NAME_ALIASES = {
    # Recognizer output -> TCGCSV name
    "sv1": "Scarlet & Violet",
    "sv2": "Paldea Evolved",
    "sv3": "Obsidian Flames",
    "sv3.5": "151",
    "sv4": "Paradox Rift",
    "sv5": "Temporal Forces",
    "sv6": "Twilight Masquerade",
    "swsh1": "Sword & Shield",
    "swsh2": "Rebel Clash",
    "swsh3": "Darkness Ablaze",
    "swsh4": "Vivid Voltage",
    "swsh5": "Battle Styles",
    "swsh6": "Chilling Reign",
    "swsh7": "Evolving Skies",
    "swsh8": "Fusion Strike",
    "swsh9": "Brilliant Stars",
    "swsh10": "Astral Radiance",
    "swsh11": "Lost Origin",
    "swsh12": "Silver Tempest",
    "swsh12.5": "Crown Zenith",
    "base": "Base Set",
    "jungle": "Jungle",
    "fossil": "Fossil",
    "base2": "Base Set 2",
    "rocket": "Team Rocket",
    "gym1": "Gym Heroes",
    "gym2": "Gym Challenge",
    "neo1": "Neo Genesis",
    "neo2": "Neo Discovery",
    "neo3": "Neo Revelation",
    "neo4": "Neo Destiny",
}


def normalize_set_name(name: str) -> str:
    """Normalize set name for matching."""
    # Check aliases first
    lower = name.lower().strip()
    if lower in SET_NAME_ALIASES:
        return SET_NAME_ALIASES[lower].lower()

    # Standard normalization
    normalized = re.sub(r'[^a-z0-9\s]', '', lower)
    normalized = re.sub(r'\s+', ' ', normalized).strip()
    return normalized


def normalize_number(number: str) -> str:
    """Normalize card number for matching."""
    # Remove leading zeros, handle "125/197" -> "125"
    parts = number.split('/')
    base = parts[0].lstrip('0') or '0'
    return base


@dataclass
class SetInfo:
    group_id: int
    name: str
    abbreviation: Optional[str]


class TCGCatalog:
    """
    TCGPlayer Pokemon catalog backed by TCGCSV data.

    TCGCSV provides free access to TCGPlayer's catalog with real product IDs.
    """

    CATEGORY_ID = 3  # Pokemon
    BASE_URL = "https://tcgcsv.com/tcgplayer"

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sets: dict[str, SetInfo] = {}  # normalized name -> SetInfo
        self.products: dict[int, list[CatalogEntry]] = {}  # group_id -> products
        self._loaded = False

    async def refresh(self) -> None:
        """Download fresh catalog data from TCGCSV."""
        async with httpx.AsyncClient(timeout=60.0) as client:
            # Fetch groups (sets)
            print("Fetching Pokemon sets from TCGCSV...")
            resp = await client.get(f"{self.BASE_URL}/{self.CATEGORY_ID}/groups")
            resp.raise_for_status()
            groups_data = resp.json()

            sets_file = self.data_dir / "sets.csv"
            with open(sets_file, 'w', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(['group_id', 'name', 'abbreviation'])
                for group in groups_data.get('results', []):
                    writer.writerow([
                        group['groupId'],
                        group['name'],
                        group.get('abbreviation', '')
                    ])

            print(f"Found {len(groups_data.get('results', []))} sets")

            # Fetch products for each set
            for group in groups_data.get('results', []):
                group_id = group['groupId']
                group_name = group['name']

                print(f"Fetching products for {group_name}...")
                try:
                    resp = await client.get(
                        f"{self.BASE_URL}/{self.CATEGORY_ID}/{group_id}/ProductsAndPrices.csv"
                    )
                    resp.raise_for_status()

                    products_file = self.data_dir / f"products_{group_id}.csv"
                    with open(products_file, 'wb') as f:
                        f.write(resp.content)

                except httpx.HTTPError as e:
                    print(f"  Warning: Failed to fetch {group_name}: {e}")
                    continue

                # Small delay to be nice to the API
                await asyncio.sleep(0.1)

        print("Catalog refresh complete!")
        self._loaded = False  # Force reload

    def load(self) -> None:
        """Load catalog from disk cache."""
        if self._loaded:
            return

        sets_file = self.data_dir / "sets.csv"
        if not sets_file.exists():
            raise FileNotFoundError(
                f"Catalog not found at {self.data_dir}. "
                "Run 'python -m app.catalog refresh' first."
            )

        # Load sets
        self.sets.clear()
        with open(sets_file, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                info = SetInfo(
                    group_id=int(row['group_id']),
                    name=row['name'],
                    abbreviation=row.get('abbreviation') or None
                )
                # Index by normalized name and abbreviation
                self.sets[normalize_set_name(info.name)] = info
                if info.abbreviation:
                    self.sets[normalize_set_name(info.abbreviation)] = info

        # Load products lazily as needed
        self.products.clear()
        self._loaded = True

    def _load_products_for_set(self, group_id: int) -> list[CatalogEntry]:
        """Load products for a specific set."""
        if group_id in self.products:
            return self.products[group_id]

        products_file = self.data_dir / f"products_{group_id}.csv"
        if not products_file.exists():
            self.products[group_id] = []
            return []

        entries = []
        with open(products_file, 'r', encoding='utf-8', errors='replace') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    # TCGCSV columns vary; find the right ones
                    product_id = int(row.get('productId') or row.get('ProductID', 0))
                    if not product_id:
                        continue

                    entry = CatalogEntry(
                        product_id=product_id,
                        set_name=row.get('setName') or row.get('Set Name', ''),
                        product_name=row.get('name') or row.get('Name', ''),
                        number=row.get('number') or row.get('Number', ''),
                        rarity=row.get('rarity') or row.get('Rarity'),
                        market_price=self._parse_price(
                            row.get('marketPrice') or row.get('Market Price')
                        )
                    )
                    entries.append(entry)
                except (ValueError, KeyError) as e:
                    continue

        self.products[group_id] = entries
        return entries

    def _parse_price(self, value: Optional[str]) -> Optional[float]:
        """Parse price string to float."""
        if not value:
            return None
        try:
            # Remove $ and commas
            cleaned = value.replace('$', '').replace(',', '').strip()
            return float(cleaned) if cleaned else None
        except ValueError:
            return None

    def find(
        self,
        set_name: str,
        number: str,
        variant: Optional[str] = None
    ) -> Optional[CatalogEntry]:
        """
        Find a card in the catalog.

        Args:
            set_name: Set name (will be normalized)
            number: Card number (e.g., "125/197" or "125")
            variant: Optional variant to match in product name

        Returns:
            CatalogEntry if found, None otherwise
        """
        self.load()

        # Find the set
        normalized_set = normalize_set_name(set_name)
        set_info = self.sets.get(normalized_set)
        if not set_info:
            # Try fuzzy matching
            for norm_name, info in self.sets.items():
                if normalized_set in norm_name or norm_name in normalized_set:
                    set_info = info
                    break

        if not set_info:
            return None

        # Load and search products
        products = self._load_products_for_set(set_info.group_id)
        normalized_number = normalize_number(number)

        candidates = []
        for product in products:
            product_number = normalize_number(product.number)
            if product_number == normalized_number:
                candidates.append(product)

        if not candidates:
            return None

        # If variant specified, try to match it
        if variant and len(candidates) > 1:
            variant_lower = variant.lower().replace('_', ' ')
            for product in candidates:
                product_name_lower = product.product_name.lower()
                if variant_lower in product_name_lower:
                    return product
                # Handle specific variant keywords
                if variant == "reverse_holo" and "reverse" in product_name_lower:
                    return product
                if variant == "holo" and "holo" in product_name_lower and "reverse" not in product_name_lower:
                    return product

        # Return first match (often the "normal" variant)
        return candidates[0]

    def find_all_variants(
        self,
        set_name: str,
        number: str
    ) -> list[CatalogEntry]:
        """Find all variants of a card (for UI selection)."""
        self.load()

        normalized_set = normalize_set_name(set_name)
        set_info = self.sets.get(normalized_set)
        if not set_info:
            for norm_name, info in self.sets.items():
                if normalized_set in norm_name or norm_name in normalized_set:
                    set_info = info
                    break

        if not set_info:
            return []

        products = self._load_products_for_set(set_info.group_id)
        normalized_number = normalize_number(number)

        return [
            p for p in products
            if normalize_number(p.number) == normalized_number
        ]


# CLI for catalog refresh
if __name__ == "__main__":
    import sys

    async def main():
        data_dir = Path(__file__).parent.parent.parent / "data" / "tcgcsv"
        catalog = TCGCatalog(data_dir)

        if len(sys.argv) > 1 and sys.argv[1] == "refresh":
            await catalog.refresh()
        else:
            print("Usage: python -m app.services.catalog refresh")

    asyncio.run(main())
