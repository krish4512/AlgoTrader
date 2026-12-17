/**
 * API contract between the FastAPI backend (scanner/) and this UI.
 * Every timestamp is an ISO-8601 UTC string unless named otherwise.
 * `null` always means "not available" and must be rendered as such - never as 0.
 * Percentages are already in percent units (1.5 means 1.5%).
 */
export type Strategy = "momentum" | "breakout" | "vwap";
export type Direction = "bullish" | "bearish" | "neutral";
export type Priority = "high" | "watch" | "low";
export type Phase = "premarket" | "regular" | "afterhours" | "closed" | "unknown";

export interface Evidence {
  label: string;
  ok: boolean | null; // null = could not be evaluated
  detail: string;
}

export interface Signal {
  strategy: Strategy;
  code: string; // e.g. "strong_bullish", "orb_confirmed", "vwap_reclaim"
  label: string; // display text
  direction: Direction;
  state: "confirmed" | "forming" | "failed";
  level: { name: string; price: number } | null;
  evidence: Evidence[];
  at: string; // close time of the 5-minute bar that produced it
  age_bars: number; // completed 5-minute bars since
  score: number; // 0-100 for this signal's direction
}

export interface ScoreCategory {
  key: "rvol" | "liquidity" | "momentum" | "volatility" | "catalyst" | "structure";
  label: string;
  points: number;
  max: number;
  explanation: string; // how the points were awarded, with the inputs used
}

export interface Catalyst {
  status: "found" | "none" | "unavailable";
  headline: string | null;
  url: string | null;
  source: string | null;
  published_at: string | null;
  count: number;
}

export interface StockRow {
  symbol: string;
  name: string;
  exchange: string;
  security_type: "common" | "adr" | "other";
  in_universe: boolean;
  exclusion_reasons: string[]; // why it is not eligible (only for watchlisted/looked-up symbols)
  price: number | null;
  price_time: string | null;
  change_pct: number | null;
  rvol: number | null; // time-adjusted: cumulative volume vs. same time of day
  rvol_daily: number | null; // cumulative volume vs. full average day
  rvol_sample: number; // prior sessions in the baseline
  volume: number | null;
  avg_volume: number | null; // 20-session
  avg_dollar_volume: number | null;
  atr_pct: number | null;
  market_cap: number | null;
  float_usd: number | null; // SEC public float in USD (not a share count)
  float_as_of: string | null; // YYYY-MM-DD
  spread_pct: number | null; // null when the feed has no national best bid/offer
  vwap: number | null;
  vwap_dist_pct: number | null;
  halted: boolean | null;
  signals: Signal[]; // best first; empty for watchlist-only rows
  score: number | null;
  priority: Priority | null;
  breakdown: ScoreCategory[];
  catalyst: Catalyst;
  spark: number[]; // 5-minute closes for the current session
}

export interface FunnelStep {
  label: string;
  count: number;
}

export interface ScannerResult {
  strategy: Strategy;
  symbols: string[]; // ranked, best first; look each one up in ScanPayload.rows
  funnel: FunnelStep[]; // survivors after each filter
}

export interface IndexQuote {
  symbol: string;
  name: string;
  price: number | null;
  change_pct: number | null;
}

export interface ScanPayload {
  seq: number;
  as_of: string | null; // timestamp the data refers to (feed delay already applied); null = no scan yet
  generated_at: string | null;
  phase: Phase;
  rows: StockRow[]; // everything that passed a scanner, plus watchlisted symbols
  scanners: Record<Strategy, ScannerResult>;
  candidates: string[]; // master list: 0-15 symbols, best first
  candidate_note: string; // why the list has this size
  overview: {
    indices: IndexQuote[];
    advancers: number;
    decliners: number;
    unchanged: number;
    median_rvol: number | null;
  };
}

export interface Status {
  server_time: string;
  phase: Phase;
  phase_label: string;
  session: {
    date: string;
    open: string;
    close: string;
    early_close: boolean;
  } | null;
  next_open: string | null;
  feed: {
    name: string; // sip | iex | delayed_sip
    label: string;
    mode: "realtime" | "delayed" | "unavailable";
    delay_minutes: number;
    consolidated: boolean;
    detail: string;
  };
  source: { kind: "alpaca" | "simulated"; host: string };
  rest: {
    state: "ok" | "degraded" | "error" | "unconfigured";
    last_ok: string | null;
    last_error: string | null;
    rate_limit_remaining: number | null;
  };
  stream: {
    state: "connected" | "connecting" | "reconnecting" | "disabled" | "error";
    since: string | null;
    last_message_at: string | null;
    symbols: number;
    detail: string;
  };
  universe: {
    state: "empty" | "loading" | "ready" | "error";
    progress: string | null;
    total_assets: number;
    common_stocks: number;
    eligible: number;
    refreshed_at: string | null;
    funnel: FunnelStep[];
  };
  fundamentals: { state: "ok" | "unavailable"; detail: string };
  storage: { database: string; redis: boolean };
  last_scan_at: string | null;
  last_scan_ms: number | null;
  last_error: string | null;
}

