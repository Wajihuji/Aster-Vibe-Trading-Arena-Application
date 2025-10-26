from __future__ import annotations

from datetime import datetime
from typing import List

from pydantic import BaseModel


class SummaryTotals(BaseModel):
    equity_usd: float
    available_usd: float
    daily_realized_pnl: float
    daily_unrealized_pnl: float
    daily_volume: float
    open_positions: int
    live_orders: int


class VenueSummary(BaseModel):
    venue: str
    label: str
    equity_usd: float
    available_usd: float
    daily_realized_pnl: float
    daily_unrealized_pnl: float
    daily_volume: float
    open_positions: int
    live_orders: int
    last_updated: datetime


class SummaryMetrics(BaseModel):
    as_of: datetime
    totals: SummaryTotals
    venues: List[VenueSummary]


class Position(BaseModel):
    venue: str
    symbol: str
    direction: str
    size: float
    entry_price: float
    mark_price: float
    pnl: float
    leverage: float


class Trade(BaseModel):
    venue: str
    symbol: str
    side: str
    size: float
    price: float
    fee: float
    timestamp: str


class EquityPoint(BaseModel):
    timestamp: datetime
    equity_usd: float
    available_usd: float


class EquitySeries(BaseModel):
    venue: str
    label: str
    points: List[EquityPoint]
