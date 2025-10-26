# AI Trading Agent

This repository contains a production-grade, venue-aware trading agent that executes a **“Trade Rarely, Trade Right”** strategy across AsterDEX and Aster. The system is decomposed into services that can be deployed independently or orchestrated together under the shared `ai_trading` library.

## Architecture Overview
- `ai_trading/` – shared configuration, logging primitives, and domain utilities.
- `md/` – real-time market data ingest (WebSocket/REST) with Redis, ClickHouse, and Parquet persistence.
- `ta/` – technical analysis engine that computes the required feature set (EMA, RSI, VWAP, ATR, liquidity zones, etc.).
- `orchestrator/` – LLM planner that enforces JSON-only responses for the `SCREEN`, `ANALYZE`, and `DECIDE` pipelines and performs schema validation.
- `riskd/` – central risk engine implementing position sizing, leverage scaling, halts, and compliance with all capital constraints.
- `router/` – execution router that enforces price bands, maker-first flow, and venue specific throttles.
- `adapters/` – exchange-specific clients for Aster and AsterDEX.
- `backtester/` – event-driven, book-aware simulator with fee/funding modelling.
- `dashboard/` – FastAPI control plane with a Next.js-compatible frontend scaffold and Prometheus/Telegram integrations.
- `tests/` – unit and integration tests covering risk limits, schema validation, and indicator calculations.

## Getting Started

1. **Environment**
   ```bash
   conda activate AI_TRADE
   pip install -e .
   ```

2. **Configuration**
   - Copy `.env.example` to `.env` and edit keys (OpenRouter API key, Redis, ClickHouse, Telegram, venue credentials).
   - Use the double-underscore pattern when overriding nested settings, e.g. `VENUES__ENABLE_HYPERLIQUID=true`, `LLM__API_KEY=...`, `RISK__MAX_TRADE_RISK_PCT=1.5`. Lists should be provided as JSON (e.g. `SCREENING__SYMBOLS=["BTC","ETH","SOL"]`).
   - OpenRouter requires an API key plus optional `HTTP-Referer` / `X-Title` headers. Set `LLM__MODEL` to any model ID advertised on OpenRouter (e.g. `deepseek/deepseek-chat`, `qwen/qwen-2.5-14b-instruct`).
   - Environment variables are parsed via `pydantic-settings`; all knobs from the project brief are surfaceable.

3. **Verify Configuration**
   ```bash
   bot check llm          # validates OpenRouter credentials
   bot check hyperliquid  # optional: requires ENABLE_HYPERLIQUID=true
   bot check aster        # optional: requires ENABLE_ASTER=true
   bot check all          # runs every check
   ```
   Each command returns JSON with `ok` flags and diagnostic notes so you can confirm `.env` values before trading.

4. **CLI**
   The Typer-based CLI exposes operational workflows:
   ```bash
   bot screen --symbols BTC,ETH,SOL
   bot analyze --symbol BTC
   bot decide --symbol BTC
   bot run --paper
   bot run --live --venue aster
   bot collect-data --once
   bot collect-data --poll 60
   bot backtest --setup ema_cross_pullback --start 2024-10-01 --end 2025-10-01
   bot dashboard --serve
   bot risk --halt
   ```

5. **Services**
   - Launch `md` gateway and `ta` engine to populate Redis/ClickHouse.
   - Run the orchestrator to generate plans, which the risk engine validates before the router places orders.
   - The dashboard surfaces live metrics, halts, and notifier statuses.

6. **Backtesting & Replay**
   - Use the bundled notebook in `notebooks/replay.ipynb` to replay recorded feeds (Parquet).
   - `bot backtest` runs strategy simulations with book-aware execution and risk controls.

### Logs
- All structured logs stream to the terminal and rotate under `logs/app.log`.
- Errors (level ≥ ERROR) are duplicated to `logs/error.log` for faster debugging.
- Every CLI session also mirrors raw terminal output into `logs/terminal.log` so you can replay interactions or share transcripts.
- Use `tail -f logs/app.log` while running the bot to watch real-time output.

## Pre-flight Connectivity Checks
- `bot check llm` — verifies OpenRouter credentials by requesting a JSON heartbeat.
- `bot check hyerperliquid` — posts a `{"type":"meta"}` heartbeat to Aster's `/info` endpoint (requires `ENABLE_HYPERLIQUID=true`).
- `bot check aster` — calls `GET /fapi/v1/ping` on `ASTER__BASE_URL` (requires `ENABLE_ASTER=true`).
- `bot check all` — runs every check and returns a consolidated JSON report.