export interface Bar {
  time: number; // bar START, unix seconds UTC - display in America/New_York
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}
export interface LinePoint {
  time: number;
  value: number;
}
export interface ChartData {
  symbol: string;
  tf: 1 | 5 | 15;
  bars: Bar[];
  vwap: LinePoint[]; // resets each session; draw a gap where consecutive points change session date
  ema9: LinePoint[];
  ema20: LinePoint[];
  ema50: LinePoint[];
  as_of: string | null;
}

export interface Level {
  name: string; // "Prev day high", "Premarket low", "Opening range high (15m)", "Resistance", "Support"
  kind: "pdh" | "pdl" | "pmh" | "pml" | "orh" | "orl" | "resistance" | "support";
  price: number;
}

export interface TradePlan {
  strategy: Strategy;
  signal: string;
  direction: Direction;
  entry_low: number;
  entry_high: number;
  invalidation: number;
  risk_per_share: number;
  targets: { label: string; price: number; r_multiple: number }[];
  rr: number | null; // reward/risk to the first structural target
  meets_min_rr: boolean;
  basis: string; // how the levels were derived
}

export interface Article {
  id: string; // "provider:native id"
  headline: string;
  source: string; // publisher, e.g. "Reuters", "SEC EDGAR"
  provider: "alpaca" | "yahoo" | "finnhub" | "sec";
  kind: "news" | "filing";
  url: string | null;
  published_at: string;
  summary: string | null;
}

export interface MarketNews {
  articles: Article[];
  source: string; // which feed the headlines came from
}

export interface NewsSource {
  name: string;
  state: "ok" | "error" | "off"; // off = not configured; detail says how to turn it on
  detail: string;
  count: number;
}

export interface CalendarEvent {
  title: string;
  country: string; // currency code: USD, EUR, ...
  impact: "High" | "Medium" | "Low" | "Holiday" | string;
  at: string;
  forecast: string | null;
  previous: string | null;
}
export interface EconCalendar {
  events: CalendarEvent[]; // current week, oldest first
  fetched_at: string;
  stale: boolean; // the last refresh failed; `note` explains
  note: string | null;
  source: string;
}

export interface StockDetail {
  row: StockRow;
  indicators: {
    ema9: number | null;
    ema20: number | null;
    ema50: number | null;
    rsi: number | null;
    macd: number | null;
    macd_signal: number | null;
    macd_hist: number | null;
  };
  levels: Level[];
  plans: TradePlan[];
  rvol_method: string; // plain-English methodology incl. sample size
  news: Article[]; // last 7 days from every enabled source, newest first, duplicates removed
  news_sources: NewsSource[];
  notes: string[]; // data-quality caveats
  as_of: string | null;
}

export interface SearchHit {
  symbol: string;
  name: string;
  exchange: string;
  eligible: boolean;
}

export interface Watchlist {
  id: number;
  name: string;
  is_favorites: boolean; // exactly one; cannot be renamed or deleted
  symbols: string[];
}

export interface Alert {
  id: number;
  at: string;
  symbol: string;
  rule: string;
  title: string;
  message: string;
  direction: Direction;
  price: number | null;
}

export interface AlertRule {
  key: string;
  label: string;
  enabled: boolean;
  cooldown_minutes: number;
  thresholds: number[] | null; // null when the rule has none
}
export interface AlertConfig {
  scope: "candidates" | "watchlist" | "all"; // all = every symbol passing a scanner + watchlists
  rules: AlertRule[];
}

export interface SettingField {
  key: string;
  group: string;
  label: string;
  help: string;
  type: "number" | "integer" | "boolean";
  value: number | boolean;
  default: number | boolean;
  min: number | null;
  max: number | null;
}

export interface RiskDefaults {
  risk_pct: number;
  risk_pct_range: [number, number];
  daily_loss_pct_range: [number, number];
  min_rr: number;
}
export interface PositionRequest {
  account_balance: number;
  risk_pct: number;
  entry: number;
  stop: number;
  target: number | null; // null = use min_rr multiple
}
export interface PositionResult {
  direction: "long" | "short";
  dollar_risk: number; // risk budget
  risk_per_share: number;
  shares: number;
  position_value: number;
  actual_risk: number;
  target: number;
  potential_reward: number;
  rr: number;
  daily_loss_limit: [number, number]; // dollars at 1% and 1.5%
  warnings: string[];
}

