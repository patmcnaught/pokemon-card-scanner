"""
Catalog CLI - refresh TCGCSV data

Usage:
    python -m app.catalog refresh
"""

import sys
import asyncio
from pathlib import Path

from app.services.catalog import TCGCatalog


async def main():
    data_dir = Path(__file__).parent.parent / "data" / "tcgcsv"
    catalog = TCGCatalog(data_dir)

    if len(sys.argv) > 1 and sys.argv[1] == "refresh":
        print("Refreshing TCGCSV catalog...")
        await catalog.refresh()
        print("Done!")
    elif len(sys.argv) > 1 and sys.argv[1] == "test":
        # Test lookup
        catalog.load()
        print(f"Loaded {len(catalog.sets)} sets")

        # Test a lookup
        if len(sys.argv) > 3:
            set_name = sys.argv[2]
            number = sys.argv[3]
            result = catalog.find(set_name, number)
            if result:
                print(f"Found: {result}")
            else:
                print(f"Not found: {set_name} #{number}")
    else:
        print("Usage:")
        print("  python -m app.catalog refresh    - Download fresh catalog data")
        print("  python -m app.catalog test <set> <number> - Test lookup")


if __name__ == "__main__":
    asyncio.run(main())
