import pytest
from pydantic import ValidationError

from orchestrator.schema import DecideResponse, OrderPlan
from ai_trading.constants import Direction, OrderType


def test_take_profit_required():
    with pytest.raises(ValidationError):
        DecideResponse(
            execute=True,
            action=Direction.LONG,
            entry=OrderPlan(type=OrderType.LIMIT, price_or_rule="50000"),
            stop_loss=48000,
            take_profit=[],
            position_size_usd=1000,
            leverage=5,
            risk_reward=2.0,
            confidence=80,
            reasoning="invalid",
        )