export interface Metrics {
  trades: number;
  signals_per_session: number;
  win_rate: number | null; // percent
  win_rate_ci: [number, number] | null;
  avg_r: number | null; // mean net R per trade
  avg_r_ci: [number, number] | null; // 95%, bootstrapped by session
  total_r: number;
  profit_factor: number | null;
  payoff_ratio: number | null; // avg win / avg loss = realised reward/risk
  max_drawdown_r: number;
  avg_mfe_r: number | null;
  avg_mae_r: number | null;
}
export interface Split {
  all: Metrics;
  in_sample: Metrics;
  out_of_sample: Metrics;
}
export interface BacktestParams {
  sessions: number; // 5-250
  max_symbols: number; // 10-2000
  strategies: Strategy[];
  slippage_bps: number;
  commission_per_share: number;
  target_r: number;
  oos_fraction: number; // 0.2-0.6
  include_delisted: boolean;
  seed: number;
}
export interface BacktestTrade {
  symbol: string;
  strategy: Strategy;
  signal: string;
  direction: Direction;
  signal_at: string;
  entry_at: string;
  exit_at: string;
  entry: number;
  stop: number;
  target: number;
  exit: number;
  exit_reason: "target" | "stop" | "time";
  r: number;
  mfe_r: number;
  mae_r: number;
}
export interface BacktestResult {
  first_session: string;
  last_session: string;
  oos_start: string;
  sessions: number;
  symbols: number;
  overall: Split;
  by_strategy: Partial<Record<Strategy, Split>>;
  by_time: { bucket: string; metrics: Metrics }[]; // "09:30-10:00" ...
  by_signal: { signal: string; strategy: Strategy; metrics: Metrics }[];
  equity: { date: string; cum_r: number; out_of_sample: boolean }[];
  trades: BacktestTrade[]; // most recent 200
  verdict: { level: "insufficient" | "negative" | "inconclusive" | "positive"; text: string };
  caveats: string[];
}
export interface BacktestRun {
  id: number;
  created_at: string;
  status: "queued" | "running" | "done" | "error";
  progress: string | null;
  params: BacktestParams;
  error: string | null;
  simulated: boolean; // ran against simulated data
  result: BacktestResult | null; // null in list responses
}

/** Server -> client messages on /ws */
export type ServerMessage =
  | { type: "status"; data: Status }
  | { type: "scan"; data: ScanPayload }
  | {
      type: "quotes"; // streamed trades/quotes, throttled to ~1/s
      data: Record<
        string,
        { price?: number; change_pct?: number; spread_pct?: number; price_time?: string }
      >;
    }
  | { type: "bar"; symbol: string; data: Bar } // streamed 1-minute bar (may repeat a time = replace)
  | { type: "alert"; data: Alert };

/** Client -> server on /ws: tells the server which symbol is open in the analysis view. */
export type ClientMessage = { action: "focus"; symbol: string | null };

/*
 * REST (all JSON; errors are {"detail": string} with a 4xx/5xx status)
 *  GET    /api/health                      {"status":"ok"}
 *  GET    /api/health/ready                200 or 503 with component states
 *  GET    /api/status                      Status
 *  GET    /api/scan                        ScanPayload
 *  GET    /api/search?q=                   SearchHit[]
 *  GET    /api/stocks/{symbol}             StockDetail
 *  GET    /api/stocks/{symbol}/chart?tf=1  ChartData
 *  GET    /api/calendar                    EconCalendar
 *  GET    /api/watchlists                  Watchlist[]
 *  POST   /api/watchlists                  {name} -> Watchlist
 *  PATCH  /api/watchlists/{id}             {name} -> Watchlist
 *  DELETE /api/watchlists/{id}             204
 *  PUT    /api/watchlists/{id}/symbols/{symbol}     Watchlist
 *  DELETE /api/watchlists/{id}/symbols/{symbol}     Watchlist
 *  GET    /api/alerts?limit=100            Alert[] newest first
 *  GET    /api/alerts/config               AlertConfig
 *  PUT    /api/alerts/config               AlertConfig -> AlertConfig
 *  GET    /api/settings                    SettingField[]
 *  PUT    /api/settings                    {[key]: value} -> SettingField[]
 *  GET    /api/risk/defaults               RiskDefaults
 *  POST   /api/risk/position-size          PositionRequest -> PositionResult
 *  GET    /api/backtests                   BacktestRun[] newest first, result=null
 *  POST   /api/backtests                   BacktestParams -> BacktestRun (one at a time; 409 if running)
 *  GET    /api/backtests/{id}              BacktestRun
 */

/** A swing setup on daily bars (scanner/swing.py). Prices are from the last completed session. */
export interface SwingSetup {
  symbol: string;
  name: string;
  setup: "breakout" | "pullback";
  direction: "long" | "short";
  label: string;
  close: number;
  change_pct: number;
  atr_pct: number;
  sma20: number;
  sma50: number;
  volume_ratio: number;
  return_20d_pct: number;
  stop: number;
  target: number;
  score: number;
  as_of: string; // ISO date of the last daily bar
  spark: number[]; // last 30 closes
  checks: SwingCheck[]; // the three research checks; empty for sell setups
  green: number; // how many checks passed
}

export interface SwingCheck {
  key: "trend" | "high" | "volume";
  label: string;
  ok: boolean;
  detail: string;
}

export interface SwingScan {
  candidates: SwingSetup[];
  scanned: number;
  market: { ok: boolean; detail: string };
  as_of: string | null;
}
