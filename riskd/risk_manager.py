from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict

from pydantic import BaseModel

from ai_trading.config import TradingSettings
from ai_trading.logging import get_logger
from orchestrator.schema import DecisionEnvelope, DecideResponse

logger = get_logger("risk-engine")


class RiskValidationResult(BaseModel):
    execute: bool
    action: str
    entry: Dict[str, str | float]
    stop_loss: float
    take_profit: list[float]
    position_size_usd: float
    leverage: float
    risk_reward: float
    confidence: float
    reasoning: str


@dataclass
class RiskState:
    manual_halt: bool = False
    daily_pnl_pct: float = 0.0
    open_positions: int = 0
    halts: Dict[str, bool] = field(default_factory=dict)


class RiskEngine:
    """Applies hard risk constraints to planner decisions."""

    def __init__(self, settings: TradingSettings):
        self._settings = settings
        self._state = RiskState()

    def validate_decision(self, envelope: DecisionEnvelope) -> RiskValidationResult:
        decision = envelope.raw_decision.model_copy(deep=True)
        logger.info("risk_validation_start", decision=decision.model_dump())

        if self._state.manual_halt:
            return self._reject(decision, reason="Manual risk halt active.")

        if self._state.daily_pnl_pct <= -self._settings.risk.daily_drawdown_halt_pct:
            return self._reject(decision, reason="Daily drawdown exceeded.")

        if self._state.open_positions >= self._settings.risk.max_open_positions:
            return self._reject(decision, reason="Max open positions reached.")

        if decision.confidence < self._settings.prompts.min_confidence_to_trade:
            return self._reject(decision, reason="Planner confidence below threshold.")

        allowed_leverage = self._dynamic_leverage_cap(envelope.atr_pct)
        if decision.leverage > allowed_leverage:
            logger.info("leverage_clamped", original=decision.leverage, clamped=allowed_leverage)
            decision.leverage = allowed_leverage

        risk_budget = envelope.account_equity * (self._settings.risk.max_trade_risk_pct / 100)
        risk_estimate = self._estimate_risk(decision)
        if risk_estimate > risk_budget:
            scale = risk_budget / risk_estimate
            decision.position_size_usd *= scale
            logger.info("position_scaled", scale=scale, new_size=decision.position_size_usd)

        if decision.position_size_usd <= 0:
            return self._reject(decision, reason="Position size invalid after scaling.")

        if decision.execute:
            self._state.open_positions += 1

        return RiskValidationResult(
            execute=decision.execute,
            action=decision.action.value,
            entry={"type": decision.entry.type.value, "price": decision.entry.price or 0.0},
            stop_loss=decision.stop_loss,
            take_profit=decision.take_profit,
            position_size_usd=decision.position_size_usd,
            leverage=decision.leverage,
            risk_reward=decision.risk_reward,
            confidence=decision.confidence,
            reasoning=decision.reasoning,
        )

    def _dynamic_leverage_cap(self, atr_pct: float) -> float:
        cap = self._settings.risk.leverage_cap
        if atr_pct > 0.08:
            cap = min(cap, self._settings.risk.leverage_cap_atr_8pct)
        elif atr_pct > 0.05:
            cap = min(cap, self._settings.risk.leverage_cap_atr_5pct)
        return cap

    def _estimate_risk(self, decision: DecideResponse) -> float:
        entry_price = decision.entry.price or 0.0
        if entry_price <= 0:
            return decision.position_size_usd * 0.01
        stop_distance = abs(entry_price - decision.stop_loss)
        if stop_distance <= 0:
            return decision.position_size_usd
        pct_move = stop_distance / entry_price
        return decision.position_size_usd * pct_move

    def _reject(self, decision: DecideResponse, reason: str) -> RiskValidationResult:
        logger.warning("risk_reject", reason=reason)
        return RiskValidationResult(
            execute=False,
            action="SKIP",
            entry={"type": decision.entry.type.value, "price": decision.entry.price or 0.0},
            stop_loss=decision.stop_loss,
            take_profit=decision.take_profit,
            position_size_usd=0.0,
            leverage=0.0,
            risk_reward=0.0,
            confidence=decision.confidence,
            reasoning=reason,
        )

    def manual_halt(self) -> None:
        self._state.manual_halt = True

    def resume(self) -> None:
        self._state.manual_halt = False

    def status(self) -> Dict[str, float | bool]:
        return {
            "manual_halt": self._state.manual_halt,
            "daily_pnl_pct": self._state.daily_pnl_pct,
            "open_positions": self._state.open_positions,
        }
