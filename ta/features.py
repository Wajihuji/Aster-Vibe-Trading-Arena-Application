from __future__ import annotations

import pandas as pd

from ai_trading.config import TechnicalConfig
from ta.indicators import atr, bollinger_percent, ema, rsi


def compute_features(df: pd.DataFrame, cfg: TechnicalConfig) -> pd.DataFrame:
    """Compute the required technical feature set."""
    features = df.copy()
    features["ema_fast"] = ema(features["close"], cfg.ema_fast)
    features["ema_slow"] = ema(features["close"], cfg.ema_slow)
    features["rsi"] = rsi(features["close"], cfg.rsi_period)

    bb = bollinger_percent(features["close"], cfg.bb_period, cfg.bb_stdev)
    features = features.join(bb)

    vwap_window = max(int(cfg.vwap_window_hours * 60), 1)
    numerator = (features["close"] * features["volume"]).rolling(window=vwap_window, min_periods=1).sum()
    denominator = features["volume"].rolling(window=vwap_window, min_periods=1).sum().replace(0, pd.NA)
    features["vwap_4h"] = numerator / denominator

    features["atr"] = atr(features["high"], features["low"], features["close"], cfg.atr_period)
    features["atr_pct"] = features["atr"] / features["close"]
    features["vol_avg"] = features["volume"].rolling(window=cfg.volume_lookback).mean()
    features["vol_ratio"] = features["volume"] / features["vol_avg"]

    return features
