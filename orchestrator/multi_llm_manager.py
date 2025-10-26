"""
Multi-LLM Manager

Orchestrates multiple LLM instances trading in parallel, each with their own:
- LLM model (e.g., Qwen, DeepSeek, GPT-4)
- AsterDEX account (separate API keys)
- Performance tracking

This allows comparing which LLM performs best at live trading.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import structlog

from ai_trading.config import LLMInstanceConfig, TradingSettings, load_settings
from ai_trading.constants import Venue
from ai_trading.notifications import TelegramNotifier
from orchestrator.pipeline import PlannerOrchestrator
from router.execution_router import ExecutionRouter

logger = structlog.get_logger(__name__)


@dataclass
class LLMInstanceStats:
    """Performance statistics for a single LLM instance"""

    name: str
    model: str
    provider: str
    account_id: str

    # Trading stats
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    total_pnl_usd: float = 0.0
    current_equity: float = 0.0  # Live balance from exchange
    starting_equity: float = 0.0  # Captured at first query

    # LLM stats
    total_api_calls: int = 0
    total_api_cost_usd: float = 0.0
    avg_confidence: float = 0.0

    # Status
    is_running: bool = False
    last_trade_time: Optional[float] = None
    error_count: int = 0
    last_error: Optional[str] = None

    @property
    def win_rate(self) -> float:
        """Win rate percentage"""
        if self.total_trades == 0:
            return 0.0
        return (self.winning_trades / self.total_trades) * 100

    @property
    def profit_factor(self) -> float:
        """Profit factor (gross profit / gross loss)"""
        if self.losing_trades == 0 or self.total_pnl_usd <= 0:
            return 0.0
        # Simplified calculation - would need actual wins/losses breakdown
        return abs(self.total_pnl_usd / max(1.0, self.total_trades - self.winning_trades))

    @property
    def roi_pct(self) -> float:
        """Return on investment percentage (based on live balance)"""
        if self.starting_equity == 0:
            return 0.0
        return ((self.current_equity - self.starting_equity) / self.starting_equity) * 100

    @property
    def cost_per_trade(self) -> float:
        """Average LLM API cost per trade"""
        if self.total_trades == 0:
            return 0.0
        return self.total_api_cost_usd / self.total_trades


def _run_llm_instance(instance_config: LLMInstanceConfig, settings: TradingSettings) -> None:
    """
    Run a single LLM instance in a separate process.

    Args:
        instance_config: Configuration for this LLM instance
        settings: Global trading settings (will be overridden with instance-specific values)
    """
    # Override settings with instance-specific configuration
    settings.llm.model = instance_config.model
    settings.llm.api_key = instance_config.api_key
    settings.llm.base_url = instance_config.base_url
    settings.llm.temperature = instance_config.temperature

    settings.aster.api_key = instance_config.aster_api_key
    settings.aster.api_secret = instance_config.aster_api_secret
    settings.aster.account_id = instance_config.aster_account_id

    # Disable other venues (multi-LLM only supports Aster for now)
    settings.venues.enable_hyperliquid = False
    settings.venues.enable_aster = True

    logger.info(
        "llm_instance_starting",
        name=instance_config.name,
        provider=instance_config.provider,
        model=instance_config.model,
        account_id=instance_config.aster_account_id,
    )

    try:
        # Create orchestrator for this LLM instance
        orchestrator = PlannerOrchestrator(settings=settings)

        # Run the trading loop
        # This is a simplified loop - would need to integrate with actual bot run logic
        asyncio.run(_trading_loop(instance_config, orchestrator))

    except Exception as e:
        logger.error(
            "llm_instance_error",
            name=instance_config.name,
            error=str(e),
            exc_info=True,
        )


async def _trading_loop(instance_config: LLMInstanceConfig, orchestrator: PlannerOrchestrator) -> None:
    """
    Main trading loop for a single LLM instance with Telegram notifications.

    Runs the full screen -> analyze -> decide -> validate trading cycle.
    """
    from riskd.risk_manager import RiskEngine

    logger.info("trading_loop_started", name=instance_config.name)

    # Initialize Telegram notifier
    notifier = TelegramNotifier(orchestrator._settings)

    try:
        # Create risk engine for this instance
        risk_engine = RiskEngine(settings=orchestrator._settings)

        # Run enhanced trading loop with notifications
        await _enhanced_trading_loop(
            instance_config=instance_config,
            orchestrator=orchestrator,
            risk_engine=risk_engine,
            notifier=notifier,
        )

    except asyncio.CancelledError:
        logger.info("trading_loop_cancelled", name=instance_config.name)
    except Exception as e:
        logger.error(
            "trading_loop_error",
            name=instance_config.name,
            error=str(e),
            exc_info=True,
        )
        # Notify error
        await notifier.notify_error(
            llm_name=instance_config.name,
            error_type="TradingLoopError",
            error_message=str(e),
        )


async def _enhanced_trading_loop(
    instance_config: LLMInstanceConfig,
    orchestrator: PlannerOrchestrator,
    risk_engine,
    notifier: TelegramNotifier,
) -> None:
    """
    Enhanced trading loop with Telegram notifications at each stage.
    """
    from router.execution_router import ExecutionRouter
    from ai_trading.constants import Venue

    cycle_number = 0

    logger.info("planner_loop_start", mode="live", venue="aster", name=instance_config.name)

    while True:
        cycle_number += 1

        try:
            # Notify cycle start
            await notifier.notify_cycle_start(instance_config.name, cycle_number)

            # SCREEN phase
            screen = await orchestrator.screen(orchestrator._settings.screening.symbols)

            # Notify screen results
            await notifier.notify_screen_results(
                llm_name=instance_config.name,
                universe=[s.model_dump() for s in screen.universe],
                total_symbols=len(orchestrator._settings.screening.symbols),
            )

            # ANALYZE phase for each candidate
            for candidate in screen.universe:
                try:
                    # Analyze the symbol
                    analyze = await orchestrator.analyze(candidate.symbol)

                    # Notify analysis results
                    await notifier.notify_analyze_results(
                        llm_name=instance_config.name,
                        symbol=candidate.symbol,
                        analysis=analyze.model_dump(),
                    )

                    # Check if meets minimum confidence
                    if analyze.composite.confidence < orchestrator._settings.prompts.min_confidence_to_trade:
                        continue

                    # DECIDE phase
                    try:
                        decision = await orchestrator.decide(candidate.symbol)
                    except Exception as exc:
                        logger.error("decide_failed", symbol=candidate.symbol, error=str(exc))
                        await notifier.notify_error(
                            llm_name=instance_config.name,
                            error_type="DecideFailed",
                            error_message=str(exc),
                            context=f"Symbol: {candidate.symbol}",
                        )
                        continue

                    # Validate decision with risk engine
                    validated = risk_engine.validate_decision(decision)

                    # Get current account balance for notification
                    router = ExecutionRouter(settings=orchestrator._settings)
                    adapter = router.adapter(Venue.ASTER)
                    account_balance = 0.0
                    if adapter:
                        balance = await adapter.get_account_balance()
                        if balance:
                            account_balance = balance

                    # Notify trade decision (if execute=True)
                    await notifier.notify_trade_decision(
                        llm_name=instance_config.name,
                        symbol=candidate.symbol,
                        decision=validated.raw_decision.model_dump(),
                        account_balance=account_balance,
                    )

                    if not validated.execute:
                        continue

                    logger.info("validated_decision", decision=validated.model_dump())

                    # TODO: Execute trade and notify execution
                    # This would require integration with the execution engine
                    # For now, we just log the validated decision

                except Exception as exc:
                    logger.error("analyze_failed", symbol=candidate.symbol, error=str(exc))
                    await notifier.notify_error(
                        llm_name=instance_config.name,
                        error_type="AnalyzeFailed",
                        error_message=str(exc),
                        context=f"Symbol: {candidate.symbol}",
                    )
                    continue

        except Exception as exc:
            logger.error("cycle_error", cycle=cycle_number, error=str(exc), exc_info=True)
            await notifier.notify_error(
                llm_name=instance_config.name,
                error_type="CycleError",
                error_message=str(exc),
                context=f"Cycle #{cycle_number}",
            )

        # Sleep until next cycle
        await asyncio.sleep(orchestrator._settings.prompts.re_eval_minutes * 60)


class MultiLLMManager:
    """
    Manages multiple LLM instances trading in parallel.

    Usage:
        manager = MultiLLMManager(settings)
        manager.start_all()

        # Monitor performance
        stats = manager.get_all_stats()

        # Stop when done
        manager.stop_all()
    """

    def __init__(self, settings: TradingSettings):
        self.settings = settings
        self.processes: Dict[str, multiprocessing.Process] = {}
        self.stats: Dict[str, LLMInstanceStats] = {}

        # Validate multi-LLM configuration
        if not settings.multi_llm.enabled:
            raise ValueError("Multi-LLM mode not enabled in settings")

        if len(settings.multi_llm.instances) == 0:
            raise ValueError("No LLM instances configured")

        if len(settings.multi_llm.instances) != settings.multi_llm.count:
            logger.warning(
                "llm_count_mismatch",
                expected=settings.multi_llm.count,
                actual=len(settings.multi_llm.instances),
            )

        # Initialize stats for each instance
        for instance in settings.multi_llm.instances:
            self.stats[instance.name] = LLMInstanceStats(
                name=instance.name,
                model=instance.model,
                provider=instance.provider,
                account_id=instance.aster_account_id,
                current_equity=0.0,  # Will be fetched from live balance
                starting_equity=0.0,  # Will be set on first balance query
            )

    def start_all(self) -> None:
        """Start all LLM instances in separate processes"""
        logger.info(
            "starting_all_llm_instances",
            count=len(self.settings.multi_llm.instances),
        )

        for instance in self.settings.multi_llm.instances:
            self.start_instance(instance.name)

    def start_instance(self, name: str) -> None:
        """Start a specific LLM instance by name"""
        # Find instance config
        instance_config = None
        for inst in self.settings.multi_llm.instances:
            if inst.name == name:
                instance_config = inst
                break

        if instance_config is None:
            raise ValueError(f"LLM instance '{name}' not found in configuration")

        # Check if already running
        if name in self.processes and self.processes[name].is_alive():
            logger.warning("llm_instance_already_running", name=name)
            return

        logger.info(
            "starting_llm_instance",
            name=name,
            model=instance_config.model,
            provider=instance_config.provider,
        )

        # Start process
        process = multiprocessing.Process(
            target=_run_llm_instance,
            args=(instance_config, self.settings),
            name=f"llm-{name}",
        )
        process.start()

        self.processes[name] = process
        self.stats[name].is_running = True

        logger.info("llm_instance_started", name=name, pid=process.pid)

    def stop_instance(self, name: str, timeout: float = 10.0) -> None:
        """Stop a specific LLM instance by name"""
        if name not in self.processes:
            logger.warning("llm_instance_not_found", name=name)
            return

        process = self.processes[name]

        if not process.is_alive():
            logger.info("llm_instance_already_stopped", name=name)
            self.stats[name].is_running = False
            return

        logger.info("stopping_llm_instance", name=name, pid=process.pid)

        # Graceful termination
        process.terminate()
        process.join(timeout=timeout)

        # Force kill if still alive
        if process.is_alive():
            logger.warning("force_killing_llm_instance", name=name, pid=process.pid)
            process.kill()
            process.join(timeout=2.0)

        self.stats[name].is_running = False
        logger.info("llm_instance_stopped", name=name)

    def stop_all(self, timeout: float = 10.0) -> None:
        """Stop all LLM instances"""
        logger.info("stopping_all_llm_instances", count=len(self.processes))

        for name in list(self.processes.keys()):
            self.stop_instance(name, timeout=timeout)

    def get_stats(self, name: str) -> Optional[LLMInstanceStats]:
        """Get statistics for a specific LLM instance"""
        return self.stats.get(name)

    def get_all_stats(self) -> Dict[str, LLMInstanceStats]:
        """Get statistics for all LLM instances"""
        return self.stats.copy()

    def get_leaderboard(self) -> List[LLMInstanceStats]:
        """
        Get LLM instances sorted by performance (ROI descending).

        Returns:
            List of LLMInstanceStats sorted by ROI percentage
        """
        return sorted(
            self.stats.values(),
            key=lambda s: s.roi_pct,
            reverse=True,
        )

    def is_running(self, name: str) -> bool:
        """Check if a specific LLM instance is running"""
        if name not in self.processes:
            return False
        return self.processes[name].is_alive()

    def health_check(self) -> Dict[str, bool]:
        """
        Check health status of all instances.

        Returns:
            Dict mapping instance name to health status (True = healthy)
        """
        health = {}
        for name, process in self.processes.items():
            is_alive = process.is_alive()
            stats = self.stats[name]

            # Consider healthy if:
            # 1. Process is alive
            # 2. Error count is low
            # 3. Has made at least one trade OR just started (< 5 min)
            is_healthy = (
                is_alive
                and stats.error_count < 5
                and (
                    stats.total_trades > 0
                    or stats.last_trade_time is None
                    or (time.time() - stats.last_trade_time) < 300
                )
            )
            health[name] = is_healthy

        return health

    async def update_live_balances(self) -> None:
        """
        Fetch live account balances from AsterDEX for all LLM instances.
        Updates current_equity and sets starting_equity on first call.
        Also updates is_running status by checking if processes are alive.
        """
        for instance in self.settings.multi_llm.instances:
            try:
                # Update is_running status based on process status
                stats = self.stats[instance.name]
                if instance.name in self.processes:
                    process = self.processes[instance.name]
                    stats.is_running = process.is_alive()
                else:
                    stats.is_running = False

                # Create temporary settings for this instance
                temp_settings = self.settings.model_copy(deep=True)
                temp_settings.aster.api_key = instance.aster_api_key
                temp_settings.aster.api_secret = instance.aster_api_secret
                temp_settings.aster.account_id = instance.aster_account_id

                # Get AsterDEX adapter
                router = ExecutionRouter(settings=temp_settings)
                adapter = router.adapter(Venue.ASTER)

                if adapter is None:
                    logger.warning("aster_adapter_unavailable", instance=instance.name)
                    continue

                # Fetch account balance
                balance = await adapter.get_account_balance()

                if balance is None:
                    logger.warning("balance_fetch_failed", instance=instance.name)
                    continue

                # Update stats
                stats.current_equity = balance

                # Set starting equity on first update
                if stats.starting_equity == 0.0:
                    stats.starting_equity = balance
                    logger.info(
                        "starting_equity_set",
                        instance=instance.name,
                        starting_equity=balance,
                    )

                logger.debug(
                    "balance_updated",
                    instance=instance.name,
                    balance=balance,
                    roi_pct=stats.roi_pct,
                    is_running=stats.is_running,
                )

            except Exception as e:
                logger.error(
                    "balance_update_error",
                    instance=instance.name,
                    error=str(e),
                    exc_info=True,
                )

    def get_combined_stats(self) -> Dict[str, float]:
        """
        Get combined stats across all LLM instances.

        Returns:
            Dict with aggregated metrics
        """
        total_equity = sum(s.current_equity for s in self.stats.values())
        total_starting = sum(s.starting_equity for s in self.stats.values())
        total_pnl = sum(s.total_pnl_usd for s in self.stats.values())
        total_trades = sum(s.total_trades for s in self.stats.values())
        total_wins = sum(s.winning_trades for s in self.stats.values())
        total_api_cost = sum(s.total_api_cost_usd for s in self.stats.values())

        combined_roi = 0.0
        if total_starting > 0:
            combined_roi = ((total_equity - total_starting) / total_starting) * 100

        combined_win_rate = 0.0
        if total_trades > 0:
            combined_win_rate = (total_wins / total_trades) * 100

        return {
            "total_equity": total_equity,
            "total_starting_equity": total_starting,
            "total_pnl_usd": total_pnl,
            "total_trades": total_trades,
            "total_winning_trades": total_wins,
            "combined_roi_pct": combined_roi,
            "combined_win_rate": combined_win_rate,
            "total_api_cost_usd": total_api_cost,
            "instance_count": len(self.stats),
        }

    def print_summary(self) -> None:
        """Print a formatted summary of all LLM instances"""
        print("\n" + "=" * 80)
        print("MULTI-LLM PERFORMANCE SUMMARY")
        print("=" * 80)

        leaderboard = self.get_leaderboard()

        for i, stats in enumerate(leaderboard, 1):
            status_emoji = "🟢" if stats.is_running else "🔴"
            print(f"\n#{i} {status_emoji} {stats.name} ({stats.provider} - {stats.model})")
            print(f"   Account: {stats.account_id}")
            print(f"   ROI: {stats.roi_pct:+.2f}% | PnL: ${stats.total_pnl_usd:+.2f}")
            print(f"   Trades: {stats.total_trades} (Win Rate: {stats.win_rate:.1f}%)")
            print(f"   Equity: ${stats.current_equity:.2f} (Started: ${stats.starting_equity:.2f})")
            print(f"   LLM Cost: ${stats.total_api_cost_usd:.4f} ({stats.total_api_calls} calls)")

            if stats.last_error:
                print(f"   ⚠️  Last Error: {stats.last_error}")

        # Print combined stats
        combined = self.get_combined_stats()
        print(f"\n{'='*80}")
        print("COMBINED PERFORMANCE")
        print(f"{'='*80}")
        print(f"Total Equity: ${combined['total_equity']:.2f} (Started: ${combined['total_starting_equity']:.2f})")
        print(f"Combined ROI: {combined['combined_roi_pct']:+.2f}%")
        print(f"Total PnL: ${combined['total_pnl_usd']:+.2f}")
        print(f"Total Trades: {combined['total_trades']} (Win Rate: {combined['combined_win_rate']:.1f}%)")
        print(f"Total LLM Cost: ${combined['total_api_cost_usd']:.4f}")

        print("\n" + "=" * 80)
