# Stock day-trading scanner

Finds and ranks intraday setups in US stocks using Alpaca market data, across three independent scanners:
momentum, breakout and VWAP. **It is analysis only.** The backend has no code path that can place, change or
cancel an order (a test enforces this), and every entry, stop and target it shows is indicative.

```
Alpaca REST + stream ─┐
Nasdaq symbol list ───┼─> scanner/ (FastAPI, port 8010) ──REST + WebSocket──> web/ (Next.js, port 3000)
SEC filings (opt.) ───┘        │
                               ├── PostgreSQL (or SQLite): history cache, watchlists, alerts, settings, backtests
                               └── Redis (optional): latest scan and alert state, so restarts are seamless
```

## Quick start

```bash
cp .env.example .env            # add APCA_API_KEY_ID and APCA_API_SECRET_KEY
```

**Docker** (PostgreSQL + Redis + API + UI):

```bash
docker compose up --build       # UI http://localhost:3000  API http://localhost:8010
```

**Without Docker** (SQLite, in-memory cache, Python 3.12 and Node 20+):

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn scanner.api:app --port 8010          # terminal 1
cd web && npm ci && npm run dev                          # terminal 2 -> http://localhost:3000
```

The existing crypto dashboard still runs separately (`python bot/dashboard.py`, port 8000) and is linked from
the scanner's navigation. If `.env` has no keys, the scanner falls back to `config/secrets.json`, the file the
bot already uses.

First start downloads roughly 60 sessions of daily bars and 25 sessions of 5-minute bars for the eligible
universe (about 1,500 stocks). On the free plan's 200 requests a minute that takes a few minutes. After that,
history is cached and only topped up, and a restart scans again within seconds.

### Trying it without an Alpaca account

`tests/stock_scanner/simulator.py` speaks Alpaca's protocol with generated prices: a random walk with no
drift, so no strategy can have a real edge on it. Every page shows a red SIMULATED DATA banner while the scanner
points at anything other than `alpaca.markets`, and simulated data cannot be written into a database that holds
real data.

```bash
.venv/bin/python tests/stock_scanner/simulator.py --at 10:45 &
APCA_API_KEY_ID=SIMKEY APCA_API_SECRET_KEY=SIMSECRET APCA_API_BASE_URL=http://127.0.0.1:8099 \
APCA_DATA_URL=http://127.0.0.1:8099 APCA_STREAM_URL=ws://127.0.0.1:8099 \
SYMBOL_DIRECTORY_URL=http://127.0.0.1:8099/symdir DATABASE_URL=sqlite+aiosqlite:///data/sim.db \
.venv/bin/uvicorn scanner.api:app --port 8010
```

## Alpaca subscription

| | Basic (free) | Algo Trader Plus ($99/month) |
|---|---|---|
| Feeds | `iex` real-time, `delayed_sip` | `sip` real-time (plus the others) |
| Historical requests | 200/minute | 10,000/minute |
| Stream symbols | 30 | unlimited |

Choose with `APCA_DATA_FEED`:

- **`delayed_sip`** (default): every exchange, 15 minutes late. Volumes, RVOL and spreads are correct; the
  whole UI says DELAYED 15 MIN and every calculation uses the data time, not the wall clock.
- **`iex`**: real-time, but only the IEX exchange (a few percent of volume). RVOL is still like-for-like (IEX
  against IEX history), but absolute volumes are partial and there is no national best bid/offer, so spread
  shows as n/a.
- **`sip`**: real-time, every exchange. Needs Algo Trader Plus; set `APCA_STREAM_SYMBOL_LIMIT=0` and raise
  `APCA_RATE_LIMIT_PER_MIN`.

If the chosen feed is not in your plan, the status says so in red and scanning stops. The scanner never falls back to
another feed on its own. Alpaca allows one stream connection per account; another program using it shows as a
stream error in the status.

## Configuration

Everything deployment-related is in `.env` (see `.env.example`). Every scanning threshold is editable on the
Settings page and stored in the database; defaults are the product spec. Session-specific thresholds (premarket
RVOL, volume and spread; after-hours spread) are there too.

## How it works

**Universe** (rebuilt each session, at 04:00 ET or the first scan after it): Alpaca's active US equities on
NASDAQ, NYSE and NYSE Arca, then the official Nasdaq Trader symbol directory removes ETFs and test issues,
and security names remove warrants, rights, units, preferreds, notes and closed-end funds. ADRs are included
(toggle in settings). Daily filters use only sessions before today: price $5-500, 20-session average volume
over 750k, average dollar volume over $20M, 14-day ATR over 1.5%, and market cap over $300M when known.
Symbols with a split taking effect today are skipped for that day.

**Market cap and float.** Alpaca supplies neither. With `SEC_USER_AGENT` set, shares outstanding and public float
come from the SEC's XBRL cover-page data. They are used only when unambiguous, so not for ADRs (ordinary shares
≠ ADSs) or companies with several listed share classes. Public float is the SEC's dollar figure as of the
filer's last fiscal Q2, labelled as such. Anything else shows "n/a" and never fails the market-cap filter.

**Sessions.** The calendar and clock come from Alpaca: premarket 04:00, regular 09:30, after hours until 20:00
(17:00 on early-close days). Holidays and early closes come from the calendar, and the server clock is corrected to
Alpaca's once a session. When the market is closed, the last regular session is shown and labelled.

**Every scan** (each minute, a few seconds after the minute):
1. Minute bars since the last scan for every eligible stock (about 8 requests), plus snapshots for latest
   trade and quote (about 4 requests). The stream adds live prices for the top candidates in between.
2. Cheap filters on all ~1,500 stocks; full analysis only for those passing.
3. Each scanner's filters and detector run independently; signals are scored and ranked.

**Relative volume.** Time-adjusted RVOL = volume so far in the current window divided by the average volume by
that same minute across the last 20 full sessions. It interpolates within 5-minute buckets, uses the same feed and
split adjustment, and excludes early-close sessions and days with no data. Premarket is compared with premarket only, and the
regular session with the regular session only. Fewer than 10 usable sessions means RVOL is n/a, never guessed.
Daily RVOL (today's volume ÷ an average full day) is shown alongside. The analysis page states the method and sample size.

**Indicators.** EMA 9/20/50, RSI 14 (Wilder) and MACD 12/26/9 use 5-minute regular-session closes, warmed up with the
previous three sessions; in premarket, premarket bars are used. ATR is a 14-day Wilder ATR. All of them match TA-Lib
to floating-point precision. VWAP resets at 09:30 (or 04:00 with "Start VWAP in premarket") and uses each bar's
own VWAP times its volume.

**Scanners.** Signals are judged on closed 5-minute candles only:

- *Momentum* (RVOL > 2, move > ±2%, volume > 500k): "strong" needs EMA stack and VWAP side in the trade's
  direction, plus at least two of swing structure (higher highs and lows), volume expansion and RSI in range.
- *Breakout* (RVOL > 1.5, move > 1% in the breakout's direction): previous-day high/low, premarket high/low,
  opening range (15 minutes by default) and multi-day swing levels. **Confirmed** needs a candle close beyond
  the level by a buffer *and* volume at least 1.5× the median of the prior 10 bars, within two bars of the
  break. Also reports retests that held, failed breakouts (closed back through), and levels being tested
  (wicked through, no close). Gapping over a level is not a breakout of it.
- *VWAP* (RVOL > 1.5, move > ±0.5%): reclaim and breakdown (cross after 3 closes on the other side),
  retest held and rejection (touch and close back away), and extension beyond 0.75 daily ATR (a caution,
  not a setup). Undone crosses are dropped.

**Score (0-100)**, with every category's points and reasons shown in the UI:

| Category | Max | Points from |
|---|---|---|
| Relative volume | 25 | time-adjusted RVOL: 1.5→8, 2→13, 3→19, 5+→25 |
| Liquidity and spread | 20 | average dollar volume (10) + spread (10; unknown = 3) |
| Price momentum | 20 | today's move in ATRs in the trade's direction (12) + last 30 min in ATRs (8) |
| Volatility | 15 | daily ATR %: full marks 5-10%, less below and when extreme |
| News and catalysts | 10 | real Alpaca/Benzinga articles only: ≤6h 10, ≤24h 7, roundups 3, none 0, news down 3 |
| Technical structure | 10 | EMA stack 4, VWAP side 3, swing structure 3 |

Measuring momentum in ATRs keeps it separate from volatility. RSI and MACD are shown but not scored, because
they are transforms of the same closes. 80+ is High priority and 70-79 is Watchlist. The master list takes every
active setup scoring 70+, capped at 15. On quiet days it is filled to 5 from setups scoring 55+, and never padded below that.

**Trade plans.** These are an entry zone around the level (or VWAP, or the current price for momentum), an
invalidation level behind it, structural targets beyond, and 2R/3R projections. Reward/risk is measured to the
first structural target from the worst price in the zone, and plans below 2:1 are flagged.

**Alerts** fire only when something changes, never just because a condition is true. Startup is silent,
thresholds re-arm only after falling 5% back, and each stock-and-rule pair has a cooldown. State is kept in Redis
across restarts. Rules: RVOL 2/3/5, score 70/80, VWAP cross, VWAP reclaim/rejection, new high and low of day,
premarket-high, previous-day-high and opening-range breaks, and 5-minute volume spikes. Alerts appear in the
app, and in the browser when notifications are allowed. On a delayed feed each alert says so.

## News and economic calendar

The stock page merges the last 7 days of news from every source that is switched on, removes duplicates and lists
the newest first, with the health of each source shown above the list.

| Source | What | Cost / setup |
|---|---|---|
| Alpaca news | Wire stories (shown as fiscal.ai); also feeds the catalyst score | included |
| Yahoo Finance RSS | Headlines from many publishers: Yahoo, Motley Fool, Investing.com, 24/7 Wall St, MarketBeat and others | free, no key |
| Finnhub | Company news from more publishers | free key: `FINNHUB_API_KEY` |
| SEC EDGAR | The company's own 8-K/6-K filings, labelled by item (results, officer changes, deals...) | free: `SEC_USER_AGENT` |

The **Calendar** page (and a dashboard panel) shows this week's economic releases from Forex Factory's own free
weekly feed: time, currency, impact, forecast and previous, filterable by currency and impact. That feed has no
actual results and only covers the current week. It is rate limited, so it is fetched at most every 30 minutes
and the last copy is kept if a refresh fails. With simulated data, only the simulated news feed is used.

The catalyst score still uses Alpaca news only, because that one request covers every candidate at once.

## Backtest

The Backtest page replays the live scanner code over past sessions, on data available at each 5-minute close:

- The universe is decided for each day from the days before it, and is a random sample of everything ever
  eligible, including delisted stocks where Alpaca has their data.
- Each trade enters at the next bar's open plus slippage, with the plan's invalidation as stop and a fixed R
  target, and exits by 15:55. If one bar touches both stop and target, the stop counts; a gap through the stop
  fills at the open.
- Reports cover in-sample and later out-of-sample periods with a 95% interval for mean R (bootstrapped by
  session), broken down by strategy, signal and time of day.
- The verdict refuses to call anything profitable without at least 100 out-of-sample trades whose interval
  excludes zero.
- It runs in a separate process, and its downloads use at most half the request budget.

The simulator acts as a control: on its driftless random walk, 4,454 trades with zero costs averaged
+0.007R (95% interval −0.05 to +0.07). That is no edge, as it should be, which shows the engine does not
leak future data.

## API

`GET /api/health` (liveness), `GET /api/health/ready` (503 until database, Alpaca and universe are ready),
`/api/status`, `/api/scan`, `/api/search`, `/api/stocks/{symbol}`, `/api/stocks/{symbol}/chart?tf=1|5|15`,
`/api/calendar`, watchlists, alerts and alert config, settings, `/api/risk/position-size`, backtests and `WS /ws`. Full shapes
are in `web/lib/types.ts`, and OpenAPI is at `http://localhost:8010/docs`. The API binds to localhost in Docker; writes
and the WebSocket only accept origins listed in `WEB_ORIGINS`.

