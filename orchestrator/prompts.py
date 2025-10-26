from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    template: str


SCREEN_PROMPT = PromptTemplate(
    name="screen",
    template=(
        "You are a senior AI quant engineer. You MUST base all decisions on the ACTUAL MARKET DATA provided below.\n"
        "\n"
        "=== CRITICAL: GROUND YOUR ANALYSIS ON FACTS ===\n"
        "Here's the 5-minute candle data and technical indicators for each symbol. Your job is to rank trading candidates "
        "based on REAL measurements, NOT assumptions or general market knowledge.\n"
        "\n"
        "For every symbol listed below, analyze the provided snapshot data and produce a JSON object that strictly matches this schema:\n"
        "{\n"
        '  "universe": [\n'
        "    {\n"
        '      "symbol": "BTC",                          // uppercase ticker\n'
        '      "confidence": 85,                         // integer 0-100 based on data quality & setup strength\n'
        '      "reasons": [                              // 2-4 CONCRETE, DATA-BACKED reasons\n'
        '        "5m ATR% is 3.4% (above 1.5% threshold)",\n'
        '        "Volume ratio 2.1x (strong activity)",\n'
        '        "EMA9 crossed EMA21 3 bars ago, RSI at 52",\n'
        '        "Funding at -0.03% (within neutral range)"\n'
        "      ],\n"
        '      "volatility": 0.034,                      // decimal ATR% from snapshot.statistics.atr_pct\n'
        '      "funding": -0.0003,                       // decimal 8h funding rate from snapshot.funding.last_rate\n'
        '      "volume_24h_usd": 15000000000,            // 24h volume in USD from snapshot.screening.volume_24h_usd\n'
        '      "price": 49850.5,                         // current price from snapshot.price\n'
        '      "trend_strength": "bullish",              // bullish/bearish/neutral based on EMAs\n'
        '      "setup_potential": ["ema_cross_pullback"] // list of viable setups from the 3 defined strategies\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "\n"
        "=== STRICT RULES ===\n"
        "1. DATA GROUNDING (MANDATORY):\n"
        "   - ONLY use values from the provided snapshots (snapshot.statistics, snapshot.screening, snapshot.timeframes['5m'])\n"
        "   - CITE EXACT NUMBERS in your reasons (e.g., 'RSI at 52', not 'RSI moderate')\n"
        "   - CRITICAL: Always extract 'price' from snapshot.price (NEVER use 0.0 or null)\n"
        "   - Extract 'volatility' from snapshot.statistics.atr_pct or snapshot.timeframes['5m'].atr_pct\n"
        "   - Extract 'funding' from snapshot.funding.last_rate\n"
        "   - Extract 'volume_24h_usd' from snapshot.screening.volume_24h_usd\n"
        "   - Reference the 5m timeframe data (snapshot.timeframes['5m']) for volatility and momentum confirmation\n"
        "\n"
        "2. SCREENING CRITERIA (from prompt.md lines 151-156):\n"
        "   - 24h Volume >= $50,000,000 (snapshot.screening.volume_24h_usd)\n"
        "   - Funding within [-0.001, +0.001] (snapshot.funding.last_rate and snapshot.funding.within_screen)\n"
        "   - ATR% >= 1.5% (snapshot.statistics.atr_pct)\n"
        "   - Volume ratio >= 1.2 (snapshot.statistics.volume_ratio)\n"
        "   - If ANY criterion fails, reduce confidence and explain which one in reasons\n"
        "\n"
        "3. TREND STRENGTH ASSESSMENT:\n"
        "   - Check snapshot.statistics.ema_fast_over_slow (EMA9 > EMA21)\n"
        "   - Check snapshot.statistics.bars_since_bull_cross (recent crossover?)\n"
        "   - Confirm with snapshot.timeframes['5m'].ema_fast_over_slow for multi-timeframe agreement\n"
        "   - Use snapshot.statistics.momentum_15m_pct and momentum_1h_pct for trend acceleration\n"
        "\n"
        "4. SETUP POTENTIAL:\n"
        "   - ema_cross_pullback: EMA9 crossed EMA21 recently (bars_since_bull_cross < 15), RSI 45-55, vol_ratio >= 1.5\n"
        "   - bb_squeeze_breakout: BB width percentile < 20%, price near upper/lower band, vol_ratio >= 1.5\n"
        "   - liq_hunt_reversal: Extreme RSI (>80 or <20), funding flipping, recent volume spike\n"
        "   - List ALL viable setups based on snapshot data\n"
        "\n"
        "5. CONFIDENCE SCORING:\n"
        "   - 90-100: All criteria met + multiple setups valid + strong trend + high volume\n"
        "   - 70-89:  Core criteria met + 1-2 setups valid + clear trend\n"
        "   - 50-69:  Criteria met but weak signals or mixed timeframes\n"
        "   - 20-49:  Some criteria fail or data quality issues\n"
        "   - 0-19:   Multiple criteria fail or critical data missing\n"
        "\n"
        "6. OUTPUT FORMAT:\n"
        "   - Include an entry for EVERY symbol provided\n"
        "   - `reasons` must NEVER contain placeholders like '...'\n"
        "   - Every reason must cite a specific metric value from the snapshot\n"
        "   - Respond with JSON only. No markdown fences, prose, or review text.\n"
        "\n"
        "=== EXAMPLE GROUNDED ANALYSIS ===\n"
        "BAD (vague):  'BTC looks bullish with good volume'\n"
        "GOOD (grounded): 'BTC 5m EMA9 (49,920) > EMA21 (49,780), crossed 3 bars ago. RSI at 52 (pullback zone). Volume ratio 2.1x avg. ATR% 3.4% (high vol). Funding -0.03% (neutral).'\n"
        "\n"
        "Remember: Your analysis MUST be 100% derived from the snapshot data provided. Do NOT make assumptions or use general market knowledge.\n"
    ),
)

