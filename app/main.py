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
DATA_DIR = Path(os.getenv("APP_DATA_DIR", str(Path(__file__).parent.parent / "data")))   # preview: isolated folder
CATALOG_DIR = DATA_DIR / "tcgcsv"
GRADING_THRESHOLD = float(os.getenv("GRADING_VALUE_THRESHOLD", "25.0"))
NAS_SCAN_PATH = Path(os.getenv("NAS_SCAN_PATH", "/mnt/192.168.1.186/card-scans"))
BATCH_GAP_MINUTES = int(os.getenv("BATCH_GAP_MINUTES", "5"))


async def start_processing(local_vision):
    """Persistent job queue and workers (PROCESSING_ENABLED=false disables)."""
    import asyncio
    from app.routers import pipeline as pipeline_router
    from app.services.jobs import JobQueue, Runner
    from app.services.processing import Processing

    if os.getenv("PROCESSING_ENABLED", "true").lower() != "true":
        # Review, inventory and dashboard still work (e.g. the synthetic demo inventory).
        try:
            from app.services.catalog_index import CatalogIndex
            pipeline_router.set_services(None, None, CatalogIndex(DATA_DIR / "catalog.db"), db=get_database())
            from app.routers import operations as ops_router
            from app.services.notifications import Notifier
            ops_router.set_services(None, Notifier(get_database().db_path), CatalogIndex(DATA_DIR / "catalog.db"))
        except Exception as e:
            print(f"Catalog index unavailable ({e})")
        return None, None
    db = get_database()
    queue = JobQueue(db.db_path)
    scan_root = Path(os.getenv("SCAN_DIR", str(DATA_DIR / "scans")))
    scan_root.mkdir(parents=True, exist_ok=True)
    pipeline_router.set_services(queue, scan_root)
    # (catalog for corrections is attached below once loaded)

    pipe = catalog_idx = None
    try:
        from app.services.catalog_index import CatalogIndex
        from app.services.identify_pipeline import IdentifyPipeline
        from app.services import ocr
        from app.services.corrections import Corrections
        from app.services.recognizer import Recognizer, Config, Thresholds
        from app.services.visual_match import VisualMatcher
        catalog_idx = CatalogIndex(DATA_DIR / "catalog.db")
        corrections = Corrections(db.db_path)
        th_file = DATA_DIR / "recognizer_thresholds.json"
        import json as _json
        thresholds = Thresholds(**_json.loads(th_file.read_text())) if th_file.exists() else Thresholds()
        escalate = None
        esc_model = os.getenv("ESCALATE_MODEL", "qwen3-vl:32b")
        if local_vision and esc_model:
            from app.services.local_vision import OllamaVisionIdentifier
            candidate = OllamaVisionIdentifier(model=esc_model, timeout=600,
                                               concurrency=int(os.getenv("ESCALATE_CONCURRENCY", "2")))
            escalate = candidate if candidate.health().get("ok") else None
        from app.services import collection_profile
        profile = collection_profile.load(db)   # owner-confirmed exclusions (COLLECTION_PROFILE.md)
        pipe = Recognizer(catalog_idx, ocr=ocr.read_lines if ocr.available() else None,
                          visual=VisualMatcher(extra_refs=corrections.references), llm=local_vision,
                          derivatives_dir=DATA_DIR / "derivatives", config=Config(thresholds=thresholds),
                          escalate=escalate, profile=profile)
        pipe.mode = db.get_setting("processing_mode", pipe.mode)
    except Exception as e:
        print(f"Identification pipeline unavailable ({e}); build it with: python -m app.services.catalog_index build")

    pipeline_router.set_services(queue, scan_root, catalog_idx, recognizer=pipe, db=db)

    transfer = None
    if os.getenv("SCANNER_TOKEN"):
        from app.services.scan_transfer import ScanTransfer
        from app.services.scanner import get_scanner_service
        transfer = ScanTransfer(get_scanner_service()._base_url, os.environ["SCANNER_TOKEN"], scan_root)

    from app.services.card_visual import default_library
    from app.services.notifications import Notifier
    from app.routers import operations as ops_router
    notifier = Notifier(db.db_path)
    proc = Processing(db, queue, pipe, catalog_idx, transfer, DATA_DIR,
                      Path(os.environ["NAS_BACKUP_DIR"]) if os.getenv("NAS_BACKUP_DIR") else None,
                      default_library(), notifier=notifier)
    ops_router.set_services(queue, notifier, catalog_idx)

    def on_error(job, exc):
        # one notice per job kind while unread (count grows), never one per card
        notifier.notify("app_error", f"{job.kind} jobs failing", f"latest: {job.target}: {type(exc).__name__}: {exc}"[:500],
                        key=f"jobfail:{job.kind}")
    from app.services.calscan import CalProcessing
    calproc = CalProcessing(db, queue, pipe, default_library())
    runner = Runner(queue, {**proc.handlers(), **calproc.handlers()}, on_error=on_error, after=proc.after_job, concurrency={
        "transfer": 1, "ingest": 1, "backup": 1, "price": 2, "draft": 2,
        "identify": int(os.getenv("IDENTIFY_CONCURRENCY", "3")),   # overlaps OCR/visual (CPU) with model calls (GPU)
        "reidentify": 1,                                           # thorough second passes, one at a time
        "condition": 1,                                            # condition suggestions (local vision model)
        "grading": 1,                                              # centering and corner/edge measurements
        "cal_ingest": 1, "cal_process": 1, "cal_reconcile": 1,     # physical calibration scans (never inventory)
    })
    runner.start()

    async def watch():
        from app.services.operations import watchdog
        while True:
            await asyncio.sleep(float(os.getenv("WATCHDOG_INTERVAL", "60")))
            try:
                await asyncio.to_thread(watchdog, db, notifier, [scan_root, DATA_DIR])
            except Exception as e:
                print(f"watchdog: {type(e).__name__}: {e}")
    app.state.watchdog = asyncio.create_task(watch())

    ticker = None
    interval = float(os.getenv("TRANSFER_INTERVAL", "60"))
    if transfer and os.getenv("AUTO_TRANSFER", "true").lower() == "true":
        async def tick():
            while True:
                queue.enqueue("transfer", "scanner", force=True, priority=6)
                await asyncio.sleep(interval)
        ticker = asyncio.create_task(tick())
    print(f"Processing queue running (identify={'on' if pipe else 'off'}, transfer={'auto' if ticker else 'off'})")
    return runner, ticker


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

    runner, ticker = await start_processing(local_vision)

    yield

    # Cleanup
    if ticker:
        ticker.cancel()
    if runner:
        await runner.stop()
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
from app.routers import pipeline as _pipeline_router  # noqa: E402
from app.routers import review as _review_router  # noqa: E402
from app.routers import workspace as _workspace_router  # noqa: E402
app.include_router(_pipeline_router.router)
app.include_router(_review_router.router)
app.include_router(_workspace_router.router)
from app.routers import operations as _operations_router  # noqa: E402
app.include_router(_operations_router.router)
from app.routers import grading as _grading_router  # noqa: E402
app.include_router(_grading_router.router)
from app.routers import calibration as _calibration_router  # noqa: E402
app.include_router(_calibration_router.router)
from app.routers import calscan as _calscan_router  # noqa: E402
app.include_router(_calscan_router.router)