All checks return structured JSON with `ok` booleans and diagnostic detail. Run them after editing `.env` and before starting live services.

## Development Workflow
- Format/lint via `ruff` and `black` (optional extras in `pyproject.toml`).
- Run tests with `pytest`.
- For local telemetry, start Prometheus/Grafana via docker compose (to be added).

### Quick Test Suite
```bash
pytest -q
```
Key tests cover risk limit enforcement, schema validation, and indicator generation.

### Running The Bot
Paper mode keeps orders local while you validate loop behaviour:
```bash
bot run --paper
```
Switch to live mode only after all checks pass and venue credentials are confirmed:
```bash
bot run --live --venue aster
```

### Live Trading Runbook
Once you are satisfied with paper trading:
1. **Double-check config** – confirm `.env` has production keys, leverage caps you expect, and that `ENABLE_HYPERLIQUID` / `ENABLE_ASTER` reflect the venues you are funding.
2. **Heartbeats** – run `bot check all` immediately before going live to make sure venues and the LLM are still reachable.
3. **Start services**
   ```bash
   # Terminal 1 – market data + TA (if you run them as separate processes later)
   # python -m md.gateway &
   # python -m ta.engine &

   # Terminal 2 – trading loop (Aster example)
   bot run --live --venue aster
   
   # Terminal 3 – optional venue
   bot run --live --venue aster
   ```
   The bot enforces the 1.5% risk cap automatically, so depositing 350 USDT on Aster is supported—the engine sizes orders based on the configured risk budget.
4. **Monitoring** – keep `tail -f logs/app.log` open for structured events and `tail -f logs/error.log` for any critical errors.

### Dashboard & Monitoring
Spin up the FastAPI control plane to expose health checks, metrics, and future UI integrations:
```bash
bot dashboard --port 8000
```
- Default endpoints:
  - `GET http://localhost:8000/health` – service heartbeat.
  - `GET http://localhost:8000/metrics/summary` – aggregate capital snapshot.
  - `GET http://localhost:8000/metrics/open-positions` – venue-level open risk.
  - `GET http://localhost:8000/metrics/recent-trades` – latest fills.
  - Static UI: `http://localhost:8000/dashboard` renders a lightweight control room that consumes the above endpoints.
  - Prometheus metrics (TODO) will be exposed once exporters are wired.

The web dashboard lives in `dashboard/web/index.html`. Hook it up to real data sources by replacing the stub responses in `dashboard/api/main.py` with Redis/ClickHouse readers.

#### Live Venue Data
The dashboard service now queries Aster and Aster directly for balances, positions, and recent trades every 15 seconds. Candles and funding history are persisted locally via the new market-data collector:

1. Install venue SDK dependencies (only required if you enable that venue):
   ```bash
   pip install --no-build-isolation -e .
   pip install -e SDK/aster-python-sdk-master  # needed for Aster Info client
   pip install -e 'SDK/aster-python-sdk-master'

   ```
2. Ensure `.env` includes valid keys:
   - `HYPERLIQUID__ACCOUNT_ADDRESS` and `HYPERLIQUID__SECRET_KEY`
   - `ASTER__API_KEY` / `ASTER__API_SECRET`
3. Collect recent candles and funding rates (stored under `data/parquet/`):
   ```bash
   bot collect-data --once              # grab a single snapshot
   bot collect-data --poll 30           # continuous updates every 30 seconds
   bot collect-data --intervals 1m,15m  # customise intervals
   ```
4. Start the trading bot so fills and risk state are kept current.
5. Launch the dashboard and open `http://localhost:8000/dashboard` for a live overview.

The service aggregates account value, withdrawable balance, open positions, and 24h realized/unrealized PnL across all enabled venues. When venue APIs are unreachable, metrics gracefully fall back to zero and warnings are emitted in `logs/error.log`.

When running live, keep the dashboard and a terminal tail by your side. If you need to halt trading immediately:
```bash
bot risk halt
```
and resume with `bot risk resume` when ready.

## Roadmap
- Wire Prometheus exporters straight into the dashboard API.
- Extend replay tooling with scenario tagging for major news events.
- Add cross-venue arb monitor for optional secondary strategies.

The repository is structured to remain deterministic, observable, and rigorously risk-managed while still leaving space for future research iterations.


tail -f logs/multi-llm.log