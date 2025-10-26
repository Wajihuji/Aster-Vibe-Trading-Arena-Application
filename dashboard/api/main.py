from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import uvicorn

from ai_trading.config import TradingSettings
from ai_trading.logging import configure_logging, get_logger
from orchestrator.multi_llm_manager import MultiLLMManager, LLMInstanceStats

from .data_sources import DashboardDataService
from .models import EquitySeries, Position, SummaryMetrics, Trade

logger = get_logger("dashboard-api")


def build_app(data_service: DashboardDataService, settings: TradingSettings) -> FastAPI:
    app = FastAPI(title="AI Trading Dashboard", version="0.2.0")
    app.state.data_service = data_service
    app.state.settings = settings
    app.state.multi_llm_manager: Optional[MultiLLMManager] = None

    # Initialize multi-LLM manager if enabled
    if settings.multi_llm.enabled:
        try:
            app.state.multi_llm_manager = MultiLLMManager(settings)
            logger.info("multi_llm_manager_initialized", instance_count=len(settings.multi_llm.instances))
        except Exception as e:
            logger.warning("multi_llm_manager_init_failed", error=str(e))

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.on_event("shutdown")
    async def shutdown() -> None:  # pragma: no cover - uvicorn lifecycle
        await app.state.data_service.close()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics/summary", response_model=SummaryMetrics)
    async def metrics_summary(refresh: bool = False) -> SummaryMetrics:
        if refresh:
            app.state.data_service.clear_cache()
        return await app.state.data_service.summary()

    @app.get("/metrics/open-positions", response_model=list[Position])
    async def metrics_positions(venue: str | None = None) -> list[Position]:
        return await app.state.data_service.positions(venue)

    @app.get("/metrics/recent-trades", response_model=list[Trade])
    async def metrics_trades(venue: str | None = None) -> list[Trade]:
        return await app.state.data_service.trades(venue)

    @app.get("/metrics/equity-series", response_model=list[EquitySeries])
    async def metrics_equity_series(venue: str | None = None) -> list[EquitySeries]:
        return app.state.data_service.equity_series(venue)

    # Multi-LLM endpoints
    @app.get("/multi-llm/enabled")
    async def multi_llm_enabled() -> dict[str, bool]:
        """Check if multi-LLM mode is enabled"""
        return {"enabled": app.state.settings.multi_llm.enabled}

    @app.get("/multi-llm/leaderboard")
    async def multi_llm_leaderboard() -> dict[str, list[dict]]:
        """Get multi-LLM performance leaderboard"""
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        if app.state.multi_llm_manager is None:
            raise HTTPException(status_code=500, detail="Multi-LLM manager not initialized")

        leaderboard = app.state.multi_llm_manager.get_leaderboard()

        # Convert to dict format
        result = []
        for stats in leaderboard:
            result.append({
                "name": stats.name,
                "model": stats.model,
                "provider": stats.provider,
                "account_id": stats.account_id,
                "is_running": stats.is_running,
                "total_trades": stats.total_trades,
                "winning_trades": stats.winning_trades,
                "losing_trades": stats.losing_trades,
                "win_rate": stats.win_rate,
                "profit_factor": stats.profit_factor,
                "total_pnl_usd": stats.total_pnl_usd,
                "current_equity": stats.current_equity,
                "starting_equity": stats.starting_equity,
                "roi_pct": stats.roi_pct,
                "total_api_calls": stats.total_api_calls,
                "total_api_cost_usd": stats.total_api_cost_usd,
                "cost_per_trade": stats.cost_per_trade,
                "avg_confidence": stats.avg_confidence,
                "error_count": stats.error_count,
                "last_error": stats.last_error,
            })

        return {"leaderboard": result}

    @app.get("/multi-llm/stats/{instance_name}")
    async def multi_llm_instance_stats(instance_name: str) -> dict:
        """Get stats for a specific LLM instance"""
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        if app.state.multi_llm_manager is None:
            raise HTTPException(status_code=500, detail="Multi-LLM manager not initialized")

        stats = app.state.multi_llm_manager.get_stats(instance_name)
        if stats is None:
            raise HTTPException(status_code=404, detail=f"Instance '{instance_name}' not found")

        return {
            "name": stats.name,
            "model": stats.model,
            "provider": stats.provider,
            "account_id": stats.account_id,
            "is_running": stats.is_running,
            "total_trades": stats.total_trades,
            "winning_trades": stats.winning_trades,
            "losing_trades": stats.losing_trades,
            "win_rate": stats.win_rate,
            "profit_factor": stats.profit_factor,
            "total_pnl_usd": stats.total_pnl_usd,
            "current_equity": stats.current_equity,
            "starting_equity": stats.starting_equity,
            "roi_pct": stats.roi_pct,
            "total_api_calls": stats.total_api_calls,
            "total_api_cost_usd": stats.total_api_cost_usd,
            "cost_per_trade": stats.cost_per_trade,
            "avg_confidence": stats.avg_confidence,
            "error_count": stats.error_count,
            "last_error": stats.last_error,
        }

    @app.get("/multi-llm/health")
    async def multi_llm_health() -> dict[str, dict[str, bool]]:
        """Get health status for all LLM instances"""
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        if app.state.multi_llm_manager is None:
            raise HTTPException(status_code=500, detail="Multi-LLM manager not initialized")

        health = app.state.multi_llm_manager.health_check()
        return {"health": health}

    @app.get("/multi-llm/combined")
    async def multi_llm_combined() -> dict:
        """Get combined performance stats across all LLM instances"""
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        if app.state.multi_llm_manager is None:
            raise HTTPException(status_code=500, detail="Multi-LLM manager not initialized")

        # Update live balances first
        await app.state.multi_llm_manager.update_live_balances()

        # Get combined stats
        combined = app.state.multi_llm_manager.get_combined_stats()

        return {
            "combined": combined,
            "timestamp": time.time(),
        }

    @app.post("/multi-llm/refresh-balances")
    async def multi_llm_refresh_balances() -> dict:
        """Manually refresh live balances for all LLM instances"""
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        if app.state.multi_llm_manager is None:
            raise HTTPException(status_code=500, detail="Multi-LLM manager not initialized")

        await app.state.multi_llm_manager.update_live_balances()

        # Return updated leaderboard
        leaderboard = app.state.multi_llm_manager.get_leaderboard()

        result = []
        for stats in leaderboard:
            result.append({
                "name": stats.name,
                "account_id": stats.account_id,
                "current_equity": stats.current_equity,
                "starting_equity": stats.starting_equity,
                "roi_pct": stats.roi_pct,
            })

        return {
            "message": "Balances refreshed successfully",
            "balances": result,
            "timestamp": time.time(),
        }

    @app.get("/multi-llm/comparison")
    async def multi_llm_comparison() -> dict:
        """
        Get detailed comparison data for all LLM instances.
        Includes individual stats + combined stats + wallet balances.
        """
        import os
        import psutil
        from pathlib import Path

        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        if app.state.multi_llm_manager is None:
            raise HTTPException(status_code=500, detail="Multi-LLM manager not initialized")

        # Update live balances
        await app.state.multi_llm_manager.update_live_balances()

        # Check if multi-LLM bot process is running
        pid_file = Path(".pids/multi-llm.pid")
        is_bot_running = False
        if pid_file.exists():
            try:
                pid = int(pid_file.read_text().strip())
                # Check if process exists and is running
                is_bot_running = psutil.pid_exists(pid)
            except (ValueError, FileNotFoundError):
                is_bot_running = False

        # Get individual stats
        leaderboard = app.state.multi_llm_manager.get_leaderboard()
        instances = []
        for stats in leaderboard:
            instances.append({
                "name": stats.name,
                "model": stats.model,
                "provider": stats.provider,
                "account_id": stats.account_id,
                "is_running": is_bot_running,  # Use actual bot process status
                "current_equity": stats.current_equity,
                "starting_equity": stats.starting_equity,
                "roi_pct": stats.roi_pct,
                "total_pnl_usd": stats.total_pnl_usd,
                "total_trades": stats.total_trades,
                "win_rate": stats.win_rate,
                "profit_factor": stats.profit_factor,
                "total_api_cost_usd": stats.total_api_cost_usd,
                "cost_per_trade": stats.cost_per_trade,
            })

        # Get combined stats
        combined = app.state.multi_llm_manager.get_combined_stats()

        return {
            "instances": instances,
            "combined": combined,
            "timestamp": time.time(),
        }

    @app.get("/multi-llm/positions/{instance_name}")
    async def multi_llm_positions(instance_name: str) -> dict:
        """
        Get live positions for a specific LLM instance.
        """
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        # Find the instance config
        instance_config = None
        for inst in app.state.settings.multi_llm.instances:
            if inst.name == instance_name:
                instance_config = inst
                break

        if not instance_config:
            raise HTTPException(status_code=404, detail=f"Instance {instance_name} not found")

        # Get positions for this account from AsterDEX
        from router.execution_router import ExecutionRouter
        from ai_trading.constants import Venue

        # Create temporary settings for this instance
        temp_settings = app.state.settings.model_copy(deep=True)
        temp_settings.aster.api_key = instance_config.aster_api_key
        temp_settings.aster.api_secret = instance_config.aster_api_secret
        temp_settings.aster.account_id = instance_config.aster_account_id

        router = ExecutionRouter(settings=temp_settings)
        adapter = router.adapter(Venue.ASTER)

        positions = []
        if adapter:
            try:
                # Fetch open positions from AsterDEX
                raw_positions = await adapter.get_open_positions()
                for pos in raw_positions:
                    positions.append({
                        "symbol": pos.get("symbol", ""),
                        "side": pos.get("side", ""),  # LONG or SHORT
                        "size": float(pos.get("size", 0)),
                        "entry_price": float(pos.get("entry_price", 0)),
                        "current_price": float(pos.get("current_price", 0)),
                        "unrealized_pnl": float(pos.get("unrealized_pnl", 0)),
                        "unrealized_pnl_pct": float(pos.get("unrealized_pnl_pct", 0)),
                        "leverage": int(pos.get("leverage", 1)),
                        "margin_usd": float(pos.get("margin", 0)),
                    })
            except Exception as e:
                logger.error("positions_fetch_failed", instance=instance_name, error=str(e))

        return {
            "instance_name": instance_name,
            "positions": positions,
            "timestamp": time.time(),
        }

    @app.get("/multi-llm/trades/{instance_name}")
    async def multi_llm_trades(instance_name: str, limit: int = 50) -> dict:
        """
        Get trade history for a specific LLM instance.
        """
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        # Find the instance config
        instance_config = None
        for inst in app.state.settings.multi_llm.instances:
            if inst.name == instance_name:
                instance_config = inst
                break

        if not instance_config:
            raise HTTPException(status_code=404, detail=f"Instance {instance_name} not found")

        # Get trade history for this account
        from router.execution_router import ExecutionRouter
        from ai_trading.constants import Venue

        # Create temporary settings for this instance
        temp_settings = app.state.settings.model_copy(deep=True)
        temp_settings.aster.api_key = instance_config.aster_api_key
        temp_settings.aster.api_secret = instance_config.aster_api_secret
        temp_settings.aster.account_id = instance_config.aster_account_id

        router = ExecutionRouter(settings=temp_settings)
        adapter = router.adapter(Venue.ASTER)

        trades = []
        if adapter:
            try:
                # Fetch trade history from AsterDEX
                raw_trades = await adapter.get_trade_history(limit=limit)
                for trade in raw_trades:
                    trades.append({
                        "symbol": trade.get("symbol", ""),
                        "side": trade.get("side", ""),
                        "size": float(trade.get("size", 0)),
                        "entry_price": float(trade.get("entry_price", 0)),
                        "exit_price": float(trade.get("exit_price", 0)),
                        "pnl_usd": float(trade.get("pnl", 0)),
                        "pnl_pct": float(trade.get("pnl_pct", 0)),
                        "duration_minutes": int(trade.get("duration_seconds", 0) // 60),
                        "closed_at": trade.get("closed_at", ""),
                    })
            except Exception as e:
                logger.error("trades_fetch_failed", instance=instance_name, error=str(e))

        return {
            "instance_name": instance_name,
            "trades": trades,
            "timestamp": time.time(),
        }

    @app.get("/multi-llm/telegram-messages")
    async def multi_llm_telegram_messages(limit: int = 50) -> dict:
        """
        Get recent Telegram notification messages from logs.
        """
        import json
        import re
        from pathlib import Path

        messages = []

        try:
            # Read from multi-llm log file
            log_file = Path("logs/multi-llm.log")

            if log_file.exists():
                # Read last 1000 lines for performance
                with open(log_file, 'r') as f:
                    lines = f.readlines()[-1000:]

                # Parse telegram_message_sent events
                for line in lines:
                    if "telegram_message_sent" in line or "telegram_rate_limited" in line:
                        try:
                            # Try to parse as JSON first (structlog format)
                            log_entry = json.loads(line.strip())

                            # Extract timestamp from ISO format
                            timestamp_str = log_entry.get("timestamp", "")
                            if timestamp_str:
                                # Convert ISO format to datetime string: 2025-10-26T19:31:59.193325Z -> 2025-10-26 19:31:59
                                datetime_str = timestamp_str.replace("T", " ").split(".")[0]
                            else:
                                datetime_str = ""

                            # Determine status
                            event = log_entry.get("event", "")
                            if event == "telegram_message_sent":
                                status = "sent"
                            elif event == "telegram_rate_limited":
                                status = "rate_limited"
                            else:
                                status = "unknown"

                            # Get message text
                            message_text = log_entry.get("message", "Message details not available")

                            # Get priority
                            priority = log_entry.get("priority", False)

                        except json.JSONDecodeError:
                            # Fallback to regex parsing for non-JSON logs
                            timestamp_match = re.search(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})', line)
                            if not timestamp_match:
                                continue
                            datetime_str = timestamp_match.group(1)

                            # Determine status
                            if "telegram_message_sent" in line:
                                status = "sent"
                            elif "telegram_rate_limited" in line:
                                status = "rate_limited"
                            else:
                                status = "unknown"

                            # Extract priority
                            priority = "priority=True" in line or 'priority": true' in line

                            # Extract message text from log line
                            message_text = "Message details not available"
                            message_match = re.search(r"message=(['\"])(.+?)\1", line)
                            if not message_match:
                                message_match = re.search(r'"message":\s*"([^"]+)"', line)
                            if message_match:
                                message_text = message_match.group(1 if message_match.lastindex == 1 else 2)

                        # Determine message type from content
                        msg_type = "info"
                        if "TRADE EXECUTED" in message_text or "TRADE SIGNAL" in message_text:
                            msg_type = "trade"
                        elif "POSITION CLOSED" in message_text:
                            msg_type = "position"
                        elif "ERROR" in message_text or "Failed" in message_text:
                            msg_type = "error"
                        elif "Screening" in message_text:
                            msg_type = "screening"

                        # Create message entry
                        messages.append({
                            "datetime": datetime_str,
                            "status": status,
                            "priority": priority,
                            "type": msg_type,
                            "text": message_text,
                        })

                # Keep only last N messages
                messages = messages[-limit:]

        except Exception as e:
            logger.error("telegram_messages_fetch_failed", error=str(e))

        return {
            "messages": list(reversed(messages)),  # Newest first
            "count": len(messages),
            "timestamp": time.time(),
        }

    @app.get("/multi-llm/agent-logic/{instance_name}")
    async def multi_llm_agent_logic(instance_name: str) -> dict:
        """
        Get the agent's decision-making logic, prompts, and current strategy for a specific LLM instance.
        """
        if not app.state.settings.multi_llm.enabled:
            raise HTTPException(status_code=400, detail="Multi-LLM mode not enabled")

        # Find the instance config
        instance_config = None
        for inst in app.state.settings.multi_llm.instances:
            if inst.name == instance_name:
                instance_config = inst
                break

        if not instance_config:
            raise HTTPException(status_code=404, detail=f"Instance {instance_name} not found")

        # Import prompts
        from orchestrator.prompts import SCREEN_PROMPT, ANALYZE_PROMPT, DECIDE_PROMPT

        # Get current positions for context
        try:
            from router.execution_router import ExecutionRouter
            from ai_trading.constants import Venue

            temp_settings = app.state.settings.model_copy(deep=True)
            temp_settings.aster.api_key = instance_config.aster_api_key
            temp_settings.aster.api_secret = instance_config.aster_api_secret
            temp_settings.aster.account_id = instance_config.aster_account_id

            router = ExecutionRouter(temp_settings)
            positions_data = await router.get_positions(Venue.ASTER)
            open_positions = [
                {
                    "symbol": pos.symbol,
                    "side": pos.side.value,
                    "size": pos.size,
                    "entry_price": pos.entry_price,
                    "current_price": pos.current_price,
                    "unrealized_pnl": pos.unrealized_pnl,
                    "leverage": pos.leverage,
                }
                for pos in positions_data
            ]
        except Exception as e:
            logger.error("failed_to_fetch_positions", instance=instance_name, error=str(e))
            open_positions = []

        # Get configuration details
        screening_config = {
            "min_confidence": app.state.settings.prompts.min_confidence_to_trade,
            "atr_min_pct": app.state.settings.screening.atr_pct_min,
            "volume_min_usd": app.state.settings.screening.min_volume_usd,
            "funding_range": [
                app.state.settings.screening.funding_screen_min,
                app.state.settings.screening.funding_screen_max,
            ],
        }

        risk_config = {
            "max_trade_risk_pct": app.state.settings.risk.max_trade_risk_pct,
            "max_leverage": app.state.settings.risk.leverage_cap,
            "max_open_positions": app.state.settings.risk.max_open_positions,
            "daily_drawdown_halt_pct": app.state.settings.risk.daily_drawdown_halt_pct,
        }

        return {
            "instance_name": instance_name,
            "model": instance_config.model,
            "provider": instance_config.provider,
            "prompts": {
                "screen": {
                    "name": SCREEN_PROMPT.name,
                    "description": "Screens and ranks trading candidates based on market data",
                    "template": SCREEN_PROMPT.template[:500] + "..." if len(SCREEN_PROMPT.template) > 500 else SCREEN_PROMPT.template,
                    "full_template": SCREEN_PROMPT.template,
                },
                "analyze": {
                    "name": ANALYZE_PROMPT.name,
                    "description": "Deep analysis of top candidates for trade setup confirmation",
                    "template": ANALYZE_PROMPT.template[:500] + "..." if len(ANALYZE_PROMPT.template) > 500 else ANALYZE_PROMPT.template,
                    "full_template": ANALYZE_PROMPT.template,
                },
                "decide": {
                    "name": DECIDE_PROMPT.name,
                    "description": "Final trade decision with entry, stop-loss, and take-profit levels",
                    "template": DECIDE_PROMPT.template[:500] + "..." if len(DECIDE_PROMPT.template) > 500 else DECIDE_PROMPT.template,
                    "full_template": DECIDE_PROMPT.template,
                },
            },
            "strategy": {
                "screening": screening_config,
                "risk_management": risk_config,
                "decision_flow": [
                    "1. SCREEN: Analyze all symbols, rank by confidence (min " + str(screening_config["min_confidence"]) + "%)",
                    "2. ANALYZE: Deep dive on top candidates, confirm setups",
                    "3. DECIDE: Calculate entry/exit levels, execute if criteria met",
                ],
            },
            "current_positions": open_positions,
            "position_count": len(open_positions),
            "timestamp": time.time(),
        }

    return app


def serve(settings: TradingSettings, port: int = 8000) -> None:
    configure_logging()
    logger.info("dashboard_start", port=port)

    data_service = DashboardDataService(settings)
    app = build_app(data_service, settings)

    static_dir = Path(__file__).resolve().parent.parent / "web"
    if static_dir.exists():
        app.mount("/dashboard", StaticFiles(directory=static_dir, html=True), name="dashboard")

    config = uvicorn.Config(app, host="0.0.0.0", port=port, reload=False)
    server = uvicorn.Server(config)

    loop = asyncio.get_event_loop()
    loop.run_until_complete(server.serve())
