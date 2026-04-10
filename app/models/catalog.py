from typing import Optional
from pydantic import BaseModel


class CatalogEntry(BaseModel):
    """A product from the TCGCSV catalog."""
    product_id: int  # TCGPlayer product ID - the most important field
    set_name: str
    product_name: str
    number: str
    rarity: Optional[str] = None
    market_price: Optional[float] = None  # in dollars

    class Config:
        from_attributes = True
