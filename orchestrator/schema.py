from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, field_validator

from ai_trading.constants import Direction, OrderType, SetupName


def _coerce_positive_float(value, *, default: float = 1.0) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        numeric = default
    if numeric <= 0:
        numeric = abs(numeric)
    if numeric <= 0:
        numeric = default
    return numeric


def _coerce_positive_sequence(value, *, length: int, default: float = 1.0) -> List[float]:
    if not isinstance(value, list):
        return [_coerce_positive_float(value, default=default)] * length
    cleaned: List[float] = []
    for item in value:
        cleaned.append(_coerce_positive_float(item, default=default))
    if not cleaned:
        cleaned = [default] * length
    while len(cleaned) < length:
        cleaned.append(cleaned[-1])
    if len(cleaned) > length:
        cleaned = cleaned[:length]
    return cleaned


class ScreenedSymbol(BaseModel):
    symbol: str
    confidence: float = Field(..., ge=0, le=100)
    reasons: List[str]
    volatility: float = Field(..., ge=0)
    funding: float
    volume_24h_usd: Optional[float] = Field(default=None, ge=0)
    price: Optional[float] = Field(default=None, gt=0)
    trend_strength: Optional[str] = None  # bullish/bearish/neutral
    setup_potential: Optional[List[str]] = Field(default_factory=list)  # list of viable setups


class ScreenResponse(BaseModel):
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    universe: List[ScreenedSymbol]


class SetupEvaluation(BaseModel):
    valid: bool
    direction: Direction
    confidence: float = Field(..., ge=0, le=100)
    notes: str


class EMACrossEvaluation(SetupEvaluation):
    entry_zone: List[PositiveFloat]
    invalidation: PositiveFloat

    @field_validator("entry_zone", mode="before")
    @classmethod
    def _sanitize_entry_zone(cls, value):
        return _coerce_positive_sequence(value, length=2, default=1.0)

    @field_validator("invalidation", mode="before")
    @classmethod
    def _sanitize_invalidation(cls, value):
        return _coerce_positive_float(value, default=1.0)


class BBSqueezeEvaluation(SetupEvaluation):
    entry_trigger: str
    invalidation: PositiveFloat

    @field_validator("invalidation", mode="before")
    @classmethod
    def _sanitize_invalidation(cls, value):
        return _coerce_positive_float(value, default=1.0)


class LiqHuntEvaluation(SetupEvaluation):
    trigger: str
    invalid_cluster: PositiveFloat

    @field_validator("invalid_cluster", mode="before")
    @classmethod
    def _sanitize_invalid_cluster(cls, value):
        return _coerce_positive_float(value, default=1.0)


class AnalyzeSetups(BaseModel):
    ema_cross_pullback: EMACrossEvaluation
    bb_squeeze_breakout: BBSqueezeEvaluation
    liq_hunt_reversal: LiqHuntEvaluation


class CompositeDecision(BaseModel):
    direction: Direction
    confidence: float = Field(..., ge=0, le=100)
    reasons: List[str]


class AnalyzeResponse(BaseModel):
    symbol: str
    setups: AnalyzeSetups
    composite: CompositeDecision


class OrderPlan(BaseModel):
    type: OrderType = Field(..., alias="type")
    price_or_rule: str
    price: Optional[PositiveFloat] = None

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("price", mode="before")
    @classmethod
    def derive_price(cls, value: float | str | None, values: Dict[str, object]) -> Optional[PositiveFloat]:
        if value:
            return float(value)
        raw = values.get("price_or_rule")
        if isinstance(raw, (float, int)):
            return float(raw)
        if isinstance(raw, str):
            try:
                return float(raw)
            except ValueError:
                return None
        return None


class DecideResponse(BaseModel):
    execute: bool
    action: Direction
    entry: OrderPlan
    stop_loss: PositiveFloat
    take_profit: List[PositiveFloat]
    position_size_usd: PositiveFloat
    leverage: PositiveFloat
    risk_reward: PositiveFloat
    confidence: PositiveFloat = Field(..., ge=0, le=100)
    reasoning: str

    @field_validator("take_profit")
    @classmethod
    def ensure_take_profit(cls, value: List[PositiveFloat]) -> List[PositiveFloat]:
        if not value:
            raise ValueError("take_profit must contain at least one target")
        return value


class DecisionEnvelope(BaseModel):
    symbol: str
    setup: SetupName
    account_equity: PositiveFloat
    open_positions: int
    atr_pct: PositiveFloat
    raw_decision: DecideResponse

    @property
    def is_long(self) -> bool:
        return self.raw_decision.action == Direction.LONG

    @property
    def is_short(self) -> bool:
        return self.raw_decision.action == Direction.SHORT


JsonPayload = Dict[str, object]


class LLMHealthResponse(BaseModel):
    status: str
