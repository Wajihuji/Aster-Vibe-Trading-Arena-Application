from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, PositiveFloat

from ai_trading.constants import Direction, OrderType, Venue


class OrderRequest(BaseModel):
    venue: Venue
    symbol: str
    side: Direction
    order_type: OrderType
    price: Optional[PositiveFloat] = None
    size_usd: PositiveFloat
    leverage: PositiveFloat
    reduce_only: bool = False
    client_order_id: str = Field(default_factory=lambda: f"ord-{datetime.utcnow().timestamp()}")


class OrderResponse(BaseModel):
    venue: Venue
    symbol: str
    success: bool
    order_id: Optional[str] = None
    reason: Optional[str] = None
