from __future__ import annotations

from typing import Dict

from ai_trading.config import TradingSettings
from ai_trading.constants import Venue
from ai_trading.logging import get_logger
from adapters.asterdex import AsterAdapter
from adapters.base import VenueAdapter
from adapters.hyperliquid import HyperliquidAdapter
from riskd.throttles import OrderThrottle
from router.order_models import OrderRequest, OrderResponse

logger = get_logger("execution-router")


class ExecutionRouter:
    """Routes orders to venues with risk-aware guards."""

    def __init__(self, settings: TradingSettings):
        self._settings = settings
        self._throttle = OrderThrottle()
        self._adapters: Dict[Venue, VenueAdapter] = {}
        if settings.venues.enable_hyperliquid:
            self._adapters[Venue.HYPERLIQUID] = HyperliquidAdapter(settings)
        if settings.venues.enable_aster:
            self._adapters[Venue.ASTER] = AsterAdapter(settings)

    async def submit(self, request: OrderRequest, mid_price: float) -> OrderResponse:
        adapter = self._adapters.get(request.venue)
        if not adapter:
            return OrderResponse(venue=request.venue, symbol=request.symbol, success=False, reason="Venue disabled")

        if not self._throttle.allow(request.symbol):
            return OrderResponse(venue=request.venue, symbol=request.symbol, success=False, reason="Order throttled")

        if request.price and not self._within_band(request.price, mid_price):
            return OrderResponse(venue=request.venue, symbol=request.symbol, success=False, reason="Price band breach")

        logger.info("order_submit", venue=request.venue, symbol=request.symbol, request=request.model_dump())
        return await adapter.place_order(request)

    def _within_band(self, price: float, mid: float) -> bool:
        band = self._settings.risk.price_band_bps / 10_000
        lower = mid * (1 - band)
        upper = mid * (1 + band)
        return lower <= price <= upper

    def adapter(self, venue: Venue) -> VenueAdapter | None:
        return self._adapters.get(venue)
