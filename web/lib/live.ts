/** Pure logic behind the live connection: backoff, merging streamed data, feed labels. */
import type { Alert, ScanPayload, ServerMessage, Status, StockRow } from "./types";

export type Conn = "connecting" | "live" | "lost";
export type Quote = Extract<ServerMessage, { type: "quotes" }>["data"][string];
export type Quotes = Record<string, Quote>;

/** 1s doubling to 30s, with up to half of each delay randomised so clients do not reconnect together. */
export function backoffMs(attempt: number, random = Math.random()): number {
  const ceiling = Math.min(30_000, 1_000 * 2 ** Math.min(attempt, 10));
  return Math.max(1_000, Math.round(ceiling * (0.5 + random / 2)));
}

const ms = (iso: string | null | undefined) => (iso ? Date.parse(iso) : NaN);
/** True when `a` is known to be older than `b`. Unknown times are not older. */
const older = (a: string | null | undefined, b: string | null | undefined) => ms(a) < ms(b);

/** Overlay a streamed quote, unless the scan already has a newer price. */
export function mergeQuote(row: StockRow, q: Quote | undefined): StockRow {
  if (!q || older(q.price_time, row.price_time)) return row;
  const price = q.price ?? row.price;
  return {
    ...row,
    price,
    price_time: q.price_time ?? row.price_time,
    change_pct: q.change_pct ?? row.change_pct,
    spread_pct: q.spread_pct ?? row.spread_pct,
    vwap_dist_pct:
      q.price != null && row.vwap ? ((q.price - row.vwap) / row.vwap) * 100 : row.vwap_dist_pct,
  };
}

export function mergeQuotes(prev: Quotes, next: Quotes): Quotes {
  const out = { ...prev };
  for (const [symbol, q] of Object.entries(next)) out[symbol] = { ...out[symbol], ...q };
  return out;
}

/** After a scan, drop quotes the scan has caught up with so an old quote cannot mask newer rows. */
export function pruneQuotes(quotes: Quotes, rows: StockRow[]): Quotes {
  const bySymbol = new Map(rows.map((r) => [r.symbol, r]));
  return Object.fromEntries(
    Object.entries(quotes).filter(([symbol, q]) => {
      const row = bySymbol.get(symbol);
      return !row || older(row.price_time, q.price_time);
    }),
  );
}

/** REST and WS race after a reconnect; keep whichever scan was generated last. */
export const newestScan = (prev: ScanPayload | null, next: ScanPayload) =>
  prev && older(next.generated_at, prev.generated_at) ? prev : next;

/** Newest first, one entry per id. */
export function mergeAlerts(prev: Alert[], next: Alert[], limit = 200): Alert[] {
  const byId = new Map([...prev, ...next].map((a) => [a.id, a]));
  return [...byId.values()].sort((a, b) => b.id - a.id).slice(0, limit);
}

/** Latest market timestamp on screen: the scan, or a streamed price after it. */
export function dataAsOf(scan: ScanPayload | null, quotes: Quotes): string | null {
  let latest = scan?.as_of ?? null;
  for (const q of Object.values(quotes)) {
    if (q.price_time && (!latest || older(latest, q.price_time))) latest = q.price_time;
  }
  return latest;
}

export type Tone = "ok" | "info" | "warn" | "bad" | "mute";

export function feedBadge(status: Status | null, conn: Conn): { text: string; tone: Tone; title: string } {
  if (conn === "lost") return { text: "DISCONNECTED", tone: "bad", title: "No connection to the scanner backend" };
  if (!status) return { text: "CONNECTING", tone: "mute", title: "Waiting for the scanner backend" };
  const { feed, source } = status;
  const title = `${feed.label}. ${feed.detail}`;
  if (source.kind === "simulated") return { text: "SIMULATED", tone: "bad", title };
  if (feed.mode === "unavailable") return { text: "UNAVAILABLE", tone: "bad", title };
  if (feed.mode === "delayed") return { text: `DELAYED ${feed.delay_minutes} MIN`, tone: "warn", title };
  if (feed.consolidated) return { text: "REAL-TIME CONSOLIDATED", tone: "ok", title };
  return { text: `REAL-TIME ${feed.name.toUpperCase()} ONLY`, tone: "info", title };
}
