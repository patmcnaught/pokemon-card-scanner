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

from app.routers import sessions, scanner
from app.services.catalog import TCGCatalog
from app.services.identifier import HybridIdentifier
from app.services.claude_vision import ClaudeVisionService


# Load environment variables
load_dotenv()

# Configuration
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "9000"))
DATA_DIR = Path(__file__).parent.parent / "data"
CATALOG_DIR = DATA_DIR / "tcgcsv"
GRADING_THRESHOLD = float(os.getenv("GRADING_VALUE_THRESHOLD", "25.0"))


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
    claude_service = None
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if api_key:
        claude_service = ClaudeVisionService(api_key=api_key)
        print("Claude Vision service initialized")
    else:
        print("Warning: ANTHROPIC_API_KEY not set. Claude Vision disabled.")

    # Initialize hybrid identifier
    identifier = HybridIdentifier(
        catalog=catalog,
        claude_service=claude_service,
        grading_threshold=GRADING_THRESHOLD,
    )
    print("Hybrid identifier ready")

    # Inject services into routers
    sessions.set_services(catalog, identifier)

    yield

    # Cleanup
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