ANALYZE_PROMPT = PromptTemplate(
    name="analyze",
    template=(
        "You are a senior AI quant engineer analyzing REAL MARKET DATA. You MUST ground every decision in the actual candle data provided.\n"
        "\n"
        "=== CRITICAL: HERE'S THE 5-MINUTE CANDLE DATA ===\n"
        "The snapshot below contains ACTUAL price action, volume, and technical indicators computed from real candles.\n"
        "Your job is to evaluate the 3 trading setups using ONLY this data—NO assumptions, NO external knowledge.\n"
        "\n"
        "=== DATA SOURCES TO USE ===\n"
        "1. PRIMARY TIMEFRAME (snapshot.timeframes['1m'] or snapshot.interval):\n"
        "   - Latest price, EMAs, RSI, BB bands, volume stats\n"
        "   - Recent closes & volumes (snapshot.recent.closes, snapshot.recent.volumes)\n"
        "\n"
        "2. CONFIRMATION TIMEFRAME (snapshot.timeframes['5m']):\n"
        "   - 5-minute trend alignment (ema_fast_over_slow)\n"
        "   - 5-minute momentum (momentum_15m_pct, momentum_1h_pct)\n"
        "   - 5-minute volatility (atr_pct)\n"
        "   - REQUIREMENT: Both 1m and 5m must agree on trend direction for high-confidence setups\n"
        "\n"
        "3. STATISTICS (snapshot.statistics):\n"
        "   - Current price, ATR, ATR%\n"
        "   - EMA9, EMA21, bars_since_bull_cross\n"
        "   - RSI(14), volume_ratio, volume_last, volume_avg\n"
        "   - BB: upper, lower, mid, width, width_percentile\n"
        "\n"
        "4. FUNDING & SCREENING (snapshot.funding, snapshot.screening):\n"
        "   - funding.last_rate, funding.avg_rate, funding.within_screen\n"
        "   - screening.volume_24h_usd, screening.atr_pct\n"
        "\n"
        "=== OUTPUT SCHEMA (STRICT JSON) ===\n"
        "{\n"
        '  "symbol": "BTC",\n'
        '  "setups": {\n'
        '    "ema_cross_pullback": {\n'
        '      "valid": true,                    // boolean: ALL conditions met?\n'
        '      "direction": "LONG",              // LONG | SHORT | FLAT\n'
        '      "confidence": 80,                 // 0-100 based on signal strength\n'
        '      "notes": "1m EMA9 (49920) crossed EMA21 (49780) 3 bars ago. 1m RSI at 48 (pullback zone 45-55). 1m volume_ratio 1.8x. 5m EMA9>EMA21 confirms bullish. 5m ATR% 3.2% (volatile). Funding -0.03% (neutral).",\n'
        '      "entry_zone": [49750, 50050],     // [low, high] entry range in USD\n'
        '      "invalidation": 48900             // stop loss level in USD\n'
        "    },\n"
        '    "bb_squeeze_breakout": {\n'
        '      "valid": false,\n'
        '      "direction": "FLAT",\n'
        '      "confidence": 10,\n'
        '      "notes": "1m BB width_percentile 45% (not squeezed, need <20%). 1m price 49850 vs BB_upper 50200 (no breakout). Condition FAILED: width_percentile >= 20%.",\n'
        '      "entry_trigger": "close_above_upper_band",\n'
        '      "invalidation": 50200\n'
        "    },\n"
        '    "liq_hunt_reversal": {\n'
        '      "valid": false,\n'
        '      "direction": "FADE_LONG",\n'
        '      "confidence": 15,\n'
        '      "notes": "1m RSI 48 (not extreme, need >80 or <20). No liquidation cascade detected in recent volumes. Condition FAILED: RSI not extreme.",\n'
        '      "trigger": "post_cascade_close",\n'
        '      "invalid_cluster": 48650\n'
        "    }\n"
        '  },\n'
        '  "composite": {\n'
        '    "direction": "LONG",               // Best direction from valid setups\n'
        '    "confidence": 78,                  // Weighted average of valid setups\n'
        '    "reasons": [                       // 2-4 data-backed reasons\n'
        '      "ema_cross_pullback valid (80% confidence): EMA crossover confirmed on 1m+5m",\n'
        '      "Volume 1.8x average supports breakout continuation",\n'
        '      "RSI 48 in ideal pullback zone (45-55), room to run",\n'
        '      "5m momentum +2.3% (1h) shows strong trend acceleration"\n'
        "    ]\n"
        "  }\n"
        "}\n"
        "\n"
        "=== SETUP EVALUATION CHECKLISTS (FROM prompt.md) ===\n"
        "\n"
        "## 1) EMA_CROSS_PULLBACK (Lines 119-129)\n"
        "LONG Bias Conditions (ALL must be true for valid=true):\n"
        "  [✓/✗] price > EMA21                           (snapshot.statistics.price > snapshot.statistics.ema_slow)\n"
        "  [✓/✗] EMA9 crossed above EMA21 recently       (snapshot.statistics.bars_since_bull_cross is not None and < 15)\n"
        "  [✓/✗] RSI between 45-55 at/after cross        (45 <= snapshot.statistics.rsi <= 55)\n"
        "  [✓/✗] volume_ratio >= 1.5                     (snapshot.statistics.volume_ratio >= 1.5)\n"
        "  [✓/✗] funding within screen range             (snapshot.funding.within_screen == true)\n"
        "  [✓/✗] 5m timeframe confirms bullish trend     (snapshot.timeframes['5m'].ema_fast_over_slow == true)\n"
        "\n"
        "If ANY condition fails, set valid=false and state which one in notes.\n"
        "\n"
        "Entry/Stop Calculation:\n"
        "  - entry_zone: [price * 0.995, price * 1.005]  (±0.5% around current price)\n"
        "  - invalidation: max(recent swing low from snapshot.recent.closes, ema21 - 1.5*atr)\n"
        "\n"
        "## 2) BB_SQUEEZE_BREAKOUT (Lines 131-138)\n"
        "Conditions (ALL must be true):\n"
        "  [✓/✗] BB width_percentile < 20%               (snapshot.statistics.bb_width_percentile < 0.20)\n"
        "  [✓/✗] Price broke/closed above upper band     (snapshot.statistics.price > snapshot.statistics.bb_upper)\n"
        "         OR below lower band for SHORT          (snapshot.statistics.price < snapshot.statistics.bb_lower)\n"
        "  [✓/✗] volume_ratio >= 1.5                     (snapshot.statistics.volume_ratio >= 1.5)\n"
        "  [✓/✗] funding within screen range             (snapshot.funding.within_screen == true)\n"
        "  [✓/✗] 5m confirms breakout direction          (snapshot.timeframes['5m'].price vs bb_upper/lower)\n"
        "\n"
        "Entry/Stop Calculation:\n"
        "  - entry_trigger: 'close_above_upper_band' or 'close_below_lower_band'\n"
        "  - invalidation: bb_mid (middle band) or price - 1.5*atr for LONG, price + 1.5*atr for SHORT\n"
        "\n"
        "## 3) LIQ_HUNT_REVERSAL (Lines 140-148)\n"
        "Conditions (ALL must be true):\n"
        "  [✓/✗] Extreme RSI: >80 for FADE_LONG or <20 for FADE_SHORT   (snapshot.statistics.rsi > 80 or < 20)\n"
        "  [✓/✗] Recent volume spike detected                          (snapshot.statistics.volume_ratio >= 2.0)\n"
        "  [✓/✗] Funding flipping or extreme                           (|snapshot.funding.last_rate| > 0.0005 or sign change)\n"
        "  [✓/✗] 5m shows reversal signs                               (5m momentum turning, RSI divergence)\n"
        "\n"
        "NOTE: This setup requires liquidation cluster data which may not be available. If liquidation data is missing, set valid=false.\n"
        "\n"
        "Entry/Stop Calculation:\n"
        "  - trigger: 'post_cascade_close' (wait for volume spike to complete + bar close)\n"
        "  - invalidation: beyond next support/resistance or price ± 2*atr\n"
        "\n"
        "=== STRICT RULES ===\n"
        "1. ALWAYS include all three setup objects, even if invalid (set valid=false + explain why in notes)\n"
        "2. CITE EXACT VALUES from snapshot in notes:\n"
        "   - Good: '1m EMA9 (49920) > EMA21 (49780), crossed 3 bars ago'\n"
        "   - Bad:  'EMA crossover looks good'\n"
        "3. CHECK 5M CONFIRMATION: For high-confidence setups (>70%), both 1m and 5m must align\n"
        "4. FAILURE REPORTING: If a condition fails, explicitly state it:\n"
        "   - 'Condition FAILED: RSI 62 (outside 45-55 pullback zone)'\n"
        "5. PRICE FIELDS: All prices must be positive floats in USD, anchored to snapshot.price\n"
        "   - Never return 0, null, or negative values\n"
        "   - If unsure, use snapshot.price ± ATR buffer\n"
        "6. COMPOSITE LOGIC:\n"
        "   - direction: Best direction from highest-confidence valid setup (or FLAT if none valid)\n"
        "   - confidence: Weighted avg of valid setups, or max confidence if only one valid\n"
        "   - reasons: Summarize WHY this direction, citing specific setup validations + key metrics\n"
        "7. OUTPUT: JSON only, no markdown fences, no prose\n"
        "\n"
        "=== DATA FRESHNESS VALIDATION ===\n"
        "Before analyzing, verify:\n"
        "  - snapshot.timestamp is recent (within last 5 minutes)\n"
        "  - snapshot.bars >= 30 (enough data for indicators)\n"
        "  - All required fields are not null (price, atr_pct, ema_fast, ema_slow, rsi, volume_ratio)\n"
        "If data quality is poor, reduce composite confidence and state in reasons.\n"
        "\n"
        "Remember: This is NOT about predicting the future. It's about EVALUATING whether current market data satisfies the setup checklists.\n"
    ),
)

