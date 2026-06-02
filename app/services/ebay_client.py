"""
eBay API Client

OAuth 2.0 and HTTP wrapper for eBay Sell APIs.
"""

import time
import asyncio
import base64
from pathlib import Path
from typing import Optional
from datetime import datetime, timedelta

import httpx


class EbayClient:
    """eBay API client with OAuth token management."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        env: str = "sandbox",
        marketplace_id: str = "EBAY_US",
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.marketplace_id = marketplace_id

        # API endpoints
        if env == "production":
            self.api_base = "https://api.ebay.com"
            self.auth_base = "https://api.ebay.com/identity/v1"
        else:
            self.api_base = "https://api.sandbox.ebay.com"
            self.auth_base = "https://api.sandbox.ebay.com/identity/v1"

        # Token cache
        self._access_token: Optional[str] = None
        self._token_expiry: Optional[datetime] = None

        # HTTP client
        self._client = httpx.AsyncClient(timeout=30.0)

        # Cached metadata
        self._aspects_cache: dict[str, dict] = {}
        self._condition_descriptors_cache: dict[str, dict] = {}

    async def get_access_token(self) -> str:
        """Get a valid access token, refreshing if necessary."""
        # Check if we have a valid cached token
        if self._access_token and self._token_expiry:
            if datetime.now() < self._token_expiry - timedelta(minutes=5):
                return self._access_token

        # Refresh token
        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {credentials}",
        }

        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
        }

        response = await self._client.post(
            f"{self.auth_base}/oauth2/token",
            headers=headers,
            data=data,
        )

        if response.status_code != 200:
            raise Exception(f"Failed to refresh token: {response.text}")

        token_data = response.json()
        self._access_token = token_data["access_token"]
        # eBay tokens typically expire in 2 hours
        self._token_expiry = datetime.now() + timedelta(seconds=token_data.get("expires_in", 7200))

        return self._access_token

    async def _make_request(
        self,
        method: str,
        path: str,
        json_data: Optional[dict] = None,
        params: Optional[dict] = None,
        retry_on_401: bool = True,
    ) -> dict:
        """Make an authenticated API request with retry logic."""
        token = await self.get_access_token()

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        url = f"{self.api_base}{path}"
        response = await self._client.request(
            method, url, json=json_data, params=params, headers=headers
        )

        # Handle 401 with token refresh
        if response.status_code == 401 and retry_on_401:
            # Force token refresh
            self._access_token = None
            self._token_expiry = None
            # Retry once
            return await self._make_request(method, path, json_data, params, retry_on_401=False)

        # Handle rate limiting
        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", "60"))
            await asyncio.sleep(retry_after)
            return await self._make_request(method, path, json_data, params, retry_on_401=False)

        # Return response (let caller handle errors)
        try:
            return response.json()
        except Exception:
            return {"status_code": response.status_code, "text": response.text}

    async def upload_image_from_file(self, file_path: Path) -> str:
        """Upload an image to eBay Picture Services and return the URL."""
        token = await self.get_access_token()

        # Read image file
        with open(file_path, "rb") as f:
            image_data = f.read()

        # Determine content type
        suffix = file_path.suffix.lower()
        content_type_map = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
        }
        content_type = content_type_map.get(suffix, "image/jpeg")

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": content_type,
        }

        response = await self._client.post(
            f"{self.api_base}/sell/inventory/v1/inventory_item/image",
            headers=headers,
            content=image_data,
        )

        if response.status_code not in [200, 201]:
            raise Exception(f"Failed to upload image: {response.text}")

        data = response.json()
        # The URL is in the response
        return data.get("imageUrl", "")

    async def bulk_create_inventory_items(self, items: list[dict]) -> dict:
        """Create multiple inventory items in batches of 25."""
        # eBay limits bulk operations to 25 items
        batch_size = 25
        results = {"responses": []}

        for i in range(0, len(items), batch_size):
            batch = items[i:i + batch_size]

            payload = {"requests": batch}

            response = await self._make_request(
                "POST",
                "/sell/inventory/v1/bulk_create_or_replace_inventory_item",
                json_data=payload,
            )

            # Aggregate results
            if "responses" in response:
                results["responses"].extend(response["responses"])

        return results

    async def bulk_create_offers(self, offers: list[dict]) -> dict:
        """Create multiple offers in batches of 25."""
        batch_size = 25
        results = {"responses": []}

        for i in range(0, len(offers), batch_size):
            batch = offers[i:i + batch_size]

            payload = {"requests": batch}

            response = await self._make_request(
                "POST",
                "/sell/inventory/v1/bulk_create_offer",
                json_data=payload,
            )

            # Aggregate results
            if "responses" in response:
                results["responses"].extend(response["responses"])

        return results

    async def bulk_publish_offers(self, offer_ids: list[str]) -> dict:
        """Publish multiple offers in batches of 25."""
        batch_size = 25
        results = {"responses": []}

        for i in range(0, len(offer_ids), batch_size):
            batch = offer_ids[i:i + batch_size]

            payload = {
                "requests": [
                    {"offerId": offer_id} for offer_id in batch
                ]
            }

            response = await self._make_request(
                "POST",
                "/sell/inventory/v1/bulk_publish_offer",
                json_data=payload,
            )

            # Aggregate results
            if "responses" in response:
                results["responses"].extend(response["responses"])

        return results

    async def get_item_aspects_for_category(self, category_id: str) -> dict:
        """Get required and recommended item aspects for a category (cached)."""
        if category_id in self._aspects_cache:
            return self._aspects_cache[category_id]

        response = await self._make_request(
            "GET",
            f"/commerce/taxonomy/v1/category_tree/{self.marketplace_id}/get_item_aspects_for_category",
            params={"category_id": category_id},
        )

        self._aspects_cache[category_id] = response
        return response

    async def get_condition_descriptors(self, category_id: str) -> dict:
        """Get condition descriptors for a category (cached)."""
        if category_id in self._condition_descriptors_cache:
            return self._condition_descriptors_cache[category_id]

        response = await self._make_request(
            "GET",
            f"/commerce/metadata/v1/marketplace/{self.marketplace_id}/get_item_condition_policies",
            params={"filter": f"categoryIds:{{{category_id}}}"},
        )

        self._condition_descriptors_cache[category_id] = response
        return response

    async def end_listing(self, listing_id: str) -> dict:
        """End (delete) an active listing."""
        response = await self._make_request(
            "DELETE",
            f"/sell/inventory/v1/offer/{listing_id}",
        )
        return response

    async def update_offer_price(self, offer_id: str, price: float) -> dict:
        """Update the price of an existing offer."""
        payload = {
            "pricingSummary": {
                "price": {
                    "value": str(price),
                    "currency": "USD",
                }
            }
        }

        response = await self._make_request(
            "PUT",
            f"/sell/inventory/v1/offer/{offer_id}",
            json_data=payload,
        )
        return response

    async def close(self):
        """Close the HTTP client."""
        await self._client.aclose()
