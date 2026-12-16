"""Async HTTP client for PMML public CMS APIs."""

import asyncio
import os
from collections.abc import Mapping
from typing import Any
from urllib.parse import urljoin

import httpx

DEFAULT_CMS_API_BASE_URL = "https://admin.pmml.gov.in/api"
TRANSIENT_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}


class PMMLApiError(Exception):
    """Raised when a PMML API request fails or returns an invalid response."""


class PMMLApiClient:
    """Minimal async GET client with a single retry for transient failures."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 10.0,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        configured_url = base_url or os.getenv(
            "PMML_CMS_API_BASE_URL", DEFAULT_CMS_API_BASE_URL
        )
        self.base_url = configured_url.rstrip("/") + "/"
        self.timeout = timeout
        self._transport = transport

    async def get(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        """GET JSON from a CMS path, retrying one transient failure."""
        url = urljoin(self.base_url, path.lstrip("/"))

        for attempt in range(2):
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout,
                    transport=self._transport,
                    follow_redirects=False,
                ) as client:
                    response = await client.get(url, params=params)

                if response.status_code in TRANSIENT_STATUS_CODES:
                    if attempt == 0:
                        await asyncio.sleep(0)
                        continue
                    raise PMMLApiError(
                        f"PMML CMS request failed with transient HTTP "
                        f"status {response.status_code}"
                    )

                response.raise_for_status()
                content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    raise PMMLApiError("PMML CMS returned a non-JSON response")
                try:
                    return response.json()
                except ValueError as exc:
                    raise PMMLApiError("PMML CMS returned invalid JSON") from exc
            except httpx.TimeoutException as exc:
                if attempt == 0:
                    await asyncio.sleep(0)
                    continue
                raise PMMLApiError("PMML CMS request timed out after one retry") from exc
            except httpx.TransportError as exc:
                if attempt == 0:
                    await asyncio.sleep(0)
                    continue
                raise PMMLApiError("PMML CMS transport failed after one retry") from exc
            except httpx.HTTPStatusError as exc:
                raise PMMLApiError(
                    f"PMML CMS request failed with HTTP status "
                    f"{exc.response.status_code}"
                ) from exc

        raise PMMLApiError("PMML CMS request failed")
