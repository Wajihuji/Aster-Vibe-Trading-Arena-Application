from __future__ import annotations

from ai_trading.config import TradingSettings
from ai_trading.constants import Direction, OrderType, SetupName
from orchestrator.schema import DecisionEnvelope, DecideResponse, OrderPlan
from riskd.risk_manager import RiskEngine


def test_leverage_clamp():
    settings = TradingSettings()
    engine = RiskEngine(settings=settings)

    decision = DecideResponse(
        execute=True,
        action=Direction.LONG,
        entry=OrderPlan(type=OrderType.LIMIT, price_or_rule="50000"),
        stop_loss=48000,
        take_profit=[52000],
        position_size_usd=1000,
        leverage=50,
        risk_reward=2.0,
        confidence=90,
        reasoning="test",
    )

    envelope = DecisionEnvelope(
        symbol="BTC",
        setup=SetupName.EMA_CROSS_PULLBACK,
        account_equity=1000,
        open_positions=0,
        atr_pct=0.09,
        raw_decision=decision,
    )

    result = engine.validate_decision(envelope)
    assert result.execute is True
    assert result.leverage <= settings.risk.leverage_cap_atr_8pct