# LAN access guard: the app has no user accounts, so only loopback and private networks
# (LAN, Tailscale) may connect, and APP_TOKEN (when set) is required from anything but
# loopback. Not a firewall change; never expose this port publicly.
import ipaddress  # noqa: E402
from fastapi import Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

_ALLOWED = [ipaddress.ip_network(n.strip()) for n in os.getenv(
    "ALLOWED_NETWORKS", "127.0.0.0/8,::1/128,192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,100.64.0.0/10,fd00::/8"
).split(",") if n.strip()]


@app.middleware("http")
async def access_guard(request: Request, call_next):
    host = request.client.host if request.client else "127.0.0.1"
    if host == "testclient":          # Starlette's in-process test client
        host = "127.0.0.1"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is None or not any(ip in n for n in _ALLOWED):
        return JSONResponse({"detail": "client network not allowed"}, status_code=403)
    token = os.getenv("APP_TOKEN")
    if token and not ip.is_loopback:
        supplied = (request.headers.get("x-app-token") or request.cookies.get("app_token")
                    or request.query_params.get("token"))
        if supplied != token:
            return JSONResponse({"detail": "app token required"}, status_code=401)
        response = await call_next(request)
        if request.query_params.get("token") == token:
            response.set_cookie("app_token", token, httponly=True, samesite="strict")
        return response
    return await call_next(request)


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
# FRONTEND_DIST serves another build (development servers), so building the frontend for tests
# never changes what a running instance that serves web/dist shows.
frontend_dist = Path(os.getenv("FRONTEND_DIST") or (Path(__file__).parent.parent / "web" / "dist"))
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
