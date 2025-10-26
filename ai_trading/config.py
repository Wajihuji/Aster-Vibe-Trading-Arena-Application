from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic import BaseModel, Field, PositiveFloat, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class VenueSwitches(BaseModel):
    enable_hyperliquid: bool = True
    enable_aster: bool = False

    @property
    def enabled(self) -> List[str]:
        venues: List[str] = []
        if self.enable_hyperliquid:
            venues.append("hyperliquid")
        if self.enable_aster:
            venues.append("aster")
        return venues


class LLMConfig(BaseModel):
    base_url: str = "https://openrouter.ai/api/v1"
    model: str = "qwen/qwen-2.5-14b-instruct"
    api_key: str = ""
    referer: str = ""
    title: str = ""
    cost_cap_usd_per_day: PositiveFloat = 20.0
    temperature: float = 0.1

    @property
    def extra_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.referer:
            headers["HTTP-Referer"] = self.referer
        if self.title:
            headers["X-Title"] = self.title
        return headers


class LLMInstanceConfig(BaseModel):
    """Configuration for a single LLM instance in multi-LLM mode"""
    name: str  # e.g., "qwen-trader", "deepseek-trader"
    provider: str  # e.g., "qwen", "deepseek", "openai"
    model: str  # e.g., "qwen/qwen-2.5-14b-instruct"
    api_key: str
    temperature: float = 0.1
    base_url: str = "https://openrouter.ai/api/v1"

    # AsterDEX account for this LLM instance
    aster_api_key: str
    aster_api_secret: str
    aster_account_id: str  # AsterDEX account ID (uses live balance)


class MultiLLMConfig(BaseModel):
    """Configuration for multi-LLM mode"""
    enabled: bool = False
    count: int = Field(default=1, ge=1, le=4)  # 1-4 LLM instances
    instances: List[LLMInstanceConfig] = Field(default_factory=list)


class ScreeningConfig(BaseModel):
    symbols: List[str] = Field(default_factory=lambda: ["BTC", "ETH", "SOL", "XRP", "DOGE"])
    min_volume_usd: PositiveFloat = 50_000_000
    funding_screen_min: float = -0.001
    funding_screen_max: float = 0.001
    atr_pct_min: float = 0.015
    require_oi_rising: bool = True

    @field_validator("symbols", mode="before")
    @classmethod
    def _split_symbols(cls, value: List[str] | str) -> List[str]:
        if isinstance(value, list):
            return value
        return [sym.strip().upper() for sym in value.split(",") if sym.strip()]


class RiskConfig(BaseModel):
    max_trade_risk_pct: PositiveFloat = 1.5
    leverage_cap: PositiveFloat = 20.0
    leverage_cap_atr_5pct: PositiveFloat = 10.0
    leverage_cap_atr_8pct: PositiveFloat = 5.0
    max_open_positions: int = 2
    daily_drawdown_halt_pct: PositiveFloat = 5.0
    price_band_bps: PositiveFloat = 40.0
    news_lock_minutes_before: int = 45
    news_lock_minutes_after: int = 45


class ExecutionConfig(BaseModel):
    prefer_maker: bool = True
    ioc_to_mid_on_urgency: bool = True
    trail_stop_atr_mult: PositiveFloat = 3.0
    partial_tp1_r_mult: PositiveFloat = 1.5
    move_sl_to_be_on_tp1: bool = True


class TechnicalConfig(BaseModel):
    ema_fast: int = 9
    ema_slow: int = 21
    rsi_period: int = 14
    bb_period: int = 20
    bb_stdev: PositiveFloat = 2.0
    vwap_window_hours: PositiveFloat = 4.0
    atr_period: int = 14
    volume_lookback: int = 20
    cvd_enabled: bool = True
    ob_imbalance_enabled: bool = True
    liq_cluster_enabled: bool = True
    liq_cluster_near_pct: PositiveFloat = 0.03


class PromptConfig(BaseModel):
    min_confidence_to_trade: PositiveFloat = 75
    re_eval_minutes: PositiveFloat = 15


