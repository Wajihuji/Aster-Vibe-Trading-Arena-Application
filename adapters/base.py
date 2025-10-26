from __future__ import annotations

from abc import ABC, abstractmethod

from router.order_models import OrderRequest, OrderResponse


class VenueAdapter(ABC):
    """Abstract base class for venue-specific implementations."""

    @abstractmethod
    async def place_order(self, request: OrderRequest) -> OrderResponse:
        ...

    async def ping(self) -> tuple[bool, str]:
        return True, "Ping not implemented"
