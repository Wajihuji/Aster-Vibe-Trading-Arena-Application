from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Optional

import typer

from ai_trading.config import TradingSettings, load_settings
from ai_trading.logging import configure_logging, get_logger
from backtester.engine import BacktestConfig, Backtester
from orchestrator.pipeline import PlannerOrchestrator
from orchestrator.multi_llm_manager import MultiLLMManager
from riskd.risk_manager import RiskEngine
from router.execution_router import ExecutionRouter
from ai_trading.constants import Venue
from ai_trading.data.collector import MarketDataCollector

app = typer.Typer(help="Operational CLI for the AI trading agent.")
logger = get_logger("cli")


def _event_loop() -> asyncio.AbstractEventLoop:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop


def _load_context() -> tuple[TradingSettings, PlannerOrchestrator, RiskEngine]:
    configure_logging()
    settings = load_settings()
    orchestrator = PlannerOrchestrator(settings=settings)
    risk_engine = RiskEngine(settings=settings)
    return settings, orchestrator, risk_engine


def _parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@app.command()
def screen(symbols: str = typer.Option("", help="Comma-separated symbol list override.")) -> None:
    """Run the SCREEN prompt for the configured universe."""
    settings, orchestrator, _ = _load_context()
    symbol_list = (
        [sym.strip().upper() for sym in symbols.split(",") if sym.strip()]
        if symbols
        else settings.screening.symbols
    )

    async def _run() -> None:
        response = await orchestrator.screen(symbol_list=symbol_list)
        typer.echo(json.dumps(response.model_dump(mode="json"), indent=2))

    _event_loop().run_until_complete(_run())


@app.command("collect-data")
def collect_data(
    intervals: str = typer.Option("1m,5m,15m", help="Comma-separated candle intervals."),
    limit: int = typer.Option(500, help="Number of samples to request per interval."),
    poll: int = typer.Option(60, help="Seconds between polls when running continuously."),
    once: bool = typer.Option(False, help="Fetch a single snapshot and exit."),
) -> None:
    """Download recent candles and funding rates to local parquet files."""
    settings, _, _ = _load_context()
    interval_list = _parse_csv(intervals) or ["1m"]
    collector = MarketDataCollector(settings=settings, intervals=interval_list, limit=limit)

    async def _run() -> None:
        if once:
            await collector.collect_once()
        else:
            await collector.run_forever(poll_seconds=poll)

    _event_loop().run_until_complete(_run())


@app.command()
def analyze(symbol: str = typer.Option(..., help="Symbol to analyze.")) -> None:
    """Run ANALYZE prompt for a symbol snapshot."""
    _, orchestrator, _ = _load_context()

    async def _run() -> None:
        response = await orchestrator.analyze(symbol=symbol.upper())
        typer.echo(json.dumps(response.model_dump(mode="json"), indent=2))

    _event_loop().run_until_complete(_run())


@app.command()
def decide(symbol: str = typer.Option(..., help="Symbol to decide on.")) -> None:
    """Run DECIDE prompt and perform risk validation."""
    settings, orchestrator, risk_engine = _load_context()

    async def _run() -> None:
        decision = await orchestrator.decide(symbol=symbol.upper())
        validated = risk_engine.validate_decision(decision)
        typer.echo(json.dumps(validated.model_dump(mode="json"), indent=2))

    _event_loop().run_until_complete(_run())


@app.command()
def run(
    live: bool = typer.Option(False, "--live", help="Run in live trading mode."),
    venue: Optional[str] = typer.Option(None, "--venue", help="Venue to target in live mode."),
) -> None:
    """Start the trading loop (paper by default)."""
    settings, orchestrator, risk_engine = _load_context()
    mode = "live" if live else "paper"
    logger.info("bot_start", mode=mode, venue=venue)

    async def _run() -> None:
        await orchestrator.run(mode=mode, venue=venue, risk_engine=risk_engine)

    _event_loop().run_until_complete(_run())


@app.command()
def backtest(
    setup: str = typer.Option(..., "--setup", help="Strategy setup identifier."),
    start: str = typer.Option(..., "--start", help="Start date YYYY-MM-DD."),
    end: str = typer.Option(..., "--end", help="End date YYYY-MM-DD."),
    symbol: str = typer.Option("BTC", "--symbol", help="Symbol to backtest."),
) -> None:
    """Run a book-aware backtest for a specific setup."""
    settings, _, _ = _load_context()
    cfg = BacktestConfig(
        setup=setup,
        start=datetime.fromisoformat(start),
        end=datetime.fromisoformat(end),
        symbol=symbol.upper(),
    )
    backtester = Backtester(settings=settings)
    report = backtester.run(cfg)
    typer.echo(json.dumps(report.model_dump(mode="json"), indent=2))


