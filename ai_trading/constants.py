from __future__ import annotations

from enum import Enum


class Venue(str, Enum):
    HYPERLIQUID = "hyperliquid"
    ASTER = "aster"


class SetupName(str, Enum):
    EMA_CROSS_PULLBACK = "ema_cross_pullback"
    BB_SQUEEZE_BREAKOUT = "bb_squeeze_breakout"
    LIQ_HUNT_REVERSAL = "liq_hunt_reversal"


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    FLAT = "FLAT"
    FADE_LONG = "FADE_LONG"
    FADE_SHORT = "FADE_SHORT"


class OrderType(str, Enum):
    LIMIT = "limit"
    IOC = "ioc"
    TRIGGER = "trigger"