class HyperliquidConfig(BaseModel):
    network: str = "mainnet"
    public_base_url: str = "https://api.hyperliquid.xyz"
    public_info_url: str = "https://api.hyperliquid.xyz/info"
    public_exchange_url: str = "https://api.hyperliquid.xyz/exchange"
    ws_url: str = "wss://api.hyperliquid.xyz/ws"
    account_address: str = ""
    secret_key: str = ""


class AsterConfig(BaseModel):
    base_url: str = "https://fapi.asterdex.com"
    api_key: str = ""
    api_secret: str = ""
    ws_url: str = "wss://fapi.asterdex.com/ws"
    account_id: str = ""


class DataSinks(BaseModel):
    redis_url: str = "redis://localhost:6379/0"
    clickhouse_url: str = "http://localhost:8123"
    parquet_path: Path = Path("./data/parquet")


class NotificationConfig(BaseModel):
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class TelemetryConfig(BaseModel):
    prometheus_port: int = 9100


class TradingSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env",),
        env_prefix="",
        case_sensitive=False,
        env_nested_delimiter="__",
        extra="allow",  # Allow extra fields to prevent validation errors
    )

    app_env: str = Field(default="prod", alias="APP_ENV")
    timezone: str = Field(default="America/Chicago", alias="TZ")
    venues: VenueSwitches = Field(default_factory=VenueSwitches)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    multi_llm: MultiLLMConfig = Field(default_factory=MultiLLMConfig)
    screening: ScreeningConfig = Field(default_factory=ScreeningConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    technicals: TechnicalConfig = Field(default_factory=TechnicalConfig)
    prompts: PromptConfig = Field(default_factory=PromptConfig)
    hyperliquid: HyperliquidConfig = Field(default_factory=HyperliquidConfig)
    aster: AsterConfig = Field(default_factory=AsterConfig)
    data: DataSinks = Field(default_factory=DataSinks)
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)
    telemetry: TelemetryConfig = Field(default_factory=TelemetryConfig)

    @property
    def max_positions(self) -> int:
        return self.risk.max_open_positions

    def ensure_valid(self) -> None:
        """Raise informative errors for invalid state."""
        if self.risk.max_trade_risk_pct > 1.5:
            raise ValueError("MAX_TRADE_RISK_PCT cannot exceed 1.5")
        if self.risk.leverage_cap > 20:
            raise ValueError("LEVERAGE_CAP cannot exceed 20x")
        if self.prompts.min_confidence_to_trade < 0 or self.prompts.min_confidence_to_trade > 100:
            raise ValueError("MIN_CONFIDENCE_TO_TRADE must be between 0 and 100")


def load_settings() -> TradingSettings:
    import os
    from dotenv import load_dotenv

    # Load .env file
    load_dotenv()

    settings = TradingSettings()

    # Parse multi-LLM instances from environment variables
    if settings.multi_llm.enabled:
        instances = []
        for i in range(1, settings.multi_llm.count + 1):
            # Check if this instance is configured
            name = os.getenv(f"LLM_{i}_NAME")
            if not name:
                continue

            # Parse all fields for this instance
            instance = LLMInstanceConfig(
                name=name,
                provider=os.getenv(f"LLM_{i}_PROVIDER", "unknown"),
                model=os.getenv(f"LLM_{i}_MODEL", ""),
                api_key=os.getenv(f"LLM_{i}_API_KEY", ""),
                temperature=float(os.getenv(f"LLM_{i}_TEMPERATURE", "0.1")),
                base_url=os.getenv(f"LLM_{i}_BASE_URL", "https://openrouter.ai/api/v1"),
                aster_api_key=os.getenv(f"LLM_{i}_ASTER_API_KEY", ""),
                aster_api_secret=os.getenv(f"LLM_{i}_ASTER_API_SECRET", ""),
                aster_account_id=os.getenv(f"LLM_{i}_ASTER_ACCOUNT_ID", ""),
            )
            instances.append(instance)

        settings.multi_llm.instances = instances

    settings.ensure_valid()
    return settings
