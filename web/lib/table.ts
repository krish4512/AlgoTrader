/** Sorting and filtering for the shared stock table. */
import type { Direction, Priority, Signal, StockRow, Strategy } from "./types";

export type SortKey =
  | "symbol" | "name" | "price" | "change" | "rvol" | "volume" | "avg_volume" | "atr" | "market_cap"
  | "float" | "spread" | "vwap" | "signal" | "score" | "news";
export interface Sort { key: SortKey; dir: "asc" | "desc" }

/** The signal to show for a row: the best one, or the best one from a given scanner. */
export const topSignal = (row: StockRow, strategy?: Strategy): Signal | undefined =>
  strategy ? row.signals.find((s) => s.strategy === strategy) : row.signals[0];

const VALUE: Record<SortKey, (r: StockRow, s?: Strategy) => number | string | null | undefined> = {
  symbol: (r) => r.symbol,
  name: (r) => r.name,
  price: (r) => r.price,
  change: (r) => r.change_pct,
  rvol: (r) => r.rvol,
  volume: (r) => r.volume,
  avg_volume: (r) => r.avg_volume,
  atr: (r) => r.atr_pct,
  market_cap: (r) => r.market_cap,
  float: (r) => r.float_usd,
  spread: (r) => r.spread_pct,
  vwap: (r) => r.vwap_dist_pct,
  signal: (r, s) => topSignal(r, s)?.label,
  score: (r) => r.score,
  news: (r) => (r.catalyst.status === "unavailable" ? null : r.catalyst.status === "found" ? r.catalyst.count : 0),
};

/** Stable sort with missing values last in both directions. `null` keeps the incoming rank order. */
export function sortRows(rows: StockRow[], sort: Sort | null, strategy?: Strategy): StockRow[] {
  if (!sort) return rows;
  const value = VALUE[sort.key];
  const sign = sort.dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = value(a, strategy) ?? null;
    const y = value(b, strategy) ?? null;
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
    return sign * (typeof x === "string" ? x.localeCompare(String(y)) : x - Number(y));
  });
}

/** First click sorts text A-Z and numbers high-low; second reverses; third returns to rank order. */
export function nextSort(current: Sort | null, key: SortKey): Sort | null {
  const first = key === "symbol" || key === "name" || key === "signal" ? "asc" : "desc";
  if (current?.key !== key) return { key, dir: first };
  return current.dir === first ? { key, dir: first === "asc" ? "desc" : "asc" } : null;
}

export interface Filters {
  text: string;
  direction: Direction | "";
  priority: Priority | "";
  minScore: number | null;
  minRvol: number | null;
  news: boolean;
}
export const NO_FILTERS: Filters = {
  text: "", direction: "", priority: "", minScore: null, minRvol: null, news: false,
};

/** A minimum can only be met by a known value, so rows with a missing one are filtered out. */
export function filterRows(rows: StockRow[], f: Filters, strategy?: Strategy): StockRow[] {
  const text = f.text.trim().toLowerCase();
  const atLeast = (v: number | null, min: number | null) => min === null || (v !== null && v >= min);
  return rows.filter(
    (r) =>
      (!text || r.symbol.toLowerCase().includes(text) || r.name.toLowerCase().includes(text)) &&
      (!f.direction || topSignal(r, strategy)?.direction === f.direction) &&
      (!f.priority || r.priority === f.priority) &&
      atLeast(r.score, f.minScore) &&
      atLeast(r.rvol, f.minRvol) &&
      (!f.news || r.catalyst.status === "found"),
  );
}
