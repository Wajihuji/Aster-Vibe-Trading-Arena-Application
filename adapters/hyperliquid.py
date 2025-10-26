from __future__ import annotations

import asyncio

import httpx

from ai_trading.config import TradingSettings
from ai_trading.logging import get_logger
from router.order_models import OrderRequest, OrderResponse

from .base import VenueAdapter

logger = get_logger("hyperliquid-adapter")


class HyperliquidAdapter(VenueAdapter):
    def __init__(self, settings: TradingSettings):
        self._settings = settings

    async def place_order(self, request: OrderRequest) -> OrderResponse:
        await asyncio.sleep(0)  # placeholder for async HTTP call
        logger.info("hl_place_order", request=request.model_dump())
        return OrderResponse(venue=request.venue, symbol=request.symbol, success=True, order_id="HL123")

    async def ping(self) -> tuple[bool, str]:
        url = self._settings.hyperliquid.public_info_url
        payload = {"type": "meta"}
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.post(url, json=payload)
            ok = response.status_code == 200
            detail = f"status={response.status_code}"
            if not ok:
                detail += " (unexpected response)"
            return ok, detail
        except Exception as exc:  # pragma: no cover - network errors
            logger.error("hyperliquid_ping_failed", error=str(exc))
            return False, str(exc)
