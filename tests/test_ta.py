import pandas as pd

from ai_trading.config import TechnicalConfig
from ta.features import compute_features


def test_compute_features_shapes():
    cfg = TechnicalConfig()
    data = pd.DataFrame(
        {
            "close": [100 + i for i in range(200)],
            "high": [101 + i for i in range(200)],
            "low": [99 + i for i in range(200)],
            "volume": [1000 + 10 * i for i in range(200)],
        }
    )
    features = compute_features(data, cfg)
    assert {"ema_fast", "ema_slow", "rsi", "bb_percent", "bb_width", "vwap_4h", "atr_pct"}.issubset(features.columns)