Logs are JSON lines on stdout, with credentials scrubbed.

## Tests

```bash
.venv/bin/pytest                    # 136 tests: units, scanners on hand-built candles, simulator integration
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@host/scratchdb .venv/bin/pytest   # same suite on PostgreSQL (wipes it)
.venv/bin/ruff check . && .venv/bin/mypy
cd web && npm run lint && npx tsc --noEmit && npm test && npm run build
```

The old bot's tests need `alpaca-trade-api`, which pins an older `websockets`, so they run in their own
environment: `pip install -r requirements.txt pytest && pytest tests/test_trader.py tests/test_data_fetcher.py tests/test_strategies.py`.

## Known limitations

- **Free plan:** data is either 15 minutes late (`delayed_sip`) or IEX-only (`iex`). Only 30 stream symbols, so
  only the top ~15 candidates get tick-level prices; the rest update once a minute.
- **One process:** the engine runs inside the API process, so run one worker. A backtest can make the API pause
  for up to about 1.5 s while it hands data to its worker process.
- **Market cap and float** need `SEC_USER_AGENT` and are missing for ADRs, multi-class companies and recent
  IPOs. Float is the SEC's dollar figure, not a share count.
- **Halts** only show on the unlimited plan (the status channel would use up the free plan's symbols).
- **Backtest:** no historical spreads or market caps, split-adjusted prices, free borrow for shorts, and stocks
  with no remaining Alpaca history are missing (some survivorship bias).
- **Database schema** is created on startup, with no migration tool yet.
- **Real Alpaca:** the endpoints, entitlements and limits come from Alpaca's docs and an earlier probe of this
  account. Everything was exercised end to end against the simulator, but not yet against live Alpaca from this
  code (no credentials were available when it was built).
