from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List

import numpy as np
import pandas as pd
from pydantic import BaseModel

from ai_trading.config import TradingSettings


@dataclass
class BacktestConfig:
    setup: str
    start: datetime
    end: datetime
    symbol: str


class TradeResult(BaseModel):
    timestamp: datetime
    pnl: float
    fee: float
    reason: str


class BacktestReport(BaseModel):
    symbol: str
    setup: str
    trades: List[TradeResult]
    cumulative_pnl: float
    profit_factor: float
    win_rate: float


class Backtester:
    def __init__(self, settings: TradingSettings):
        self._settings = settings

    def run(self, config: BacktestConfig) -> BacktestReport:
        """Placeholder backtest engine with synthetic results."""
        rng = np.random.default_rng(seed=42)
        periods = pd.date_range(config.start, config.end, freq="4H")
        trades: List[TradeResult] = []
        wins = 0
        gross_profit = 0.0
        gross_loss = 0.0

        for ts in periods:
            pnl = float(rng.normal(loc=10.0, scale=35.0))
            fee = 0.5
            trades.append(TradeResult(timestamp=ts.to_pydatetime(), pnl=pnl, fee=fee, reason=config.setup))
            if pnl > 0:
                wins += 1
                gross_profit += pnl
            else:
                gross_loss += abs(pnl)

        cumulative = sum(tr.pnl for tr in trades) - sum(tr.fee for tr in trades)
        profit_factor = (gross_profit / max(gross_loss, 1.0)) if gross_loss else float("inf")
        win_rate = wins / len(trades) if trades else 0.0

        return BacktestReport(
            symbol=config.symbol,
            setup=config.setup,
            trades=trades,
            cumulative_pnl=cumulative,
            profit_factor=profit_factor,
            win_rate=win_rate,
        )
