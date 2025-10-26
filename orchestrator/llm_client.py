from __future__ import annotations

import asyncio
from typing import Protocol, Type, TypeVar

import orjson
from openai import AsyncOpenAI
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential
from pydantic import ValidationError

from ai_trading.config import TradingSettings
from ai_trading.logging import get_logger

T = TypeVar("T")

logger = get_logger("llm-client")


class LLMError(RuntimeError):
    """Raised when the LLM fails to produce valid JSON."""


class LLMClientProtocol(Protocol):
    async def ainvoke(self, *, prompt: str, name: str) -> str:
        ...


class OpenRouterClient(LLMClientProtocol):
    def __init__(self, settings: TradingSettings):
        self._settings = settings
        self._client = AsyncOpenAI(
            api_key=settings.llm.api_key,
            base_url=settings.llm.base_url,
        )

    async def ainvoke(self, *, prompt: str, name: str) -> str:
        # Use chat completions API (OpenRouter/OpenAI standard)
        # Adjust max_tokens based on task complexity
        max_tokens = 3000 if name == "screen" else 2000

        response = await self._client.chat.completions.create(
            model=self._settings.llm.model,
            messages=[
                {
                    "role": "system",
                    "content": "You are a trading analysis assistant. Always respond with valid JSON matching the requested schema.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=self._settings.llm.temperature,
            max_tokens=max_tokens,
            extra_headers=self._settings.llm.extra_headers or {},
        )
        content = response.choices[0].message.content
        if content is None:
            raise LLMError("Empty response from LLM")
        return content


class OfflineMockClient(LLMClientProtocol):
    """Fallback client used in tests or when no API key is present."""

    async def ainvoke(self, *, prompt: str, name: str) -> str:
        if name == "screen":
            payload = {
                "universe": [
                    {
                        "symbol": "BTC",
                        "confidence": 80,
                        "reasons": ["mocked"],
                        "volatility": 0.04,
                        "funding": 0.0001,
                    }
                ]
            }
        elif name == "analyze":
            payload = {
                "symbol": "BTC",
                "setups": {
                    "ema_cross_pullback": {
                        "valid": True,
                        "direction": "LONG",
                        "confidence": 85,
                        "notes": "Mocked",
                        "entry_zone": [49500, 50000],
                        "invalidation": 48000,
                    },
                    "bb_squeeze_breakout": {
                        "valid": False,
                        "direction": "FLAT",
                        "confidence": 10,
                        "notes": "Mocked",
                        "entry_trigger": "close_above_upper_band",
                        "invalidation": 0,
                    },
                    "liq_hunt_reversal": {
                        "valid": False,
                        "direction": "FADE_SHORT",
                        "confidence": 5,
                        "notes": "Mocked",
                        "trigger": "post_cascade_close",
                        "invalid_cluster": 0,
                    },
                },
                "composite": {
                    "direction": "LONG",
                    "confidence": 85,
                    "reasons": ["Mocked"],
                },
            }
        elif name == "decide":
            payload = {
                "execute": True,
                "action": "LONG",
                "entry": {"type": "limit", "price_or_rule": "50000"},
                "stop_loss": 48000,
                "take_profit": [52000, 54000],
                "position_size_usd": 150,
                "leverage": 5,
                "risk_reward": 2.0,
                "confidence": 85,
                "reasoning": "Mock decision",
            }
        else:
            payload = {"status": "ok"}
        return orjson.dumps(payload).decode()


class LLMOrchestrator:
    def __init__(self, settings: TradingSettings, client: LLMClientProtocol | None = None):
        self._settings = settings
        self._client = client or self._build_client()

    def _build_client(self) -> LLMClientProtocol:
        if not self._settings.llm.api_key:
            return OfflineMockClient()
        return OpenRouterClient(settings=self._settings)

    async def invoke(self, prompt: str, *, name: str, schema: Type[T]) -> T:
        current_prompt = prompt
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential(min=1, max=10),
            retry=retry_if_exception_type(LLMError),
        ):
            with attempt:
                payload = await self._client.ainvoke(prompt=current_prompt, name=name)

                # Debug: Log raw response before any processing
                logger.debug(
                    "llm_raw_response",
                    name=name,
                    raw_length=len(payload),
                    raw_first_100=payload[:100] if payload else "",
                    raw_last_100=payload[-100:] if len(payload) > 100 else "",
                )

                # Strip markdown code fences if present (```json ... ``` or ``` ... ```)
                payload = payload.strip()
                if payload.startswith("```"):
                    # Remove opening fence
                    lines = payload.split("\n")
                    if lines[0].startswith("```"):
                        lines = lines[1:]
                    # Remove closing fence
                    if lines and lines[-1].strip() == "```":
                        lines = lines[:-1]
                    payload = "\n".join(lines).strip()

                # Debug: Log cleaned response
                logger.debug(
                    "llm_cleaned_response",
                    name=name,
                    cleaned_length=len(payload),
                    cleaned_first_100=payload[:100] if payload else "",
                )

                try:
                    data = orjson.loads(payload)
                except orjson.JSONDecodeError as exc:
                    logger.error(
                        "llm_non_json_response",
                        name=name,
                        error=str(exc),
                        payload_preview=payload[:500] if payload else "(empty)",
                    )
                    current_prompt = self._reinforce_prompt(
                        base_prompt=prompt,
                        guidance="Previous response was not valid JSON. Respond with JSON only.",
                    )
                    raise LLMError(f"Non JSON response: {exc}") from exc
                try:
                    return schema.model_validate(data)
                except ValidationError as exc:
                    logger.error("llm_schema_validation_error", name=name, errors=exc.errors())
                    current_prompt = self._reinforce_prompt(
                        base_prompt=prompt,
                        guidance=f"Schema validation failed with errors: {exc.errors()}. "
                        "Respond with JSON EXACTLY matching the schema.",
                    )
                    raise LLMError("Schema validation failed") from exc
        logger.error("llm_retry_exhausted", name=name)
        raise LLMError("Failed to obtain valid JSON from LLM after retries.")

    @staticmethod
    def _reinforce_prompt(base_prompt: str, guidance: str) -> str:
        if "OUTPUT JSON ONLY." not in base_prompt:
            base_prompt = "OUTPUT JSON ONLY.\n" + base_prompt
        return f"{base_prompt}\n\n# STRICT REQUIREMENTS\n{guidance}"


def run_sync(awaitable):
    return asyncio.get_event_loop().run_until_complete(awaitable)
