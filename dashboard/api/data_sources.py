from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Deque, Dict, List, Optional, Tuple

import httpx

from ai_trading.config import TradingSettings
from ai_trading.logging import get_logger
from dashboard.api.models import (
    EquityPoint,
    EquitySeries,
    Position,
    SummaryMetrics,
    SummaryTotals,
    Trade,
    VenueSummary,
)

logger = get_logger("dashboard-data")


# --- Hyperliquid helpers ----------------------------------------------------

try:
    from hyperliquid.info import Info as HyperInfo  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    HyperInfo = None  # type: ignore


# --- Aster signing helpers --------------------------------------------------


def _canonical_query(params: Dict[str, str]) -> str:
    from urllib.parse import urlencode

    return urlencode({k: v for k, v in params.items() if v is not None}, doseq=True, safe=":/")


def _sign_payload(secret: str, payload: str) -> str:
    import hashlib
    import hmac

    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256)
    return signature.hexdigest()


class AsterREST:
    def __init__(self, base_url: str, api_key: str, api_secret: str, timeout: int = 10) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            headers={"X-MBX-APIKEY": api_key},
            http2=False,
        )
        self._secret = api_secret

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, str]] = None,
        signed: bool = False,
    ) -> Dict[str, object]:
        params = params.copy() if params else {}
        if signed:
            now = int(time.time() * 1000)
            params.setdefault("timestamp", str(now))
            params.setdefault("recvWindow", "5000")
            query = _canonical_query(params)
            params["signature"] = _sign_payload(self._secret, query)
        response = await self._client.request(method, path, params=params)
        response.raise_for_status()
        if not response.content:
            return {}
        return response.json()

    async def get(self, path: str, *, params: Optional[Dict[str, str]] = None, signed: bool = False) -> Dict[str, object]:
        return await self._request("GET", path, params=params, signed=signed)


# --- Aggregated service -----------------------------------------------------


@dataclass
class VenueMetrics:
    venue: str = ""
    label: str = ""
    equity: float = 0.0
    available: float = 0.0
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    volume: float = 0.0
    open_positions: List[Position] = None  # type: ignore
    trades: List[Trade] = None  # type: ignore
    open_orders_count: int = 0
    timestamp: float = 0.0

    def __post_init__(self) -> None:
        if self.open_positions is None:
            self.open_positions = []
        if self.trades is None:
            self.trades = []


