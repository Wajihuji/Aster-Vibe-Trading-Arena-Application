from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class MarketSnapshot(BaseModel):
    symbol: str
    price: float
    mid: float
    best_bid: float
    best_ask: float
    spread_bps: float
    ema9: Optional[float]
    ema21: Optional[float]
    rsi14: Optional[float]
    bb_percent: Optional[float]
    bb_width: Optional[float]
    vwap_4h: Optional[float]
    atr_pct: Optional[float]
    vol_ratio: Optional[float]
    funding_8h: Optional[float]
    oi_24h_change_pct: Optional[float]
    oi_rising: Optional[bool]
    cvd_trend: Optional[str]
    ob_bid_ask_ratio: Optional[float]
    liq_zone_price: Optional[float]
    liq_zone_size: Optional[float]
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class FundingEvent(BaseModel):
    symbol: str
    funding_rate: float
    next_funding_timestamp: datetime
