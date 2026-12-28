"""
eBay Router

API endpoints for eBay listing functionality.
"""

import os
import json
import asyncio
import secrets
from typing import Optional
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, BackgroundTasks, Query
from fastapi.responses import StreamingResponse, RedirectResponse, HTMLResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
import httpx

from app.models.ebay import (
    PublishRequest,
    PublishResult,
    EbayHealthCheck,
    EbaySessionStatus,
    EbayCardStatus,
)
from app.services.database import get_database
from app.services.ebay_client import EbayClient
from app.services.ebay_mapping import EbayMapper
from app.services.ebay_listing import EbayListingService


router = APIRouter(prefix="/api/ebay", tags=["ebay"])

# Global services (injected at startup)
_ebay_client: Optional[EbayClient] = None
_ebay_mapper: Optional[EbayMapper] = None
_ebay_listing_service: Optional[EbayListingService] = None
_ebay_enabled = False


def set_services(
    client: Optional[EbayClient],
    mapper: Optional[EbayMapper],
    listing_service: Optional[EbayListingService],
    enabled: bool,
):
    """Inject eBay services at startup."""
    global _ebay_client, _ebay_mapper, _ebay_listing_service, _ebay_enabled
    _ebay_client = client
    _ebay_mapper = mapper
    _ebay_listing_service = listing_service
    _ebay_enabled = enabled


# OAuth state storage (in-memory, for simplicity)
_oauth_states = {}


def get_ebay_service() -> EbayListingService:
    """Get the eBay listing service (raises if not configured)."""
    if not _ebay_enabled or not _ebay_listing_service:
        raise HTTPException(
            status_code=503,
            detail="eBay integration not configured. Set required environment variables."
        )
    return _ebay_listing_service


@router.get("/auth/start")
async def start_oauth(redirect_uri: str = Query(...)):
    """
    Start OAuth flow - returns the eBay authorization URL.

    Args:
        redirect_uri: The URL eBay should redirect to after authorization
    """
    client_id = os.getenv("EBAY_CLIENT_ID")
    if not client_id:
        raise HTTPException(status_code=400, detail="EBAY_CLIENT_ID not configured")

    # Generate state for CSRF protection
    state = secrets.token_urlsafe(32)
    _oauth_states[state] = {"redirect_uri": redirect_uri}

    # Determine eBay environment
    env = os.getenv("EBAY_ENV", "sandbox")
    if env == "production":
        auth_url = "https://auth.ebay.com/oauth2/authorize"
    else:
        auth_url = "https://auth.sandbox.ebay.com/oauth2/authorize"

    # Build authorization URL
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
        "scope": "https://api.ebay.com/oauth/api_scope https://api.ebay.com/oauth/api_scope/sell.inventory https://api.ebay.com/oauth/api_scope/sell.marketing https://api.ebay.com/oauth/api_scope/sell.account https://api.ebay.com/oauth/api_scope/sell.fulfillment"
    }

    authorization_url = f"{auth_url}?{urlencode(params)}"

    return {"authorization_url": authorization_url, "state": state}


