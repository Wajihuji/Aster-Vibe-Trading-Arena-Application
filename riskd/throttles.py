from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict


@dataclass
class ThrottleState:
    order_rate: Dict[str, int] = field(default_factory=dict)
    last_reset: datetime = field(default_factory=datetime.utcnow)


class OrderThrottle:
    """Tracks global and per-symbol order limits."""

    def __init__(self, max_global: int = 90, max_symbol: int = 40):
        self._max_global = max_global
        self._max_symbol = max_symbol
        self._state = ThrottleState()

    def allow(self, symbol: str) -> bool:
        now = datetime.utcnow()
        if now - self._state.last_reset > timedelta(minutes=1):
            self._state = ThrottleState()
        total = sum(self._state.order_rate.values())
        if total >= self._max_global:
            return False
        if self._state.order_rate.get(symbol, 0) >= self._max_symbol:
            return False
        self._state.order_rate[symbol] = self._state.order_rate.get(symbol, 0) + 1
        return True
