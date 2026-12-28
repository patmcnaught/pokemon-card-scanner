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
# Maps recognizer codes, abbreviations, and common names to TCGCSV set names
SET_NAME_ALIASES = {
    # ========== Scarlet & Violet Era ==========
    # Main sets
    "sv1": "SV01: Scarlet & Violet Base Set",
    "svi": "SV01: Scarlet & Violet Base Set",
    "scarlet violet": "SV01: Scarlet & Violet Base Set",
    "scarlet & violet": "SV01: Scarlet & Violet Base Set",
    "sv2": "SV02: Paldea Evolved",
    "pal": "SV02: Paldea Evolved",
    "paldea evolved": "SV02: Paldea Evolved",
    "sv3": "SV03: Obsidian Flames",
    "obf": "SV03: Obsidian Flames",
    "obsidian flames": "SV03: Obsidian Flames",
    "sv3.5": "SV: Scarlet & Violet 151",
    "sv3pt5": "SV: Scarlet & Violet 151",
    "151": "SV: Scarlet & Violet 151",
    "mew": "SV: Scarlet & Violet 151",
    "sv4": "SV04: Paradox Rift",
    "par": "SV04: Paradox Rift",
    "paradox rift": "SV04: Paradox Rift",
    "sv5": "SV05: Temporal Forces",
    "tef": "SV05: Temporal Forces",
    "temporal forces": "SV05: Temporal Forces",
    "sv6": "SV06: Twilight Masquerade",
    "twm": "SV06: Twilight Masquerade",
    "twilight masquerade": "SV06: Twilight Masquerade",
    "sv7": "SV07: Stellar Crown",
    "scr": "SV07: Stellar Crown",
    "stellar crown": "SV07: Stellar Crown",
    "sv8": "SV08: Surging Sparks",
    "ssp": "SV08: Surging Sparks",
    "surging sparks": "SV08: Surging Sparks",
    "sv9": "SV09: Journey Together",
    "jtg": "SV09: Journey Together",
    "journey together": "SV09: Journey Together",
    "sv10": "SV10: Destined Rivals",
    "dri": "SV10: Destined Rivals",
    "destined rivals": "SV10: Destined Rivals",
    # SV Special sets
    "svp": "SV: Scarlet & Violet Promo Cards",
    "sv promos": "SV: Scarlet & Violet Promo Cards",
    "paf": "SV: Paldean Fates",
    "paldean fates": "SV: Paldean Fates",
    "pre": "SV: Prismatic Evolutions",
    "prismatic evolutions": "SV: Prismatic Evolutions",
    "sfa": "SV: Shrouded Fable",
    "shrouded fable": "SV: Shrouded Fable",
    "blk": "SV: Black Bolt",
    "black bolt": "SV: Black Bolt",
    "wht": "SV: White Flare",
    "white flare": "SV: White Flare",

    # ========== Mega Evolution Era ==========
    "me1": "ME01: Mega Evolution",
    "me01": "ME01: Mega Evolution",
    "meg": "ME01: Mega Evolution",
    "mega evolution": "ME01: Mega Evolution",
    "me2": "ME02: Phantasmal Flames",
    "me02": "ME02: Phantasmal Flames",
    "pfl": "ME02: Phantasmal Flames",
    "phantasmal flames": "ME02: Phantasmal Flames",
    "me3": "ME03: Perfect Order",
    "me03": "ME03: Perfect Order",
    "por": "ME03: Perfect Order",
    "perfect order": "ME03: Perfect Order",
    "me4": "ME04: Chaos Rising",
    "me04": "ME04: Chaos Rising",
    "cri": "ME04: Chaos Rising",
    "chaos rising": "ME04: Chaos Rising",
    "asc": "ME: Ascended Heroes",
    "ascended heroes": "ME: Ascended Heroes",
    "mep": "ME: Mega Evolution Promo",
    "me promos": "ME: Mega Evolution Promo",
    "mee": "MEE: Mega Evolution Energies",

    # ========== Sword & Shield Era ==========
    "swsh1": "SWSH01: Sword & Shield Base Set",
    "swsh01": "SWSH01: Sword & Shield Base Set",
    "sword shield": "SWSH01: Sword & Shield Base Set",
    "sword & shield": "SWSH01: Sword & Shield Base Set",
    "swsh2": "SWSH02: Rebel Clash",
    "swsh02": "SWSH02: Rebel Clash",
    "rebel clash": "SWSH02: Rebel Clash",
    "swsh3": "SWSH03: Darkness Ablaze",
    "swsh03": "SWSH03: Darkness Ablaze",
    "darkness ablaze": "SWSH03: Darkness Ablaze",
    "swsh4": "SWSH04: Vivid Voltage",
    "swsh04": "SWSH04: Vivid Voltage",
    "vivid voltage": "SWSH04: Vivid Voltage",
    "swsh5": "SWSH05: Battle Styles",
    "swsh05": "SWSH05: Battle Styles",
    "battle styles": "SWSH05: Battle Styles",
    "swsh6": "SWSH06: Chilling Reign",
    "swsh06": "SWSH06: Chilling Reign",
    "chilling reign": "SWSH06: Chilling Reign",
    "swsh7": "SWSH07: Evolving Skies",
    "swsh07": "SWSH07: Evolving Skies",
    "evolving skies": "SWSH07: Evolving Skies",
    "swsh8": "SWSH08: Fusion Strike",
    "swsh08": "SWSH08: Fusion Strike",
    "fusion strike": "SWSH08: Fusion Strike",
    "swsh9": "SWSH09: Brilliant Stars",
    "swsh09": "SWSH09: Brilliant Stars",
    "brilliant stars": "SWSH09: Brilliant Stars",
    "swsh10": "SWSH10: Astral Radiance",
    "astral radiance": "SWSH10: Astral Radiance",
    "swsh11": "SWSH11: Lost Origin",
    "lost origin": "SWSH11: Lost Origin",
    "swsh12": "SWSH12: Silver Tempest",
    "silver tempest": "SWSH12: Silver Tempest",
    "swsh12.5": "Crown Zenith",
    "crz": "Crown Zenith",
    "crown zenith": "Crown Zenith",
    # SWSH Special sets
    "swsd": "SWSH: Sword & Shield Promo Cards",
    "swsh promos": "SWSH: Sword & Shield Promo Cards",
    "shf": "Shining Fates",
    "shining fates": "Shining Fates",
    "chp": "Champion's Path",
    "champions path": "Champion's Path",
    "clb": "Celebrations",
    "celebrations": "Celebrations",
    "pgo": "Pokemon GO",
    "pokemon go": "Pokemon GO",

    # ========== Sun & Moon Era ==========
    "sm1": "SM Base Set",
    "sm01": "SM Base Set",
    "sm base": "SM Base Set",
    "sun moon": "SM Base Set",
    "sun & moon": "SM Base Set",
    "sm2": "SM - Guardians Rising",
    "sm02": "SM - Guardians Rising",
    "guardians rising": "SM - Guardians Rising",
    "sm3": "SM - Burning Shadows",
    "sm03": "SM - Burning Shadows",
    "burning shadows": "SM - Burning Shadows",
    "sm4": "SM - Crimson Invasion",
    "sm04": "SM - Crimson Invasion",
    "crimson invasion": "SM - Crimson Invasion",
    "sm5": "SM - Ultra Prism",
    "sm05": "SM - Ultra Prism",
    "ultra prism": "SM - Ultra Prism",
    "sm6": "SM - Forbidden Light",
    "sm06": "SM - Forbidden Light",
    "forbidden light": "SM - Forbidden Light",
    "sm7": "SM - Celestial Storm",
    "sm07": "SM - Celestial Storm",
    "ces": "SM - Celestial Storm",
    "celestial storm": "SM - Celestial Storm",
    "sm8": "SM - Lost Thunder",
    "sm08": "SM - Lost Thunder",
    "lost thunder": "SM - Lost Thunder",
    "sm9": "SM - Team Up",
    "sm09": "SM - Team Up",
    "team up": "SM - Team Up",
    "sm10": "SM - Unbroken Bonds",
    "unbroken bonds": "SM - Unbroken Bonds",
    "sm11": "SM - Unified Minds",
    "unified minds": "SM - Unified Minds",
    "sm12": "SM - Cosmic Eclipse",
    "cosmic eclipse": "SM - Cosmic Eclipse",
    # SM Special sets
    "smp": "SM Promos",
    "sm promos": "SM Promos",
    "hif": "Hidden Fates",
    "hidden fates": "Hidden Fates",
    "drm": "Dragon Majesty",
    "dragon majesty": "Dragon Majesty",
    "shl": "Shining Legends",
    "shining legends": "Shining Legends",
    "dep": "Detective Pikachu",
    "detective pikachu": "Detective Pikachu",

    # ========== XY Era ==========
    "xy": "XY Base Set",
    "xy1": "XY Base Set",
    "xy base": "XY Base Set",
    "flf": "XY - Flashfire",
    "flashfire": "XY - Flashfire",
    "ffi": "XY - Furious Fists",
    "furious fists": "XY - Furious Fists",
    "phf": "XY - Phantom Forces",
    "phantom forces": "XY - Phantom Forces",
    "prc": "XY - Primal Clash",
    "primal clash": "XY - Primal Clash",
    "ros": "XY - Roaring Skies",
    "roaring skies": "XY - Roaring Skies",
    "aor": "XY - Ancient Origins",
    "ancient origins": "XY - Ancient Origins",
    "bkt": "XY - BREAKthrough",
    "breakthrough": "XY - BREAKthrough",
    "bkp": "XY - BREAKpoint",
    "breakpoint": "XY - BREAKpoint",
    "fco": "XY - Fates Collide",
    "fates collide": "XY - Fates Collide",
    "sts": "XY - Steam Siege",
    "steam siege": "XY - Steam Siege",
    "evo": "XY - Evolutions",
    "evolutions": "XY - Evolutions",
    "gen": "Generations",
    "generations": "Generations",

    # ========== Black & White Era ==========
    "bw": "Black and White",
    "bw1": "Black and White",
    "blw": "Black and White",
    "black white": "Black and White",
    "epo": "Emerging Powers",
    "emerging powers": "Emerging Powers",
    "nvi": "Noble Victories",
    "noble victories": "Noble Victories",
    "nxd": "Next Destinies",
    "next destinies": "Next Destinies",
    "dex": "Dark Explorers",
    "dark explorers": "Dark Explorers",
    "drx": "Dragons Exalted",
    "dragons exalted": "Dragons Exalted",
    "drv": "Dragon Vault",
    "dragon vault": "Dragon Vault",
    "bcr": "Boundaries Crossed",
    "boundaries crossed": "Boundaries Crossed",
    "pls": "Plasma Storm",
    "plasma storm": "Plasma Storm",
    "plf": "Plasma Freeze",
    "plasma freeze": "Plasma Freeze",
    "plb": "Plasma Blast",
    "plasma blast": "Plasma Blast",
    "ltr": "Legendary Treasures",
    "legendary treasures": "Legendary Treasures",

    # ========== HeartGold SoulSilver Era ==========
    "hs": "HeartGold SoulSilver",
    "hgss": "HeartGold SoulSilver",
    "heartgold soulsilver": "HeartGold SoulSilver",
    "ul": "Unleashed",
    "unleashed": "Unleashed",
    "ud": "Undaunted",
    "undaunted": "Undaunted",
    "tm": "Triumphant",
    "triumphant": "Triumphant",
    "cl": "Call of Legends",
    "call of legends": "Call of Legends",

    # ========== Diamond & Pearl Era ==========
    "dp": "Diamond and Pearl",
    "dp1": "Diamond and Pearl",
    "diamond pearl": "Diamond and Pearl",
    "mt": "Mysterious Treasures",
    "mysterious treasures": "Mysterious Treasures",
    "sw": "Secret Wonders",
    "secret wonders": "Secret Wonders",
    "ge": "Great Encounters",
    "great encounters": "Great Encounters",
    "md": "Majestic Dawn",
    "majestic dawn": "Majestic Dawn",
    "la": "Legends Awakened",
    "legends awakened": "Legends Awakened",
    "sf": "Stormfront",
    "stormfront": "Stormfront",
    "pl": "Platinum",
    "platinum": "Platinum",
    "rr": "Rising Rivals",
    "rising rivals": "Rising Rivals",
    "sv": "Supreme Victors",
    "supreme victors": "Supreme Victors",
    "ar": "Arceus",
    "arceus": "Arceus",

    # ========== EX Era (Ruby & Sapphire) ==========
    "rs": "Ruby and Sapphire",
    "ruby sapphire": "Ruby and Sapphire",
    "ss": "Sandstorm",
    "sandstorm": "Sandstorm",
    "dr": "Dragon",
    "dragon": "Dragon",
    "ma": "Team Magma vs Team Aqua",
    "team magma team aqua": "Team Magma vs Team Aqua",
    "hl": "Hidden Legends",
    "hidden legends": "Hidden Legends",
    "rg": "FireRed & LeafGreen",
    "firered leafgreen": "FireRed & LeafGreen",
    "ds": "Delta Species",
    "delta species": "Delta Species",
    "lm": "Legend Maker",
    "legend maker": "Legend Maker",
    "hp": "Holon Phantoms",
    "holon phantoms": "Holon Phantoms",
    "cg": "Crystal Guardians",
    "crystal guardians": "Crystal Guardians",
    "df": "Dragon Frontiers",
    "dragon frontiers": "Dragon Frontiers",
    "pk": "Power Keepers",
    "power keepers": "Power Keepers",

    # ========== e-Card Era ==========
    "ex": "Expedition",
    "expedition": "Expedition",
    "aq": "Aquapolis",
    "aquapolis": "Aquapolis",
    "sk": "Skyridge",
    "skyridge": "Skyridge",

    # ========== Neo Era ==========
    "neo1": "Neo Genesis",
    "n1": "Neo Genesis",
    "neo genesis": "Neo Genesis",
    "neo2": "Neo Discovery",
    "n2": "Neo Discovery",
    "neo discovery": "Neo Discovery",
    "neo3": "Neo Revelation",
    "n3": "Neo Revelation",
    "neo revelation": "Neo Revelation",
    "neo4": "Neo Destiny",
    "n4": "Neo Destiny",
    "neo destiny": "Neo Destiny",

    # ========== Gym Era ==========
    "gym1": "Gym Heroes",
    "g1": "Gym Heroes",
    "gym heroes": "Gym Heroes",
    "gym2": "Gym Challenge",
    "g2": "Gym Challenge",
    "gym challenge": "Gym Challenge",

    # ========== Classic Era ==========
    "base": "Base Set",
    "bs": "Base Set",
    "base set": "Base Set",
    "bss": "Base Set (Shadowless)",
    "shadowless": "Base Set (Shadowless)",
    "jungle": "Jungle",
    "ju": "Jungle",
    "fossil": "Fossil",
    "fo": "Fossil",
    "base2": "Base Set 2",
    "bs2": "Base Set 2",
    "base set 2": "Base Set 2",
    "rocket": "Team Rocket",
    "tr": "Team Rocket",
    "team rocket": "Team Rocket",
    "lc": "Legendary Collection",
    "legendary collection": "Legendary Collection",

    # ========== Southern Islands ==========
    "si": "Southern Islands",
    "southern islands": "Southern Islands",
}


