"""
Catalog API endpoints.

Provides search functionality for manual card identification.
"""

from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.models.catalog import CatalogEntry
from app.services.catalog import TCGCatalog


router = APIRouter(prefix="/api/catalog", tags=["catalog"])

# Service (initialized in main.py)
catalog: Optional[TCGCatalog] = None


def set_catalog(cat: TCGCatalog):
    """Set catalog instance (called from main.py)."""
    global catalog
    catalog = cat


class SearchResult(BaseModel):
    product_id: int
    set_name: str
    product_name: str
    number: str
    rarity: Optional[str]
    market_price: Optional[float]


class SetInfo(BaseModel):
    group_id: int
    name: str
    abbreviation: Optional[str]


@router.get("/search", response_model=list[SearchResult])
async def search_catalog(
    q: str = Query(..., min_length=1, description="Search query (card name or number)"),
    set_name: Optional[str] = Query(None, description="Filter by set name"),
    limit: int = Query(50, ge=1, le=200, description="Maximum results"),
):
    """
    Search the catalog for cards.

    Search by card name, number, or filter by set.
    """
    if not catalog:
        raise HTTPException(503, "Catalog not initialized")

    results = catalog.search(q, set_name=set_name, limit=limit)

    return [
        SearchResult(
            product_id=r.product_id,
            set_name=r.set_name,
            product_name=r.product_name,
            number=r.number,
            rarity=r.rarity,
            market_price=r.market_price,
        )
        for r in results
    ]


@router.get("/sets", response_model=list[SetInfo])
async def list_sets():
    """List all available sets."""
    if not catalog:
        raise HTTPException(503, "Catalog not initialized")

    sets = catalog.list_sets()
    return [SetInfo(**s) for s in sets]


@router.get("/product/{product_id}", response_model=SearchResult)
async def get_product(product_id: int):
    """Get a specific product by ID."""
    if not catalog:
        raise HTTPException(503, "Catalog not initialized")

    entry = catalog.get_by_product_id(product_id)
    if not entry:
        raise HTTPException(404, "Product not found")

    return SearchResult(
        product_id=entry.product_id,
        set_name=entry.set_name,
        product_name=entry.product_name,
        number=entry.number,
        rarity=entry.rarity,
        market_price=entry.market_price,
    )
