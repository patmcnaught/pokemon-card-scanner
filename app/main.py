"""
Pokemon Card Scanner - FastAPI Application

A local web app for batch-scanning Pokemon cards and exporting to TCGPlayer CSV.
"""

import os
from pathlib import Path
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from app.routers import sessions, scanner, images, collection, ebay
from app.routers import catalog as catalog_router
from app.services.catalog import TCGCatalog
from app.services.identifier import HybridIdentifier
from app.services.claude_vision import ClaudeVisionService
from app.services.watcher import FileWatcherService, set_watcher, notify_new_file
from app.services.ebay_client import EbayClient
from app.services.ebay_mapping import EbayMapper
from app.services.ebay_listing import EbayListingService
from app.services.database import get_database


# Load environment variables
load_dotenv()

# Configuration
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "9000"))
DATA_DIR = Path(__file__).parent.parent / "data"
CATALOG_DIR = DATA_DIR / "tcgcsv"
GRADING_THRESHOLD = float(os.getenv("GRADING_VALUE_THRESHOLD", "25.0"))
NAS_SCAN_PATH = Path(os.getenv("NAS_SCAN_PATH", "/mnt/192.168.1.186/card-scans"))
BATCH_GAP_MINUTES = int(os.getenv("BATCH_GAP_MINUTES", "5"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler - initialize services."""

    # Initialize catalog
    catalog = TCGCatalog(CATALOG_DIR)
    try:
        catalog.load()
        print(f"Loaded catalog with {len(catalog.sets)} sets")
    except FileNotFoundError:
        print("Warning: Catalog not found. Run 'python -m app.catalog refresh' first.")

    # Initialize Claude Vision (if API key available)
    # Paid cloud inference is off unless CLOUD_AI_ENABLED=true (and a key is set).
    claude_service = None
    api_key = os.getenv("ANTHROPIC_API_KEY") if os.getenv("CLOUD_AI_ENABLED", "false").lower() == "true" else None
    if api_key:
        claude_service = ClaudeVisionService(api_key=api_key)
        print("Claude Vision service initialized")
    else:
        print("Cloud AI disabled (set CLOUD_AI_ENABLED=true and ANTHROPIC_API_KEY to enable).")

    local_vision = None
    if os.getenv("LOCAL_VISION_ENABLED", "true").lower() == "true":
        from app.services.local_vision import OllamaVisionIdentifier
        local_vision = OllamaVisionIdentifier()
        print(f"Local vision: {local_vision.health()}")

    # Initialize hybrid identifier
    identifier = HybridIdentifier(
        catalog=catalog,
        claude_service=claude_service,
        grading_threshold=GRADING_THRESHOLD,
        local_vision=local_vision,
    )
    print("Hybrid identifier ready")

    # Inject services into routers
    sessions.set_services(catalog, identifier)
    catalog_router.set_catalog(catalog)
    collection.set_catalog(catalog)

    # Initialize eBay services (if configured)
    ebay_client = None
    ebay_mapper = None
    ebay_listing_service = None
    ebay_enabled = False

    ebay_required_vars = [
        "EBAY_CLIENT_ID",
        "EBAY_CLIENT_SECRET",
        "EBAY_REFRESH_TOKEN",
        "EBAY_PAYMENT_POLICY_ID",
        "EBAY_RETURN_POLICY_ID",
        "EBAY_FULFILLMENT_POLICY_ID",
        "EBAY_MERCHANT_LOCATION_KEY",
    ]

    if all(os.getenv(var) for var in ebay_required_vars):
        try:
            ebay_client = EbayClient(
                client_id=os.getenv("EBAY_CLIENT_ID"),
                client_secret=os.getenv("EBAY_CLIENT_SECRET"),
                refresh_token=os.getenv("EBAY_REFRESH_TOKEN"),
                env=os.getenv("EBAY_ENV", "sandbox"),
                marketplace_id=os.getenv("EBAY_MARKETPLACE_ID", "EBAY_US"),
            )

            ebay_mapper = EbayMapper(
                client=ebay_client,
                category_id=os.getenv("EBAY_DEFAULT_CATEGORY_ID", "183454"),
                payment_policy_id=os.getenv("EBAY_PAYMENT_POLICY_ID"),
                return_policy_id=os.getenv("EBAY_RETURN_POLICY_ID"),
                fulfillment_policy_id=os.getenv("EBAY_FULFILLMENT_POLICY_ID"),
                merchant_location_key=os.getenv("EBAY_MERCHANT_LOCATION_KEY"),
                listing_duration=os.getenv("EBAY_LISTING_DURATION", "GTC"),
            )

            # Initialize metadata
            await ebay_mapper.init_metadata()

            ebay_listing_service = EbayListingService(
                client=ebay_client,
                mapper=ebay_mapper,
                db=get_database(),
            )

            ebay_enabled = True
            print("eBay integration initialized")
        except Exception as e:
            print(f"Warning: Failed to initialize eBay services: {e}")
    else:
        missing = [var for var in ebay_required_vars if not os.getenv(var)]
        print(f"Warning: eBay integration disabled. Missing env vars: {', '.join(missing)}")

    # Inject eBay services into router
    ebay.set_services(ebay_client, ebay_mapper, ebay_listing_service, ebay_enabled)

    # Initialize file watcher
    watcher = None
    if NAS_SCAN_PATH.exists():
        watcher = FileWatcherService(
            watch_path=NAS_SCAN_PATH,
            on_new_file=notify_new_file,
            batch_gap_minutes=BATCH_GAP_MINUTES,
        )
        set_watcher(watcher)
        await watcher.scan_existing()
        await watcher.start()
    else:
        print(f"Warning: NAS_SCAN_PATH not found: {NAS_SCAN_PATH}")

    yield

    # Cleanup
    if watcher:
        await watcher.stop()
    if ebay_client:
        await ebay_client.close()
    print("Shutting down...")


# Create app
app = FastAPI(
    title="Pokemon Card Scanner",
    description="Batch-scan Pokemon cards and export to TCGPlayer CSV",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS for development (Vite dev server)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(sessions.router)
app.include_router(scanner.router)
app.include_router(catalog_router.router)
app.include_router(images.router)
app.include_router(collection.router)
app.include_router(ebay.router)


@app.get("/api/health")
async def health():
    """Health check endpoint."""
    return {"status": "ok"}


@app.get("/api/config")
async def get_config():
    """Get app configuration (non-sensitive)."""
    return {
        "grading_threshold": GRADING_THRESHOLD,
        "default_condition": os.getenv("DEFAULT_CONDITION", "NM"),
        "price_percent": int(os.getenv("PRICE_PERCENT", "90")),
        "claude_enabled": bool(os.getenv("ANTHROPIC_API_KEY")),
    }


# Serve frontend static files in production
# The frontend build goes into web/dist/
frontend_dist = Path(__file__).parent.parent / "web" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")


def main():
    """Run the server."""
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        reload=True,
    )


if __name__ == "__main__":
    main()