@router.get("/auth/callback")
async def oauth_callback(code: str = Query(...), state: str = Query(...)):
    """
    Handle OAuth callback from eBay.

    Exchanges the authorization code for a refresh token.
    """
    # Validate state
    if state not in _oauth_states:
        raise HTTPException(status_code=400, detail="Invalid state parameter")

    oauth_data = _oauth_states.pop(state)

    client_id = os.getenv("EBAY_CLIENT_ID")
    client_secret = os.getenv("EBAY_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="eBay credentials not configured")

    # Determine token endpoint
    env = os.getenv("EBAY_ENV", "sandbox")
    if env == "production":
        token_url = "https://api.ebay.com/identity/v1/oauth2/token"
    else:
        token_url = "https://api.sandbox.ebay.com/identity/v1/oauth2/token"

    # Exchange code for tokens
    async with httpx.AsyncClient() as client:
        response = await client.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": oauth_data["redirect_uri"],
            },
            auth=(client_id, client_secret),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail=f"Failed to exchange code for token: {response.text}"
        )

    token_data = response.json()
    refresh_token = token_data.get("refresh_token")

    if not refresh_token:
        raise HTTPException(status_code=500, detail="No refresh token received from eBay")

    # Return success page with the refresh token
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>eBay OAuth Success</title>
        <style>
            body {{
                font-family: 'Space Grotesk', monospace;
                background: linear-gradient(135deg, #1a1d2e 0%, #16213e 100%);
                color: #e0e0e0;
                padding: 2rem;
                display: flex;
                justify-content: center;
                align-items: center;
                min-height: 100vh;
                margin: 0;
            }}
            .container {{
                background: rgba(42, 63, 95, 0.3);
                border: 1px solid #2a3f5f;
                border-radius: 12px;
                padding: 2rem;
                max-width: 600px;
            }}
            h1 {{
                color: #ffd700;
                margin-top: 0;
            }}
            .token {{
                background: rgba(0, 0, 0, 0.3);
                padding: 1rem;
                border-radius: 6px;
                word-break: break-all;
                font-family: monospace;
                font-size: 0.875rem;
                margin: 1rem 0;
            }}
            .instructions {{
                margin-top: 1.5rem;
                padding-top: 1.5rem;
                border-top: 1px solid #2a3f5f;
            }}
            .instructions ol {{
                margin: 0.5rem 0 0 1.5rem;
                padding: 0;
            }}
            .instructions li {{
                margin-bottom: 0.5rem;
            }}
            code {{
                background: rgba(0, 0, 0, 0.3);
                padding: 0.2rem 0.4rem;
                border-radius: 3px;
            }}
            button {{
                background: linear-gradient(135deg, #ffd700 0%, #ffed4e 100%);
                color: #000;
                border: none;
                padding: 0.5rem 1rem;
                border-radius: 6px;
                font-family: 'Space Grotesk', monospace;
                font-weight: 600;
                cursor: pointer;
                margin-top: 1rem;
            }}
            button:hover {{
                transform: translateY(-2px);
                box-shadow: 0 4px 12px rgba(255, 215, 0, 0.3);
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>✓ eBay Authorization Successful</h1>
            <p>Your refresh token has been generated. Copy it below and add it to your <code>.env</code> file.</p>

            <h3>Refresh Token:</h3>
            <div class="token" id="token">{refresh_token}</div>
            <button onclick="copyToken()">Copy to Clipboard</button>

            <div class="instructions">
                <h3>Next Steps:</h3>
                <ol>
                    <li>Copy the refresh token above</li>
                    <li>Open your <code>.env</code> file</li>
                    <li>Add or update: <code>EBAY_REFRESH_TOKEN={refresh_token[:20]}...</code></li>
                    <li>Restart the server</li>
                    <li>Go to Settings and verify eBay configuration</li>
                </ol>
            </div>
        </div>

        <script>
            function copyToken() {{
                const token = document.getElementById('token').textContent;
                navigator.clipboard.writeText(token).then(() => {{
                    alert('Refresh token copied to clipboard!');
                }});
            }}
        </script>
    </body>
    </html>
    """

    return HTMLResponse(content=html_content)


@router.get("/health", response_model=EbayHealthCheck)
async def check_health():
    """Check eBay configuration and connectivity."""
    errors = []
    warnings = []

    # Check required env vars
    required_vars = [
        "EBAY_CLIENT_ID",
        "EBAY_CLIENT_SECRET",
        "EBAY_REFRESH_TOKEN",
        "EBAY_PAYMENT_POLICY_ID",
        "EBAY_RETURN_POLICY_ID",
        "EBAY_FULFILLMENT_POLICY_ID",
        "EBAY_MERCHANT_LOCATION_KEY",
    ]

    for var in required_vars:
        if not os.getenv(var):
            errors.append(f"Missing environment variable: {var}")

    if errors:
        return EbayHealthCheck(configured=False, errors=errors, warnings=warnings)

    # Check if service is enabled
    if not _ebay_enabled or not _ebay_client:
        errors.append("eBay service not initialized")
        return EbayHealthCheck(configured=False, errors=errors, warnings=warnings)

    # Test token refresh
    try:
        token = await _ebay_client.get_access_token()
        if not token:
            errors.append("Failed to obtain access token")
    except Exception as e:
        errors.append(f"Token refresh failed: {str(e)}")

    configured = len(errors) == 0

    return EbayHealthCheck(configured=configured, errors=errors, warnings=warnings)


# ---------------------------------------------------------------- publishing
#
# Publishing is started only by POST /sessions/{id}/publish with an explicit,
# non-empty card selection, confirm=true and the matching environment name.
# GET /sessions/{id}/events is read-only: it streams the progress of a job that
# was already started and never starts one (EventSource reconnects and browser
# refreshes therefore cannot publish anything).

_jobs: dict[str, dict] = {}  # session_id -> {"status", "events": [...], "result"}


def _server_env() -> str:
    return os.getenv("EBAY_ENV", "sandbox")


def _check_environment(requested: str) -> None:
    env = _server_env()
    if requested != env:
        raise HTTPException(409, f"Request targets {requested!r} but the server is configured for {env!r}")
    if env == "production" and os.getenv("EBAY_ALLOW_PRODUCTION", "").lower() != "true":
        raise HTTPException(403, "Production eBay operations are disabled. Set EBAY_ALLOW_PRODUCTION=true to enable.")


def _fee_estimate(price_cents: int) -> dict:
    # Configurable assumptions, not verified current eBay fees.
    pct = float(os.getenv("EBAY_FVF_PERCENT", "13.25"))
    per_order = float(os.getenv("EBAY_PER_ORDER_FEE", "0.40"))
    fees = round(price_cents / 100 * pct / 100 + per_order, 2)
    return {"fees": fees, "net_before_shipping_and_supplies": round(price_cents / 100 - fees, 2)}


class PreviewRequest(BaseModel):
    card_ids: list[str]


@router.post("/sessions/{session_id}/publish/preview")
async def publish_preview(session_id: str, request: PreviewRequest):
    """Data for the final confirmation screen. Makes no eBay calls."""
    from app.services.publish_guard import publish_problems

    db = get_database()
    if not db.get_session(session_id):
        raise HTTPException(404, "Session not found")
    rows, total_price, total_fees = [], 0, 0.0
    for cid in dict.fromkeys(request.card_ids):
        card = db.get_card(cid)
        if not card or not cid.startswith(f"{session_id}-"):
            rows.append({"card_id": cid, "problems": ["card not in this session"]})
            continue
        problems = publish_problems(card)
        est = _fee_estimate(card.price_cents or 0)
        rows.append({
            "card_id": cid,
            "title": _ebay_mapper.build_title(card) if _ebay_mapper else None,
            "price_cents": card.price_cents,
            "condition": card.condition.value,
            "front": card.filename, "back": card.back_filename,
            **est,
            "problems": problems,
        })
        if not problems:
            total_price += card.price_cents or 0
            total_fees += est["fees"]
    return {
        "environment": _server_env(),
        "production_enabled": os.getenv("EBAY_ALLOW_PRODUCTION", "").lower() == "true",
        "cards": rows,
        "publishable": sum(1 for r in rows if not r["problems"]),
        "blocked": sum(1 for r in rows if r["problems"]),
        "total_price": round(total_price / 100, 2),
        "estimated_fees": round(total_fees, 2),
        "fee_assumptions": "EBAY_FVF_PERCENT / EBAY_PER_ORDER_FEE settings; shipping and supplies not included",
    }


@router.post("/sessions/{session_id}/publish", status_code=202)
async def publish_session(session_id: str, request: PublishRequest):
    """Start publishing the selected, approved cards. Refuses the whole request if any card is blocked."""
    from app.services.publish_guard import publish_problems

    if not request.confirm:
        raise HTTPException(400, "Publishing requires confirm=true from the confirmation screen")
    _check_environment(request.environment)
    service = get_ebay_service()
    db = get_database()
    if not db.get_session(session_id):
        raise HTTPException(404, "Session not found")
    if any(j["status"] == "running" for j in _jobs.values()):
        raise HTTPException(409, "A publish job is already running")

    blocked = {}
    for cid in dict.fromkeys(request.card_ids):
        card = db.get_card(cid)
        problems = (["card not in this session"] if not card or not cid.startswith(f"{session_id}-")
                    else publish_problems(card))
        if problems:
            blocked[cid] = problems
    if blocked:
        raise HTTPException(409, {"message": "Some selected cards cannot be published", "blocked": blocked})

    job = {"status": "running", "events": [], "result": None, "card_ids": list(request.card_ids),
           "environment": request.environment}
    _jobs[session_id] = job

    async def progress(data):
        job["events"].append(data)

    async def run():
        try:
            result = await service.publish_session_to_ebay(session_id, request.card_ids, progress)
            job["result"] = result.model_dump()
            job["status"] = "complete"
        except Exception as e:
            job["result"] = {"error": str(e)}
            job["status"] = "error"

    job["task"] = asyncio.create_task(run())
    return {"status": "started", "cards": len(request.card_ids), "environment": request.environment}


@router.get("/sessions/{session_id}/events")
async def ebay_publish_events(session_id: str):
    """Read-only SSE stream of an already-started publish job. Never starts publishing."""

    async def event_generator():
        job = _jobs.get(session_id)
        if not job:
            yield {"event": "idle", "data": json.dumps({"message": "no publish job for this session"})}
            return
        sent = 0
        while True:
            while sent < len(job["events"]):
                yield {"event": "progress", "data": json.dumps(job["events"][sent])}
                sent += 1
            if job["status"] != "running":
                yield {"event": "complete" if job["status"] == "complete" else "error",
                       "data": json.dumps(job["result"])}
                return
            yield {"event": "ping", "data": "{}"}
            await asyncio.sleep(0.5)

    return EventSourceResponse(event_generator())


@router.post("/cards/{card_id}/reconcile")
async def reconcile_card(card_id: str):
    """Read a stuck card's offer state from eBay (read-only on eBay's side)."""
    service = get_ebay_service()
    try:
        card = await service.reconcile_card(card_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"card_id": card.id, "ebay_status": card.ebay_status, "ebay_listing_id": card.ebay_listing_id}


@router.get("/sessions/{session_id}/status", response_model=EbaySessionStatus)
async def get_session_ebay_status(session_id: str):
    """Get eBay status for all cards in a session."""
    db = get_database()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    cards = [
        EbayCardStatus(
            id=card.id,
            ebay_status=card.ebay_status,
            ebay_error=card.ebay_error,
            ebay_listing_id=card.ebay_listing_id,
            ebay_offer_id=card.ebay_offer_id,
        )
        for card in session.cards
    ]

    return EbaySessionStatus(cards=cards)


@router.post("/cards/{card_id}/end")
async def end_card_listing(card_id: str, environment: str = Query(...)):
    """End an active eBay listing for a card."""
    _check_environment(environment)
    service = get_ebay_service()

    try:
        success = await service.end_listing(card_id)
        if success:
            return {"status": "success", "message": "Listing ended"}
        else:
            raise HTTPException(status_code=500, detail="Failed to end listing")
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/cards/{card_id}/reprice")
async def reprice_card_listing(card_id: str, new_price_cents: int, environment: str = Query(...)):
    """Update the price of an active eBay listing."""
    _check_environment(environment)
    service = get_ebay_service()

    if new_price_cents <= 0:
        raise HTTPException(status_code=400, detail="Price must be greater than 0")

    try:
        success = await service.reprice_listing(card_id, new_price_cents)
        if success:
            return {"status": "success", "message": "Price updated"}
        else:
            raise HTTPException(status_code=500, detail="Failed to update price")
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
