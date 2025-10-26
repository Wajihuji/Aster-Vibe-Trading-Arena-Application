from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Iterable, List, Optional

from ai_trading.config import TradingSettings
from ai_trading.constants import SetupName
from ai_trading.logging import get_logger
from orchestrator.llm_client import LLMOrchestrator
from orchestrator.prompts import ANALYZE_PROMPT, DECIDE_PROMPT, SCREEN_PROMPT
from ai_trading.data.features import build_symbol_snapshot, snapshot_json
from orchestrator.schema import (
    AnalyzeResponse,
    DecisionEnvelope,
    DecideResponse,
    LLMHealthResponse,
    ScreenResponse,
)

logger = get_logger("planner")


@dataclass
class SymbolContext:
    symbol: str
    price: float = 0.0
    atr_pct: float = 0.0
    open_positions: int = 0
    equity_usd: float = 1_000.0
    snapshot_json: str = "{}"


class PlannerOrchestrator:
    def __init__(self, settings: TradingSettings, llm: Optional[LLMOrchestrator] = None):
        self._settings = settings
        self._llm = llm or LLMOrchestrator(settings=settings)

    async def screen(self, symbol_list: Iterable[str]) -> ScreenResponse:
        prompt = self._render_screen_prompt(symbol_list)
        logger.info("screen_prompt", prompt=prompt)
        return await self._llm.invoke(prompt, name=SCREEN_PROMPT.name, schema=ScreenResponse)

    async def analyze(self, symbol: str) -> AnalyzeResponse:
        ctx = self._symbol_context(symbol)
        prompt = self._render_analyze_prompt(ctx)
        logger.info("analyze_prompt", symbol=symbol, prompt=prompt)
        return await self._llm.invoke(prompt, name=ANALYZE_PROMPT.name, schema=AnalyzeResponse)

    async def decide(self, symbol: str) -> DecisionEnvelope:
        ctx = self._symbol_context(symbol)
        analyze = await self.analyze(symbol)
        prompt = self._render_decide_prompt(ctx, analyze)
        logger.info("decide_prompt", symbol=symbol, prompt=prompt)
        decision = await self._llm.invoke(prompt, name=DECIDE_PROMPT.name, schema=DecideResponse)
        setup = self._best_setup(analyze)
        return DecisionEnvelope(
            symbol=symbol,
            setup=setup,
            account_equity=ctx.equity_usd,
            open_positions=ctx.open_positions,
            atr_pct=ctx.atr_pct,
            raw_decision=decision,
        )

    async def run(self, mode: str, venue: Optional[str], risk_engine) -> None:
        logger.info("planner_loop_start", mode=mode, venue=venue)
        while True:
            screen = await self.screen(self._settings.screening.symbols)
            for candidate in screen.universe:
                try:
                    analyze = await self.analyze(candidate.symbol)
                except Exception as exc:
                    logger.error("analyze_failed", symbol=candidate.symbol, error=str(exc))
                    continue
                if analyze.composite.confidence < self._settings.prompts.min_confidence_to_trade:
                    continue
                try:
                    decision = await self.decide(candidate.symbol)
                except Exception as exc:
                    logger.error("decide_failed", symbol=candidate.symbol, error=str(exc))
                    continue
                validated = risk_engine.validate_decision(decision)
                if not validated.execute:
                    continue
                logger.info("validated_decision", decision=validated.model_dump())
            await asyncio.sleep(self._settings.prompts.re_eval_minutes * 60)

    async def llm_healthcheck(self) -> tuple[bool, str]:
        prompt = 'Respond ONLY with JSON: {"status": "ok"}'
        try:
            response = await self._llm.invoke(prompt, name="llm_health", schema=LLMHealthResponse)
            status = response.status.lower()
            return status == "ok", response.status
        except Exception as exc:  # pragma: no cover - network errors
            logger.error("llm_healthcheck_failed", error=str(exc))
            return False, str(exc)

    def _render_screen_prompt(self, symbols: Iterable[str]) -> str:
        """Render SCREEN prompt with full market data snapshots for each symbol."""
        symbol_snapshots = []
        for symbol in symbols:
            ctx = self._symbol_context(symbol)
            symbol_snapshots.append(f"{symbol}: {ctx.snapshot_json}")

        snapshots_block = "\n\n".join(symbol_snapshots)
        return (
            f"{SCREEN_PROMPT.template}\n\n"
            f"=== MARKET DATA SNAPSHOTS ===\n"
            f"{snapshots_block}\n\n"
            f"=== RISK PARAMETERS ===\n"
            f"- Max risk per trade: 1.5% of account equity\n"
            f"- Base leverage cap: 20x (reduced by volatility: 10x if ATR% > 5%, 5x if ATR% > 8%)\n"
            f"- Max open positions: 2\n"
            f"- Min confidence to trade: {self._settings.prompts.min_confidence_to_trade}\n"
        )

    def _symbol_context(self, symbol: str) -> SymbolContext:
        result = build_symbol_snapshot(self._settings, symbol)
        return SymbolContext(
            symbol=symbol,
            price=result.price if result.price else 0.0,
            atr_pct=result.atr_pct if result.atr_pct else 0.0,
            equity_usd=1_000.0,
            snapshot_json=snapshot_json(result),
        )

    def _render_analyze_prompt(self, ctx: SymbolContext) -> str:
        return f"{ANALYZE_PROMPT.template}\nSymbol: {ctx.symbol}\nSnapshot: {ctx.snapshot_json}"

    def _render_decide_prompt(self, ctx: SymbolContext, analyze: AnalyzeResponse) -> str:
        return (
            f"{DECIDE_PROMPT.template}\nAccount equity: {ctx.equity_usd}\n"
            f"Open positions: {ctx.open_positions}\n"
            f"ATR%: {ctx.atr_pct}\n"
            f"Composite decision: {analyze.composite.model_dump_json()}"
        )

    def _best_setup(self, analyze: AnalyzeResponse) -> SetupName:
        candidates = [
            (SetupName.EMA_CROSS_PULLBACK, analyze.setups.ema_cross_pullback.confidence),
            (SetupName.BB_SQUEEZE_BREAKOUT, analyze.setups.bb_squeeze_breakout.confidence),
            (SetupName.LIQ_HUNT_REVERSAL, analyze.setups.liq_hunt_reversal.confidence),
        ]
        candidates.sort(key=lambda item: item[1], reverse=True)
        return candidates[0][0]
