"""Telegram notifications for multi-LLM trading system."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx

from ai_trading.config import TradingSettings
from ai_trading.logging import get_logger

logger = get_logger("notifications")


def escape_markdown(text: str) -> str:
    """
    Escape special characters for Telegram MarkdownV2.

    Special characters that need escaping: _  [ ] ( ) ~ ` > # + - = | { } . !
    """
    # Characters that need to be escaped in MarkdownV2
    escape_chars = r'_[]()~`>#+=|{}.!-'

    # Escape each special character with a backslash
    for char in escape_chars:
        text = text.replace(char, f'\\{char}')

    return text


class TelegramNotifier:
    """Send Telegram notifications for multi-LLM trading events with rate limiting."""

    def __init__(self, settings: TradingSettings):
        self._settings = settings
        self._bot_token = settings.notifications.telegram_bot_token
        self._chat_id = settings.notifications.telegram_chat_id
        self._base_url = f"https://api.telegram.org/bot{self._bot_token}"
        self._enabled = bool(self._bot_token and self._chat_id)

        # Rate limiting: track last message time
        self._last_message_time = 0.0
        self._min_interval_seconds = 60.0  # Send at most 1 message per minute

        # Buffer for batching messages
        self._message_buffer: List[str] = []
        self._last_flush_time = 0.0

        # Message history for dashboard (keep last 50 messages)
        self._message_history: List[Dict[str, Any]] = []
        self._max_history = 50

        if not self._enabled:
            logger.warning("telegram_disabled", reason="Missing bot token or chat ID")

    async def send_message(self, text: str, parse_mode: Optional[str] = None, priority: bool = False) -> bool:
        """
        Send a message to Telegram with rate limiting.

        Args:
            text: Message text to send
            parse_mode: Optional parse mode ("Markdown", "HTML", or None for plain text)
            priority: If True, send immediately. If False, respect rate limits.
        """
        if not self._enabled:
            return False

        # Check rate limiting for non-priority messages
        if not priority:
            current_time = time.time()
            time_since_last = current_time - self._last_message_time

            if time_since_last < self._min_interval_seconds:
                # Rate limited - skip this message
                self._add_to_history(text, "rate_limited", priority, current_time)
                logger.info("telegram_rate_limited", seconds_until_next=self._min_interval_seconds - time_since_last, message=text)
                return False

        try:
            # Telegram has a 4096 character limit per message
            # Truncate if too long
            if len(text) > 4000:
                text = text[:3900] + "\n\n... (message truncated)"

            # Build request payload
            payload = {
                "chat_id": self._chat_id,
                "text": text,
                "disable_web_page_preview": True,
            }

            # Only add parse_mode if specified (None = plain text)
            if parse_mode:
                payload["parse_mode"] = parse_mode

            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{self._base_url}/sendMessage",
                    json=payload,
                )
                response.raise_for_status()

                # Update last message time
                current_time = time.time()
                self._last_message_time = current_time

                # Add to message history for dashboard
                self._add_to_history(text, "sent", priority, current_time)

                # Log with full message content for dashboard parsing
                logger.info("telegram_message_sent", length=len(text), priority=priority, message=text)
                return True
        except httpx.HTTPStatusError as exc:
            # Log the actual error response for debugging
            logger.error(
                "telegram_send_failed",
                error=str(exc),
                status_code=exc.response.status_code,
                response_text=exc.response.text[:200] if exc.response.text else "",
            )
            return False
        except Exception as exc:
            logger.error("telegram_send_failed", error=str(exc))
            return False

    def _add_to_history(self, text: str, status: str, priority: bool, timestamp: float) -> None:
        """Add a message to the history buffer for dashboard display."""
        # Determine message type from content
        msg_type = "info"
        if "TRADE EXECUTED" in text or "TRADE SIGNAL" in text:
            msg_type = "trade"
        elif "POSITION CLOSED" in text:
            msg_type = "position"
        elif "ERROR" in text or "Failed" in text:
            msg_type = "error"
        elif "Screening Results" in text:
            msg_type = "screening"
        elif "Analysis" in text:
            msg_type = "analysis"

        message_entry = {
            "timestamp": timestamp,
            "datetime": datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S"),
            "text": text[:200],  # First 200 chars for preview
            "full_text": text,
            "status": status,  # "sent", "rate_limited", "failed"
            "priority": priority,
            "type": msg_type,
        }

        self._message_history.append(message_entry)

        # Keep only last N messages
        if len(self._message_history) > self._max_history:
            self._message_history = self._message_history[-self._max_history:]

    def get_message_history(self) -> List[Dict[str, Any]]:
        """Get the message history for dashboard display."""
        # Return in reverse chronological order (newest first)
        return list(reversed(self._message_history))

    async def notify_cycle_start(self, llm_name: str, cycle_number: int) -> None:
        """Notify when a trading cycle starts (rate-limited, low priority)."""
        text = f"🔄 {llm_name} - Cycle #{cycle_number}\n\n"
        text += f"Starting market analysis...\n"
        text += f"⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        # Low priority - will be rate limited to 1 msg/min
        await self.send_message(text, priority=False)

    async def notify_screen_results(
        self,
        llm_name: str,
        universe: List[Dict[str, Any]],
        total_symbols: int,
    ) -> None:
        """Notify screening results (rate-limited, low priority)."""
        if not universe:
            return

        # Sort by confidence descending
        sorted_universe = sorted(universe, key=lambda x: x.get("confidence", 0), reverse=True)
        top_3 = sorted_universe[:3]

        text = f"🔍 {llm_name} - Screening Results\n\n"
        text += f"Analyzed: {total_symbols} symbols\n"
        text += f"Candidates: {len(universe)}\n\n"

        text += "Top 3 Opportunities:\n"
        for i, symbol_data in enumerate(top_3, 1):
            symbol = symbol_data.get("symbol", "?")
            confidence = symbol_data.get("confidence", 0)
            price = symbol_data.get("price", 0)
            trend = symbol_data.get("trend_strength", "neutral")

            emoji = "🟢" if confidence >= 70 else "🟡" if confidence >= 50 else "⚪"
            text += f"{emoji} {i}. {symbol} - {confidence}% confidence\n"
            text += f"   Price: ${price:,.2f} | Trend: {trend}\n"

            # Add first reason if available
            reasons = symbol_data.get("reasons", [])
            if reasons:
                text += f"   • {reasons[0][:80]}...\n"
            text += "\n"

        # Low priority - will be rate limited to 1 msg/min
        await self.send_message(text, priority=False)

    async def notify_analyze_results(
        self,
        llm_name: str,
        symbol: str,
        analysis: Dict[str, Any],
    ) -> None:
        """Notify detailed analysis results."""
        composite = analysis.get("composite", {})
        direction = composite.get("direction", "FLAT")
        confidence = composite.get("confidence", 0)
        reasons = composite.get("reasons", [])

        # Determine emoji based on direction and confidence
        if direction == "FLAT" or confidence < 50:
            emoji = "⚪"
            color = "No Action"
        elif confidence >= 75:
            emoji = "🟢" if direction == "LONG" else "🔴"
            color = "HIGH"
        else:
            emoji = "🟡"
            color = "MEDIUM"

        text = f"{emoji} {llm_name} - Analysis: {symbol}\n\n"
        text += f"Direction: {direction}\n"
        text += f"Confidence: {confidence}% ({color})\n\n"

        # Show setup results
        setups = analysis.get("setups", {})
        valid_setups = [
            name for name, setup in setups.items() if setup.get("valid", False)
        ]

        if valid_setups:
            text += f"Valid Setups:\n"
            for setup_name in valid_setups:
                setup = setups[setup_name]
                setup_confidence = setup.get("confidence", 0)
                text += f"✓ {setup_name.replace('_', ' ').title()}: {setup_confidence}%\n"
            text += "\n"

        # Add top reasons
        if reasons:
            text += "Key Reasons:\n"
            for reason in reasons[:3]:
                text += f"• {reason[:100]}\n"

        await self.send_message(text, priority=False)

    async def notify_trade_decision(
        self,
        llm_name: str,
        symbol: str,
        decision: Dict[str, Any],
        account_balance: float,
    ) -> None:
        """Notify when a trade decision is made."""
        execute = decision.get("execute", False)
        action = decision.get("action", "FLAT")
        confidence = decision.get("confidence", 0)
        position_size = decision.get("position_size_usd", 0)
        leverage = decision.get("leverage", 1)
        entry = decision.get("entry", {})
        stop_loss = decision.get("stop_loss", 0)
        take_profit = decision.get("take_profit", [])

        if not execute or action == "FLAT":
            # Skip notification for no-action decisions
            return

        emoji = "🚀" if action == "LONG" else "📉"

        text = f"{emoji} {llm_name} - TRADE SIGNAL\n\n"
        text += f"Symbol: {symbol}\n"
        text += f"Action: {action}\n"
        text += f"Confidence: {confidence}%\n"
        text += f"Account Balance: ${account_balance:,.2f}\n\n"

        text += f"Position Details:\n"
        text += f"• Size: ${position_size:,.2f}\n"
        text += f"• Leverage: {leverage}x\n"

        # Entry details
        entry_type = entry.get("type", "market")
        if entry_type == "limit":
            entry_price = entry.get("price_or_rule", 0)
            text += f"• Entry: Limit @ ${entry_price:,.2f}\n"
        else:
            text += f"• Entry: Market\n"

        text += f"• Stop Loss: ${stop_loss:,.2f}\n"

        if take_profit:
            tp_str = ", ".join([f"${tp:,.2f}" for tp in take_profit])
            text += f"• Take Profit: {tp_str}\n"

        # Risk/reward
        risk_reward = decision.get("risk_reward", 0)
        text += f"• Risk/Reward: {risk_reward:.2f}\n\n"

        # Reasoning
        reasoning = decision.get("reasoning", "")
        if reasoning:
            text += f"Reasoning:\n{reasoning[:200]}\n\n"

        text += f"⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        # HIGH PRIORITY - trade signals always sent immediately
        await self.send_message(text, priority=True)

    async def notify_trade_executed(
        self,
        llm_name: str,
        symbol: str,
        side: str,
        size: float,
        price: float,
        leverage: int,
        order_id: str,
    ) -> None:
        """Notify when a trade is executed (HIGH PRIORITY - always sent)."""
        emoji = "✅"

        text = f"{emoji} {llm_name} - TRADE EXECUTED\n\n"
        text += f"Symbol: {symbol}\n"
        text += f"Side: {side}\n"
        text += f"Size: {size:.4f}\n"
        text += f"Price: ${price:,.2f}\n"
        text += f"Leverage: {leverage}x\n"
        text += f"Order ID: {order_id}\n\n"
        text += f"⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        # HIGH PRIORITY - trade executions always sent immediately
        await self.send_message(text, priority=True)

    async def notify_position_closed(
        self,
        llm_name: str,
        symbol: str,
        pnl_usd: float,
        roi_pct: float,
        reason: str,
    ) -> None:
        """Notify when a position is closed (HIGH PRIORITY - always sent)."""
        emoji = "💰" if pnl_usd > 0 else "📉"

        text = f"{emoji} {llm_name} - POSITION CLOSED\n\n"
        text += f"Symbol: {symbol}\n"
        text += f"P&L: ${pnl_usd:,.2f}\n"
        text += f"ROI: {roi_pct:.2f}%\n"
        text += f"Reason: {reason}\n\n"
        text += f"⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        # HIGH PRIORITY - position closures always sent immediately
        await self.send_message(text, priority=True)

    async def notify_account_summary(
        self,
        llm_name: str,
        account_id: str,
        equity: float,
        starting_equity: float,
        total_pnl: float,
        roi_pct: float,
        total_trades: int,
        win_rate: float,
    ) -> None:
        """Send account summary notification."""
        pnl_emoji = "📈" if total_pnl >= 0 else "📉"

        text = f"💼 {llm_name} - Account Summary\n\n"
        text += f"Account: {account_id}\n\n"
        text += f"Current Equity: ${equity:,.2f}\n"
        text += f"Starting Equity: ${starting_equity:,.2f}\n"
        text += f"{pnl_emoji} Total P&L: ${total_pnl:,.2f}\n"
        text += f"ROI: {roi_pct:.2f}%\n\n"
        text += f"Total Trades: {total_trades}\n"
        text += f"Win Rate: {win_rate:.1f}%\n\n"
        text += f"⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        await self.send_message(text, priority=False)

    async def notify_multi_llm_comparison(
        self,
        instances: List[Dict[str, Any]],
        combined: Dict[str, Any],
    ) -> None:
        """Send multi-LLM performance comparison."""
        text = f"📊 Multi-LLM Performance Report\n\n"

        # Combined stats
        total_equity = combined.get("total_equity", 0)
        total_pnl = combined.get("total_pnl_usd", 0)
        combined_roi = combined.get("combined_roi_pct", 0)
        total_trades = combined.get("total_trades", 0)

        pnl_emoji = "📈" if total_pnl >= 0 else "📉"

        text += f"Combined Performance:\n"
        text += f"Total Equity: ${total_equity:,.2f}\n"
        text += f"{pnl_emoji} Total P&L: ${total_pnl:,.2f}\n"
        text += f"ROI: {combined_roi:.2f}%\n"
        text += f"Total Trades: {total_trades}\n\n"

        # Individual instances
        text += f"Individual LLMs:\n\n"
        for instance in instances:
            name = instance.get("name", "?")
            model = instance.get("model", "?").split("/")[-1]  # Short model name
            equity = instance.get("current_equity", 0)
            pnl = instance.get("total_pnl_usd", 0)
            roi = instance.get("roi_pct", 0)
            trades = instance.get("total_trades", 0)
            win_rate = instance.get("win_rate", 0)

            emoji = "📈" if pnl >= 0 else "📉"

            text += f"{name} ({model})\n"
            text += f"Equity: ${equity:,.2f} | {emoji} P&L: ${pnl:,.2f}\n"
            text += f"ROI: {roi:.2f}% | Trades: {trades} | Win: {win_rate:.0f}%\n\n"

        text += f"⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        await self.send_message(text, priority=False)

    async def notify_error(
        self,
        llm_name: str,
        error_type: str,
        error_message: str,
        context: Optional[str] = None,
    ) -> None:
        """Notify when an error occurs."""
        text = f"⚠️ {llm_name} - ERROR\n\n"
        text += f"Type: {error_type}\n"
        text += f"Message: {error_message[:200]}\n"

        if context:
            text += f"Context: {context[:100]}\n"

        text += f"\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        await self.send_message(text, priority=False)


def run_async(coro):
    """Helper to run async coroutines synchronously."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    return loop.run_until_complete(coro)
