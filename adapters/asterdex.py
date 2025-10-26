from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from typing import Dict, Optional
from urllib.parse import urlencode

import httpx

from ai_trading.config import TradingSettings
from ai_trading.logging import get_logger
from router.order_models import OrderRequest, OrderResponse

from .base import VenueAdapter

logger = get_logger("aster-adapter")


def _canonical_query(params: Dict[str, str]) -> str:
    """Generate canonical query string for AsterDEX API signing"""
    return urlencode({k: v for k, v in params.items() if v is not None}, doseq=True, safe=":/")


def _sign_payload(secret: str, payload: str) -> str:
    """Sign payload with HMAC-SHA256"""
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256)
    return signature.hexdigest()


class AsterAdapter(VenueAdapter):
    def __init__(self, settings: TradingSettings):
        self._settings = settings

    async def place_order(self, request: OrderRequest) -> OrderResponse:
        await asyncio.sleep(0)
        logger.info("aster_place_order", request=request.model_dump())
        return OrderResponse(venue=request.venue, symbol=request.symbol, success=True, order_id="ASTER123")

    async def ping(self) -> tuple[bool, str]:
        url = f"{self._settings.aster.base_url.rstrip('/')}/fapi/v1/ping"
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(url)
            ok = response.status_code == 200
            detail = f"status={response.status_code}"
            if not ok:
                detail += " (unexpected response)"
            return ok, detail
        except Exception as exc:  # pragma: no cover - network errors
            logger.error("aster_ping_failed", error=str(exc))
            return False, str(exc)

    async def get_account_balance(self) -> Optional[float]:
        """
        Fetch account balance from AsterDEX.

        Returns:
            Total wallet balance in USD, or None if fetch failed
        """
        base_url = self._settings.aster.base_url.rstrip("/")
        api_key = self._settings.aster.api_key
        api_secret = self._settings.aster.api_secret

        if not api_key or not api_secret:
            logger.warning("aster_balance_missing_credentials")
            return None

        try:
            # Build signed request
            params = {
                "timestamp": str(int(time.time() * 1000)),
                "recvWindow": "5000",
            }
            query = _canonical_query(params)
            signature = _sign_payload(api_secret, query)
            params["signature"] = signature

            # Make request
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(
                    f"{base_url}/fapi/v4/account",
                    params=params,
                    headers={"X-MBX-APIKEY": api_key},
                )
                response.raise_for_status()
                account = response.json()

            # Extract balance
            balance = float(account.get("totalWalletBalance", 0) or 0)

            logger.info(
                "aster_balance_fetched",
                account_id=self._settings.aster.account_id,
                balance=balance,
            )

            return balance

        except Exception as exc:
            logger.error(
                "aster_balance_fetch_failed",
                error=str(exc),
                exc_info=True,
            )
            return None
