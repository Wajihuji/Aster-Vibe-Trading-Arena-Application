from __future__ import annotations

import asyncio
from typing import Dict

import pandas as pd
import redis.asyncio as aioredis

from ai_trading.config import TechnicalConfig, TradingSettings
from ai_trading.logging import get_logger
from md.gateway import MarketDataGateway
from md.models import MarketSnapshot
from ta.features import compute_features

logger = get_logger("ta-engine")


class TechnicalAnalysisEngine:
    """Continuously derive indicators from market data snapshots."""

    def __init__(self, settings: TradingSettings, gateway: MarketDataGateway):
        self._settings = settings
        self._gateway = gateway
        self._redis = aioredis.from_url(settings.data.redis_url) if settings.data.redis_url else None
        self._cache: Dict[str, pd.DataFrame] = {}

    async def run(self) -> None:
        while True:
            await self._refresh()
            await asyncio.sleep(30)

    async def _refresh(self) -> None:
        for symbol in self._settings.screening.symbols:
            snapshot = await self._gateway.latest(symbol)
            if not snapshot:
                continue
            enriched = self._compute(snapshot, self._settings.technicals)
            if self._redis:
                await self._redis.hset(
                    f"ta:{symbol}",
                    mapping=enriched,
                )

    def _compute(self, snapshot: MarketSnapshot, cfg: TechnicalConfig) -> Dict[str, float]:
        df = self._cache.get(snapshot.symbol)
        if df is None:
            df = pd.DataFrame(
                columns=["close", "high", "low", "volume"],
            )
        df.loc[snapshot.updated_at] = [
            snapshot.price,
            snapshot.best_ask,
            snapshot.best_bid,
            snapshot.vol_ratio or 0,
        ]
        df = df.tail(10_000)
        self._cache[snapshot.symbol] = df
        features = compute_features(df, cfg).iloc[-1].fillna(0.0)
        payload = features.to_dict()
        payload.update(
            {
                "spread_bps": snapshot.spread_bps,
                "funding_8h": snapshot.funding_8h or 0.0,
                "oi_24h_change_pct": snapshot.oi_24h_change_pct or 0.0,
                "oi_rising": int(snapshot.oi_rising or False),
                "cvd_trend": snapshot.cvd_trend or "flat",
                "ob_bid_ask_ratio": snapshot.ob_bid_ask_ratio or 1.0,
                "liq_zone_price": snapshot.liq_zone_price or 0.0,
                "liq_zone_size": snapshot.liq_zone_size or 0.0,
            }
        )
        return payload