@app.command("dashboard")
def dashboard_serve(port: int = typer.Option(8000, "--port")) -> None:
    """Serve the FastAPI dashboard."""
    from dashboard.api.main import serve

    settings, _, _ = _load_context()
    serve(settings=settings, port=port)


@app.command()
def risk(action: str = typer.Argument(..., help="Action: halt|resume|status")) -> None:
    """Interact with the risk daemon."""
    _, _, risk_engine = _load_context()
    match action.lower():
        case "halt":
            risk_engine.manual_halt()
            typer.echo("Risk engine halted.")
        case "resume":
            risk_engine.resume()
            typer.echo("Risk engine resumed.")
        case "status":
            typer.echo(json.dumps(risk_engine.status(), indent=2))
        case _:
            raise typer.BadParameter("Action must be halt|resume|status")


@app.command()
def check(target: str = typer.Argument("all", help="llm|aster|hyperliquid|all")) -> None:
    """Connectivity checks for LLM and venue integrations."""

    settings, orchestrator, _ = _load_context()
    router = ExecutionRouter(settings=settings)

    async def _run() -> None:
        requested = target.lower()
        valid_targets = {"llm", "aster", "hyperliquid", "all"}
        if requested not in valid_targets:
            raise typer.BadParameter("Target must be llm|aster|hyperliquid|all")

        results: dict[str, dict[str, object]] = {}

        if requested in ("llm", "all"):
            ok, detail = await orchestrator.llm_healthcheck()
            results["llm"] = {"ok": ok, "detail": detail}

        if requested in ("hyperliquid", "all"):
            if not settings.venues.enable_hyperliquid:
                results["hyperliquid"] = {"ok": False, "detail": "Hyperliquid disabled in config."}
            else:
                adapter = router.adapter(Venue.HYPERLIQUID)
                if adapter is None:
                    results["hyperliquid"] = {"ok": False, "detail": "Adapter unavailable."}
                else:
                    ok, detail = await adapter.ping()
                    results["hyperliquid"] = {"ok": ok, "detail": detail}

        if requested in ("aster", "all"):
            if not settings.venues.enable_aster:
                results["aster"] = {"ok": False, "detail": "AsterDEX disabled in config."}
            else:
                adapter = router.adapter(Venue.ASTER)
                if adapter is None:
                    results["aster"] = {"ok": False, "detail": "Adapter unavailable."}
                else:
                    ok, detail = await adapter.ping()
                    results["aster"] = {"ok": ok, "detail": detail}

        typer.echo(json.dumps(results, indent=2))

    _event_loop().run_until_complete(_run())


@app.command("multi-llm")
def multi_llm(
    action: str = typer.Argument(..., help="start|stop|status|leaderboard"),
    instance: Optional[str] = typer.Option(None, "--instance", help="Specific instance name (for start/stop)."),
) -> None:
    """Manage multi-LLM trading mode."""

    settings, _, _ = _load_context()

    # Check if multi-LLM is enabled
    if not settings.multi_llm.enabled:
        typer.echo("❌ Multi-LLM mode not enabled in configuration.")
        typer.echo("Set MULTI_LLM__ENABLED=true in .env and configure LLM instances.")
        raise typer.Exit(1)

    manager = MultiLLMManager(settings)

    match action.lower():
        case "start":
            if instance:
                typer.echo(f"Starting LLM instance: {instance}")
                manager.start_instance(instance)
                typer.echo(f"✅ {instance} started")
            else:
                typer.echo(f"Starting all {len(settings.multi_llm.instances)} LLM instances...")
                manager.start_all()
                typer.echo("✅ All instances started")

        case "stop":
            if instance:
                typer.echo(f"Stopping LLM instance: {instance}")
                manager.stop_instance(instance)
                typer.echo(f"✅ {instance} stopped")
            else:
                typer.echo("Stopping all LLM instances...")
                manager.stop_all()
                typer.echo("✅ All instances stopped")

        case "status":
            health = manager.health_check()
            typer.echo("\n📊 Multi-LLM Status:")
            typer.echo("=" * 60)
            for name, is_healthy in health.items():
                status_emoji = "🟢" if is_healthy else "🔴"
                is_running = manager.is_running(name)
                run_status = "running" if is_running else "stopped"
                typer.echo(f"{status_emoji} {name}: {run_status}")
            typer.echo("=" * 60)

        case "leaderboard":
            manager.print_summary()

        case _:
            raise typer.BadParameter("Action must be start|stop|status|leaderboard")