def normalize_set_name(name: str) -> str:
    """Normalize set name for matching."""
    lower = name.lower().strip()

    # Check aliases first - get the canonical name
    if lower in SET_NAME_ALIASES:
        lower = SET_NAME_ALIASES[lower].lower()

    # Standard normalization - remove special chars, collapse whitespace
    normalized = re.sub(r'[^a-z0-9\s]', '', lower)
    normalized = re.sub(r'\s+', ' ', normalized).strip()
    return normalized


def normalize_number(number: str) -> tuple[str, Optional[int]]:
    """
    Normalize card number for matching.

    Returns (base_number, set_size) tuple.
    Base number has leading zeros stripped.
    Set size is the denominator if present (e.g., 88 from "012/088").
    """
    parts = number.split('/')
    base = parts[0].lstrip('0') or '0'
    set_size = None
    if len(parts) == 2:
        try:
            set_size = int(parts[1])
        except ValueError:
            pass
    return (base, set_size)


def numbers_match(query_number: str, product_number: str) -> bool:
    """
    Check if a query number matches a product number.

    If the query includes a set size (e.g., "012/088"), only match products
    with the same set size. This prevents matching "012/088" to "012/197".
    """
    query_base, query_size = normalize_number(query_number)
    product_base, product_size = normalize_number(product_number)

    # Base numbers must match
    if query_base != product_base:
        return False

    # If query specifies a set size, product must have same set size
    if query_size is not None and product_size is not None:
        return query_size == product_size

    # If query has no set size, match any product with same base
    return True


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

    # TCGCSV blocks the default python-httpx User-Agent (HTTP 401). Generic, no personal details.
    USER_AGENT = "pokemon-card-scanner/0.2 (personal inventory tool)"
    # 3 = Pokemon (English and other Western languages), 85 = Pokemon Japan
    CATEGORIES = (3, 85)

    async def refresh(self) -> None:
        """Download fresh catalog data from TCGCSV (products and per-printing prices)."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=60.0, headers={"User-Agent": self.USER_AGENT}) as client:
            for category in self.CATEGORIES:
                print(f"Fetching sets for category {category}...")
                resp = await client.get(f"{self.BASE_URL}/{category}/groups")
                resp.raise_for_status()
                groups = resp.json().get("results", [])
                # sets.csv stays category 3 for the legacy loader; others get their own file
                sets_file = self.data_dir / ("sets.csv" if category == self.CATEGORY_ID else f"sets_{category}.csv")
                with open(sets_file, "w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(["group_id", "name", "abbreviation"])
                    for group in groups:
                        writer.writerow([group["groupId"], group["name"], group.get("abbreviation", "")])
                print(f"Found {len(groups)} sets")
                for group in groups:
                    group_id = group["groupId"]
                    try:
                        resp = await client.get(f"{self.BASE_URL}/{category}/{group_id}/ProductsAndPrices.csv")
                        resp.raise_for_status()
                        tmp = self.data_dir / f"products_{group_id}.csv.part"
                        tmp.write_bytes(resp.content)
                        tmp.replace(self.data_dir / f"products_{group_id}.csv")
                    except httpx.HTTPError as e:
                        print(f"  Warning: failed to fetch {group['name']}: {e}")
                        continue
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

        # Get set name from group_id
        set_name = ""
        for info in self.sets.values():
            if info.group_id == group_id:
                set_name = info.name
                break

        entries = []
        with open(products_file, 'r', encoding='utf-8', errors='replace') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    # TCGCSV columns: productId, name, extNumber, extRarity, marketPrice
                    product_id = int(row.get('productId') or row.get('ProductID', 0))
                    if not product_id:
                        continue

                    entry = CatalogEntry(
                        product_id=product_id,
                        set_name=set_name,
                        product_name=row.get('name') or row.get('Name', ''),
                        number=row.get('extNumber') or row.get('number') or '',
                        rarity=row.get('extRarity') or row.get('rarity'),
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

    def _extract_set_size(self, number: str) -> Optional[int]:
        """Extract set size from card number like '048/217' -> 217."""
        if '/' in number:
            parts = number.split('/')
            if len(parts) == 2:
                try:
                    return int(parts[1])
                except ValueError:
                    pass
        return None

    def _find_in_set(
        self,
        set_info: 'SetInfo',
        number: str,
        variant: Optional[str] = None,
        card_name: Optional[str] = None
    ) -> Optional[CatalogEntry]:
        """Search for a card within a specific set."""
        products = self._load_products_for_set(set_info.group_id)

        candidates = []
        for product in products:
            if numbers_match(number, product.number):
                candidates.append(product)

        if not candidates:
            return None

        # If card name specified, filter by name to avoid wrong matches
        if card_name:
            # Normalize the card name - extract base Pokemon name (first word)
            name_lower = card_name.lower().split()[0]
            # Remove common suffixes
            for suffix in ['-ex', '-gx', '-v', '-vmax', '-vstar']:
                name_lower = name_lower.replace(suffix, '')
            name_lower = name_lower.strip()

            name_matches = []
            for product in candidates:
                # Extract base Pokemon name from product name (before " - ")
                product_base = product.product_name.split(' - ')[0].lower()
                product_first_word = product_base.split()[0] if product_base else ''

                # Check if Pokemon name matches
                if name_lower == product_first_word:
                    name_matches.append(product)

            if name_matches:
                candidates = name_matches
            else:
                # Name didn't match any candidate - return None so we can try fallback search
                return None

        # If variant specified, try to match it
        if variant and len(candidates) > 1:
            variant_lower = variant.lower().replace('_', ' ')
            for product in candidates:
                product_name_lower = product.product_name.lower()
                if variant_lower in product_name_lower:
                    return product
                if variant == "reverse_holo" and "reverse" in product_name_lower:
                    return product
                if variant == "holo" and "holo" in product_name_lower and "reverse" not in product_name_lower:
                    return product

        return candidates[0]

    def find(
        self,
        set_name: str,
        number: str,
        variant: Optional[str] = None,
        card_name: Optional[str] = None
    ) -> Optional[CatalogEntry]:
        """
        Find a card in the catalog.

        Uses set name matching first, then falls back to set size matching
        based on the card number (e.g., '048/217' -> look for sets with 217 cards).

        Args:
            set_name: Set name (will be normalized)
            number: Card number (e.g., "125/197" or "125")
            variant: Optional variant to match in product name
            card_name: Optional card name to verify match (e.g., "Decidueye ex")

        Returns:
            CatalogEntry if found, None otherwise
        """
        self.load()

        # Try exact set name match first
        normalized_set = normalize_set_name(set_name)
        set_info = self.sets.get(normalized_set)

        if set_info:
            result = self._find_in_set(set_info, number, variant, card_name)
            if result:
                return result

        # Set name didn't match - try using set size from card number
        # e.g., "048/217" means this is from a set with ~217 cards
        set_size = self._extract_set_size(number)
        if set_size:
            # Search sets that have products with matching set size
            seen_group_ids = set()
            for info in self.sets.values():
                if info.group_id in seen_group_ids:
                    continue
                seen_group_ids.add(info.group_id)

                products = self._load_products_for_set(info.group_id)
                if not products:
                    continue

                # Check if this set has cards with matching set size
                for product in products:
                    if '/' in product.number:
                        try:
                            product_set_size = int(product.number.split('/')[1])
                            if product_set_size == set_size:
                                # This set has the right size, search for our card
                                result = self._find_in_set(info, number, variant, card_name)
                                if result:
                                    return result
                                break  # Move to next set
                        except ValueError:
                            continue

        # Fallback: if we have a card name, search by name across all sets
        if card_name and card_name.lower() not in ['unknown', 'unable to determine', 'card back', 'n/a']:
            results = self.search(card_name, limit=10)
            if results:
                # Try to match by number if possible
                base_number, _ = normalize_number(number)
                for result in results:
                    result_base, _ = normalize_number(result.number)
                    if result_base == base_number:
                        return result
                # No number match, return first result
                return results[0]

        return None

    def find_all_variants(
        self,
        set_name: str,
        number: str
    ) -> list[CatalogEntry]:
        """Find all variants of a card (for UI selection)."""
        self.load()

        normalized_set = normalize_set_name(set_name)
        set_info = self.sets.get(normalized_set)

        # If no direct match, try set size matching
        if not set_info:
            set_size = self._extract_set_size(number)
            if set_size:
                seen_group_ids = set()
                for info in self.sets.values():
                    if info.group_id in seen_group_ids:
                        continue
                    seen_group_ids.add(info.group_id)

                    products = self._load_products_for_set(info.group_id)
                    for product in products:
                        if '/' in product.number:
                            try:
                                product_set_size = int(product.number.split('/')[1])
                                if product_set_size == set_size:
                                    set_info = info
                                    break
                            except ValueError:
                                continue
                    if set_info:
                        break

        if not set_info:
            return []

        products = self._load_products_for_set(set_info.group_id)

        return [
            p for p in products
            if numbers_match(number, p.number)
        ]

    def search(
        self,
        query: str,
        set_name: Optional[str] = None,
        limit: int = 50
    ) -> list[CatalogEntry]:
        """
        Search the catalog by name, number, or set.

        Args:
            query: Search query (card name or number)
            set_name: Optional set name to filter by
            limit: Maximum results to return

        Returns:
            List of matching CatalogEntry objects
        """
        self.load()

        query_lower = query.lower().strip()
        # Normalize query - replace hyphens with spaces for better matching
        query_normalized = query_lower.replace('-', ' ').replace('  ', ' ')
        results = []

        # Determine which sets to search
        if set_name:
            normalized_set = normalize_set_name(set_name)
            set_info = self.sets.get(normalized_set)
            if not set_info:
                # Try fuzzy match
                for norm_name, info in self.sets.items():
                    if normalized_set in norm_name or norm_name in normalized_set:
                        set_info = info
                        break
            sets_to_search = [set_info] if set_info else []
        else:
            # Search all sets
            sets_to_search = list(self.sets.values())

        for set_info in sets_to_search:
            products = self._load_products_for_set(set_info.group_id)

            for product in products:
                # Match by name (normalize both for comparison)
                product_name_normalized = product.product_name.lower().replace('-', ' ')
                if query_normalized in product_name_normalized or query_lower in product_name_normalized:
                    results.append(product)
                    continue

                # Match by number
                if query_lower == normalize_number(product.number):
                    results.append(product)
                    continue

                # Match by exact number with slash
                if query_lower == product.number.lower():
                    results.append(product)
                    continue

            if len(results) >= limit:
                break

        # Sort by relevance (exact name matches first, then by set)
        def sort_key(entry):
            name_lower = entry.product_name.lower()
            # Exact match
            if name_lower == query_lower:
                return (0, entry.set_name, entry.number)
            # Starts with query
            if name_lower.startswith(query_lower):
                return (1, entry.set_name, entry.number)
            # Contains query
            return (2, entry.set_name, entry.number)

        results.sort(key=sort_key)

        return results[:limit]

    def get_by_product_id(self, product_id: int) -> Optional[CatalogEntry]:
        """Get a catalog entry by its TCGPlayer product ID."""
        self.load()

        # Search all loaded products
        for group_id, products in self.products.items():
            for product in products:
                if product.product_id == product_id:
                    return product

        # If not found in loaded products, search all sets
        for set_info in set(self.sets.values()):
            if set_info.group_id in self.products:
                continue  # Already searched
            products = self._load_products_for_set(set_info.group_id)
            for product in products:
                if product.product_id == product_id:
                    return product

        return None

    def list_sets(self) -> list[dict]:
        """List all available sets."""
        self.load()

        # Deduplicate sets (some are indexed by both name and abbreviation)
        seen = set()
        sets = []
        for set_info in self.sets.values():
            if set_info.group_id not in seen:
                seen.add(set_info.group_id)
                sets.append({
                    "group_id": set_info.group_id,
                    "name": set_info.name,
                    "abbreviation": set_info.abbreviation,
                })

        # Sort by name
        sets.sort(key=lambda s: s["name"])
        return sets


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