class DashboardDataService:
    def __init__(self, settings: TradingSettings) -> None:
        self._settings = settings
        self._cache: Dict[str, tuple[float, VenueMetrics]] = {}
        self._cache_ttl = 15.0
        self._history_limit = 5760  # 24h at 15s cadence
        self._history: Dict[str, Deque[Tuple[float, float, float]]] = {}
        self._history_total: Deque[Tuple[float, float, float]] = deque(maxlen=self._history_limit)
        self._last_total_timestamp: float = 0.0
        self._labels = {
            "hyperliquid": "Hyperliquid",
            "aster": "Aster DEX",
            "total": "All Venues",
        }

        self._hyper = None
        if self._settings.venues.enable_hyperliquid and HyperInfo is not None:
            self._hyper = HyperInfo(skip_ws=True)

        self._aster: Optional[AsterREST] = None
        if self._settings.venues.enable_aster and self._settings.aster.api_key and self._settings.aster.api_secret:
            self._aster = AsterREST(
                base_url=self._settings.aster.base_url,
                api_key=self._settings.aster.api_key,
                api_secret=self._settings.aster.api_secret,
            )

    async def close(self) -> None:
        if self._aster:
            await self._aster.close()

    async def summary(self) -> SummaryMetrics:
        venues: List[Tuple[str, VenueMetrics]] = []

        if self._hyper:
            venues.append(("hyperliquid", await self._get_cached("hyperliquid", self._fetch_hyperliquid)))
        if self._aster:
            venues.append(("aster", await self._get_cached("aster", self._fetch_aster)))

        equity = sum(v.equity for _, v in venues)
        available = sum(v.available for _, v in venues)
        realized = sum(v.realized_pnl for _, v in venues)
        unrealized = sum(v.unrealized_pnl for _, v in venues)
        volume = sum(v.volume for _, v in venues)
        open_positions = sum(len(v.open_positions) for _, v in venues)
        open_orders = sum(v.open_orders_count for _, v in venues)
        timestamp = max((v.timestamp for _, v in venues), default=time.time())

        if timestamp > self._last_total_timestamp:
            self._history_total.append((timestamp, equity, available))
            self._last_total_timestamp = timestamp

        logger.info(
            "summary_aggregate",
            venues=len(venues),
            equities=[v.equity for _, v in venues],
            availabilities=[v.available for _, v in venues],
        )

        venue_summaries = [
            VenueSummary(
                venue=key,
                label=self._labels.get(key, key.title()),
                equity_usd=metrics.equity,
                available_usd=metrics.available,
                daily_realized_pnl=metrics.realized_pnl,
                daily_unrealized_pnl=metrics.unrealized_pnl,
                daily_volume=metrics.volume,
                open_positions=len(metrics.open_positions),
                live_orders=metrics.open_orders_count,
                last_updated=datetime.fromtimestamp(metrics.timestamp or timestamp, tz=timezone.utc),
            )
            for key, metrics in venues
        ]

        totals = SummaryTotals(
            equity_usd=equity,
            available_usd=available,
            daily_realized_pnl=realized,
            daily_unrealized_pnl=unrealized,
            daily_volume=volume,
            open_positions=open_positions,
            live_orders=open_orders,
        )

        return SummaryMetrics(
            as_of=datetime.fromtimestamp(timestamp, tz=timezone.utc),
            totals=totals,
            venues=venue_summaries,
        )

    def clear_cache(self) -> None:
        self._cache.clear()

    async def positions(self, venue: Optional[str] = None) -> List[Position]:
        positions: List[Position] = []
        if self._hyper and (venue is None or venue == "hyperliquid"):
            positions.extend((await self._get_cached("hyperliquid", self._fetch_hyperliquid)).open_positions)
        if self._aster and (venue is None or venue == "aster"):
            positions.extend((await self._get_cached("aster", self._fetch_aster)).open_positions)
        return positions

    async def trades(self, venue: Optional[str] = None) -> List[Trade]:
        trades: List[Trade] = []
        if self._hyper and (venue is None or venue == "hyperliquid"):
            trades.extend((await self._get_cached("hyperliquid", self._fetch_hyperliquid)).trades)
        if self._aster and (venue is None or venue == "aster"):
            trades.extend((await self._get_cached("aster", self._fetch_aster)).trades)
        trades.sort(key=lambda t: t.timestamp, reverse=True)
        return trades[:200]

    def equity_series(self, venue: Optional[str] = None) -> List[EquitySeries]:
        series: List[EquitySeries] = []

        def _bucket_points(key: str, data: Deque[Tuple[float, float, float]]) -> Optional[EquitySeries]:
            if not data:
                return None
            points = [
                EquityPoint(
                    timestamp=datetime.fromtimestamp(ts, tz=timezone.utc),
                    equity_usd=eq,
                    available_usd=avail,
                )
                for ts, eq, avail in data
            ]
            return EquitySeries(venue=key, label=self._labels.get(key, key.title()), points=points)

        if venue:
            bucket = self._history.get(venue)
            if bucket:
                series_entry = _bucket_points(venue, bucket)
                if series_entry:
                    series.append(series_entry)
            return series

        for key in sorted(self._history.keys()):
            bucket = self._history[key]
            series_entry = _bucket_points(key, bucket)
            if series_entry:
                series.append(series_entry)

        total_series = _bucket_points("total", self._history_total)
        if total_series:
            series.append(total_series)

        return series

    async def _get_cached(self, key: str, fetcher) -> VenueMetrics:
        now = time.time()
        cached = self._cache.get(key)
        if cached and now - cached[0] < self._cache_ttl:
            return cached[1]
        data = await fetcher()
        fetched_at = time.time()
        data.timestamp = fetched_at
        if not data.venue:
            data.venue = key
        if not data.label:
            data.label = self._labels.get(key, key.title())
        self._cache[key] = (fetched_at, data)
        history = self._history.setdefault(key, deque(maxlen=self._history_limit))
        history.append((fetched_at, data.equity, data.available))
        return data

    async def _fetch_hyperliquid(self) -> VenueMetrics:
        result = VenueMetrics(venue="hyperliquid", label=self._labels.get("hyperliquid", "Hyperliquid"))
        try:
            address = self._settings.hyperliquid.account_address
            if not address:
                return result
            state = await asyncio.to_thread(self._hyper.user_state, address)
            mids = await asyncio.to_thread(self._hyper.all_mids)
            open_orders = await asyncio.to_thread(self._hyper.open_orders, address)
            end_ms = int(time.time() * 1000)
            start_ms = end_ms - 24 * 60 * 60 * 1000
            try:
                fills = await asyncio.to_thread(self._hyper.user_fills_by_time, address, start_ms, end_ms)
            except Exception:
                fills = await asyncio.to_thread(self._hyper.user_fills, address)

            margin = state.get("marginSummary", {})
            withdrawable = state.get("withdrawable", 0)

            result.equity = float(margin.get("accountValue", 0) or 0)
            result.available = float(withdrawable or 0)

            positions: List[Position] = []
            unrealized_total = 0.0
            for asset in state.get("assetPositions", []):
                position = asset.get("position", {})
                size = float(position.get("szi", 0) or 0)
                if abs(size) < 1e-8:
                    continue
                coin = position.get("coin", "")
                entry_px = float(position.get("entryPx", 0) or 0)
                mark_px = float(mids.get(coin, entry_px) or entry_px)
                pnl = float(position.get("unrealizedPnl", 0) or 0)
                leverage_meta = position.get("leverage", {})
                leverage = float(leverage_meta.get("value", 0) or 0)
                direction = "LONG" if size >= 0 else "SHORT"
                positions.append(
                    Position(
                        venue="hyperliquid",
                        symbol=coin,
                        direction=direction,
                        size=abs(size),
                        entry_price=entry_px,
                        mark_price=mark_px,
                        pnl=pnl,
                        leverage=leverage,
                    )
                )
                unrealized_total += pnl

            result.unrealized_pnl = unrealized_total
            result.open_positions = positions
            result.open_orders_count = len(open_orders)

            realized = 0.0
            volume = 0.0
            trade_rows: List[Trade] = []
            for fill in fills[:500]:
                fill_side = fill.get("side", "")
                coin = fill.get("coin", fill.get("name", ""))
                px = float(fill.get("px", fill.get("price", 0)) or 0)
                sz = float(fill.get("sz", fill.get("size", 0)) or 0)
                fee = float(fill.get("fee", 0) or 0)
                pnl = float(fill.get("pnl", fill.get("realizedPnl", 0)) or 0)
                ts = int(fill.get("timestamp", fill.get("time", time.time() * 1000)))
                realized += pnl
                volume += abs(sz * px)
                trade_rows.append(
                    Trade(
                        venue="hyperliquid",
                        symbol=coin,
                        side="BUY" if fill_side in ("B", "buy", True) else "SELL",
                        size=abs(sz),
                        price=px,
                        fee=fee,
                        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts / 1000)),
                    )
                )

            result.realized_pnl = realized
            result.volume = volume
            result.trades = trade_rows
        except Exception as exc:  # pragma: no cover - network issues
            logger.error("hyperliquid_metrics_failed", error=str(exc))
        return result

    async def _fetch_aster(self) -> VenueMetrics:
        result = VenueMetrics(venue="aster", label=self._labels.get("aster", "Aster DEX"))
        if not self._aster:
            return result
        try:
            account = await self._aster.get("/fapi/v4/account", signed=True)
            logger.info("aster_account_snapshot", payload=account)
            positions_raw = account.get("positions", []) if isinstance(account, dict) else []
            result.equity = float(account.get("totalWalletBalance", 0) or 0)
            result.available = float(account.get("availableBalance", 0) or 0)
            result.realized_pnl = float(account.get("totalRealizedProfit", account.get("totalCrossUnPnl", 0)) or 0)

            open_positions: List[Position] = []
            unrealized_total = 0.0
            for pos in positions_raw:
                amt = float(pos.get("positionAmt", 0) or 0)
                if abs(amt) < 1e-8:
                    continue
                symbol = pos.get("symbol", "")
                mark = float(pos.get("markPrice", 0) or 0)
                entry = float(pos.get("entryPrice", 0) or 0)
                pnl = float(pos.get("unRealizedProfit", 0) or 0)
                leverage = float(pos.get("leverage", 0) or 0)
                direction = "LONG" if amt >= 0 else "SHORT"
                open_positions.append(
                    Position(
                        venue="aster",
                        symbol=symbol,
                        direction=direction,
                        size=abs(amt),
                        entry_price=entry,
                        mark_price=mark,
                        pnl=pnl,
                        leverage=leverage,
                    )
                )
                unrealized_total += pnl
            result.open_positions = open_positions
            result.unrealized_pnl = unrealized_total

            orders = await self._aster.get("/fapi/v1/openOrders", signed=True)
            result.open_orders_count = len(orders) if isinstance(orders, list) else 0

            # Recent trades aggregation
            end_ms = int(time.time() * 1000)
            start_ms = end_ms - 24 * 60 * 60 * 1000
            trades: List[Trade] = []
            volume = 0.0
            symbols = {p.symbol for p in open_positions if p.symbol}
            if not symbols:
                symbols = {f"{s.replace('/', '').upper()}USDT" for s in self._settings.screening.symbols}
            for symbol in symbols:
                params = {"symbol": symbol.replace("/", ""), "startTime": str(start_ms), "endTime": str(end_ms), "limit": "1000"}
                try:
                    history = await self._aster.get("/fapi/v1/userTrades", params=params, signed=True)
                except httpx.HTTPStatusError as exc:  # pragma: no cover - rate limits
                    logger.warning("aster_trades_failed", symbol=symbol, error=str(exc))
                    continue
                if not isinstance(history, list):
                    continue
                for trade in history:
                    qty = float(trade.get("qty", 0) or 0)
                    price = float(trade.get("price", 0) or 0)
                    fee = float(trade.get("commission", 0) or 0)
                    timestamp = int(trade.get("time", end_ms))
                    volume += abs(qty * price)
                    trades.append(
                        Trade(
                            venue="aster",
                            symbol=trade.get("symbol", symbol),
                            side=trade.get("side", ""),
                            size=qty,
                            price=price,
                            fee=fee,
                            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(timestamp / 1000)),
                        )
                    )

            result.trades = trades
            result.volume = volume
        except Exception as exc:  # pragma: no cover - network issues
            logger.error("aster_metrics_failed", error=str(exc))
        return result
