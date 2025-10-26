from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Dict, Optional

import pandas as pd
import pyarrow.parquet as pq

try:  # pragma: no cover - optional dependency guards
    import redis.asyncio as aioredis
except ImportError:  # type: ignore
    aioredis = None  # type: ignore

try:  # pragma: no cover
    from clickhouse_connect import get_client as get_clickhouse_client
except ImportError:  # type: ignore
    get_clickhouse_client = None  # type: ignore

from ai_trading.config import TradingSettings
from ai_trading.logging import get_logger
from md.models import MarketSnapshot

logger = get_logger("md-gateway")


class MarketDataGateway:
    """Market data ingestion layer handling WS/REST and persistence."""

    def __init__(self, settings: TradingSettings):
        self._settings = settings
        self._redis = aioredis.from_url(settings.data.redis_url) if aioredis and settings.data.redis_url else None
        self._clickhouse = None
        if settings.data.clickhouse_url and get_clickhouse_client:
            try:
                self._clickhouse = get_clickhouse_client(url=settings.data.clickhouse_url)
            except Exception as exc:  # pragma: no cover - connectivity issues
                logger.warning("clickhouse_unavailable", error=str(exc))
        self._parquet_path = Path(settings.data.parquet_path)
        self._parquet_path.mkdir(parents=True, exist_ok=True)
        self._snapshots: Dict[str, MarketSnapshot] = {}
        self._lock = asyncio.Lock()

    async def run(self) -> None:
        logger.info("gateway_start", venues=self._settings.venues.enabled)
        await asyncio.gather(*(self._subscribe(symbol) for symbol in self._settings.screening.symbols))

    async def _subscribe(self, symbol: str) -> None:
        """Placeholder subscription loop."""
        while True:
            snapshot = MarketSnapshot(
                symbol=symbol,
                price=0.0,
                mid=0.0,
                best_bid=0.0,
                best_ask=0.0,
                spread_bps=0.0,
            )
            await self.persist(snapshot)
            await asyncio.sleep(60)

    async def persist(self, snapshot: MarketSnapshot) -> None:
        async with self._lock:
            self._snapshots[snapshot.symbol] = snapshot
        await asyncio.gather(
            self._to_redis(snapshot),
            self._to_clickhouse(snapshot),
            self._to_parquet(snapshot),
        )

    async def _to_redis(self, snapshot: MarketSnapshot) -> None:
        if not self._redis:
            return
        await self._redis.hset(
            f"md:{snapshot.symbol}",
            mapping={k: v for k, v in snapshot.model_dump().items() if v is not None},
        )

    async def _to_clickhouse(self, snapshot: MarketSnapshot) -> None:
        if not self._clickhouse:
            return
        data = snapshot.model_dump()
        df = pd.DataFrame([data])
        self._clickhouse.insert_df("market_data.ticks", df)

    async def _to_parquet(self, snapshot: MarketSnapshot) -> None:
        parquet_file = self._parquet_path / f"{snapshot.symbol}.parquet"
        data = pd.DataFrame([snapshot.model_dump()])
        if parquet_file.exists():
            existing = pq.read_table(parquet_file).to_pandas()
            combined = pd.concat([existing, data], ignore_index=True)
            combined.to_parquet(parquet_file, index=False)
        else:
            data.to_parquet(parquet_file, index=False)

    async def latest(self, symbol: str) -> Optional[MarketSnapshot]:
        async with self._lock:
            return self._snapshots.get(symbol)