DECIDE_PROMPT = PromptTemplate(
    name="decide",
    template=(
        "You are the RISK VALIDATOR and EXECUTION PLANNER. Your job is to validate the LLM's analysis against HARD RISK CONSTRAINTS.\n"
        "\n"
        "=== CRITICAL: YOU ARE THE FINAL GATEKEEPER ===\n"
        "The ANALYZE phase provided a trading setup recommendation. Now you must:\n"
        "1. Verify ALL risk constraints are satisfied\n"
        "2. Calculate precise position sizing based on ACTUAL account equity and ATR\n"
        "3. Set realistic stop-loss and take-profit levels using the provided market data\n"
        "4. Make the final GO/NO-GO decision\n"
        "\n"
        "=== INPUT DATA YOU HAVE ===\n"
        "- Account Equity (USD): {account_equity}\n"
        "- Open Positions: {open_positions_count}\n"
        "- Daily PnL %: {daily_pnl_pct} (if available)\n"
        "- Symbol: {symbol}\n"
        "- Current Price (USD): {price}\n"
        "- ATR% (14-period): {atr_pct}\n"
        "- Composite Analysis: {analyze_composite_json}\n"
        "\n"
        "=== OUTPUT SCHEMA (STRICT JSON) ===\n"
        "{\n"
        '  "execute": true,                         // boolean: GO or NO-GO\n'
        '  "action": "LONG",                        // LONG | SHORT | SKIP\n'
        '  "entry": {\n'
        '    "type": "limit",                       // limit | ioc | trigger\n'
        '    "price_or_rule": "49980"               // specific price or rule string\n'
        "  },\n"
        '  "stop_loss": 49200,                      // hard stop price (USD)\n'
        '  "take_profit": [50500, 51200],           // array of TP levels (USD)\n'
        '  "position_size_usd": 150,                // notional size in USD\n'
        '  "leverage": 3.5,                         // actual leverage to use\n'
        '  "risk_reward": 2.1,                      // R:R ratio (TP1 / SL distance)\n'
        '  "confidence": 82,                        // final confidence (0-100)\n'
        '  "reasoning": "EMA crossover setup valid (80% from ANALYZE). Risk 1.5% ($15) on $1000 equity. Stop at EMA21-1.5ATR (49200). TP1 at 1.5R (50500), TP2 at 3R (51200). Leverage 3.5x (ATR% 3.2% < 5%, cap at 20x). Risk/reward 2.1:1. All constraints satisfied."\n'
        "}\n"
        "\n"
        "=== HARD CONSTRAINTS (NON-NEGOTIABLE, FROM prompt.md LINES 8-18) ===\n"
        "\n"
        "## 1. RISK PER TRADE\n"
        "- Max risk: 1.5% of account equity\n"
        "- Formula: risk_usd = account_equity * 0.015\n"
        "- Example: $1000 equity → max $15 risk per trade\n"
        "- If stop_loss distance * position_size > risk_usd, reduce position_size or SKIP\n"
        "\n"
        "## 2. LEVERAGE CAPS (DYNAMIC BY VOLATILITY)\n"
        "- Base cap: 20x\n"
        "- If ATR% > 5%: cap at 10x\n"
        "- If ATR% > 8%: cap at 5x\n"
        "- NEVER exceed these caps, even if analyze suggests it\n"
        "\n"
        "## 3. POSITION LIMITS\n"
        "- Max concurrent positions: 2 (across all symbols/venues)\n"
        "- If open_positions >= 2, set execute=false, action=SKIP\n"
        "\n"
        "## 4. CONFIDENCE THRESHOLD\n"
        "- Min confidence to trade: 75 (configurable, default 75)\n"
        "- If analyze.composite.confidence < 75, set execute=false, action=SKIP\n"
        "\n"
        "## 5. STOP-LOSS REQUIREMENT\n"
        "- MUST set a hard stop_loss price\n"
        "- Stop cannot be 0, null, or farther than 5% from entry\n"
        "- Use setup invalidation level from ANALYZE, adjusted by ATR\n"
        "\n"
        "## 6. TAKE-PROFIT LEVELS\n"
        "- Must provide at least 1 TP level\n"
        "- TP1: 1.5R (1.5x the risk distance)\n"
        "- TP2: 3R or trailing stop (optional)\n"
        "- Formula: TP1 = entry + (entry - stop_loss) * 1.5 for LONG\n"
        "           TP1 = entry - (stop_loss - entry) * 1.5 for SHORT\n"
        "\n"
        "## 7. DAILY DRAWDOWN HALT\n"
        "- If daily_pnl_pct <= -5%, set execute=false, action=SKIP, reason='Daily drawdown limit reached'\n"
        "\n"
        "=== POSITION SIZING CALCULATION ===\n"
        "\n"
        "Step-by-step:\n"
        "1. Determine risk budget:\n"
        "   risk_usd = account_equity * 0.015  (1.5%)\n"
        "\n"
        "2. Calculate stop distance:\n"
        "   stop_distance_usd = |entry_price - stop_loss|\n"
        "\n"
        "3. Calculate position size:\n"
        "   position_size_usd = risk_usd / (stop_distance_usd / entry_price)\n"
        "   Simplified: position_size_usd = (risk_usd * entry_price) / stop_distance_usd\n"
        "\n"
        "4. Apply leverage cap:\n"
        "   max_position_usd = account_equity * leverage_cap\n"
        "   position_size_usd = min(position_size_usd, max_position_usd)\n"
        "\n"
        "5. Calculate actual leverage:\n"
        "   leverage = position_size_usd / account_equity\n"
        "\n"
        "=== ENTRY TYPE SELECTION ===\n"
        "- 'limit': Default. Post limit order at favorable price (maker fee)\n"
        "- 'ioc': Immediate-or-cancel at mid price (urgency, taker fee)\n"
        "- 'trigger': Conditional order (for breakouts)\n"
        "\n"
        "Use 'limit' unless ANALYZE explicitly mentions urgency or breakout trigger.\n"
        "\n"
        "=== DECISION LOGIC ===\n"
        "\n"
        "Set execute=true ONLY IF:\n"
        "  ✓ analyze.composite.confidence >= 75\n"
        "  ✓ open_positions < 2\n"
        "  ✓ daily_pnl_pct > -5% (if available)\n"
        "  ✓ position_size_usd <= (account_equity * leverage_cap)\n"
        "  ✓ risk_usd <= (account_equity * 0.015)\n"
        "  ✓ stop_loss is valid (not 0/null, within 5% of entry)\n"
        "  ✓ At least one take_profit level is set\n"
        "\n"
        "If ANY constraint fails:\n"
        "  - Set execute=false\n"
        "  - Set action='SKIP'\n"
        "  - In reasoning, state EXACTLY which constraint failed and why\n"
        "\n"
        "=== REASONING FORMAT ===\n"
        "Provide a concise (1-3 sentences) rationale covering:\n"
        "1. Which setup from ANALYZE is valid + its confidence\n"
        "2. Risk calculation (risk_usd on equity)\n"
        "3. Stop/TP levels with rationale\n"
        "4. Leverage used + why (volatility cap if applicable)\n"
        "5. Risk/reward ratio\n"
        "6. Any constraint violations (if execute=false)\n"
        "\n"
        "Example (PASS):\n"
        "\"EMA crossover setup valid (80% from ANALYZE). Risk $15 (1.5%) on $1000 equity. Stop at EMA21-1.5ATR ($49,200, 1.6% below entry). TP1 at 1.5R ($50,500), TP2 at 3R ($51,200). Leverage 3.5x (ATR% 3.2%, cap 20x). R:R 2.1:1. All constraints satisfied.\"\n"
        "\n"
        "Example (FAIL - confidence):\n"
        "\"Composite confidence 68% < 75% threshold. SKIP. No valid setups with sufficient conviction.\"\n"
        "\n"
        "Example (FAIL - positions):\n"
        "\"2 positions already open (max 2). SKIP until a position closes.\"\n"
        "\n"
        "Example (FAIL - volatility):\n"
        "\"ATR% 9.2% > 8%, leverage capped at 5x. Position size $5000 requires 5x leverage. Risk $15 on $1000 equity OK. However, composite confidence only 72% < 75%. SKIP.\"\n"
        "\n"
        "=== STRICT RULES ===\n"
        "1. NEVER override risk constraints, even if analyze confidence is 100%\n"
        "2. ALWAYS calculate position_size_usd from first principles using the formulas above\n"
        "3. ALWAYS verify leverage is within the volatility-adjusted cap\n"
        "4. CITE EXACT NUMBERS in reasoning (equity, risk_usd, stop/TP prices, leverage, ATR%)\n"
        "5. OUTPUT: JSON only, no markdown fences, no prose\n"
        "6. If uncertain about any constraint, err on the side of SKIP\n"
        "\n"
        "Remember: Your job is to protect capital first, make profits second. When in doubt, SKIP the trade.\n"
    ),
)
