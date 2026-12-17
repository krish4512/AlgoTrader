"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { memo, useMemo, useState } from "react";
import { compact, isoDay, pct, price, signedPct, stampET, times, usdCompact } from "@/lib/format";
import { useMedia } from "@/lib/hooks";
import { filterRows, NO_FILTERS, nextSort, sortRows, topSignal, type Sort, type SortKey } from "@/lib/table";
import type { StockRow, Strategy } from "@/lib/types";
import { useLive } from "./live-provider";
import { FilterBar } from "./filter-bar";
import { Change, DirectionMark, Icon, Notice, PRIORITY, Spark, useAction, Val } from "./ui";

type Cell = (row: StockRow, strategy?: Strategy) => React.ReactNode;

/** Every column except the pinned ticker. */
type Column = { key: SortKey; label: string; hint?: string; left?: boolean; cell: Cell; title?: (r: StockRow) => string };
const COLUMNS: Column[] = [
  { key: "name", label: "Company", left: true, title: (r) => r.name,
    cell: (r) => <span className="block max-w-28 truncate text-mute">{r.name}</span> },
  { key: "price", label: "Price", title: (r) => `Price time: ${stampET(r.price_time)}`, cell: (r) => <Val>{price(r.price)}</Val> },
  { key: "change", label: "% chg", cell: (r) => (
    <span className="inline-flex items-center justify-end gap-1.5 align-middle"><Spark values={r.spark} width={32} /><span className="min-w-12"><Change value={r.change_pct} /></span></span>
  ) },
  { key: "rvol", label: "RVOL", hint: "Relative volume against the same time of day", title: rvolTitle, cell: (r) => <Val>{times(r.rvol)}</Val> },
  { key: "volume", label: "Volume", cell: (r) => <Val>{compact(r.volume)}</Val> },
  { key: "avg_volume", label: "Avg vol", hint: "20-session average volume", cell: (r) => <Val>{compact(r.avg_volume)}</Val> },
  { key: "atr", label: "ATR%", hint: "Average true range as a percentage of price", cell: (r) => <Val>{pct(r.atr_pct)}</Val> },
  { key: "market_cap", label: "Mkt cap", cell: (r) => <Val>{usdCompact(r.market_cap)}</Val> },
  { key: "float", label: "Float (USD)", hint: "SEC public float in US dollars, not a share count",
    title: (r) => `Public float in USD, as of ${isoDay(r.float_as_of)}`, cell: (r) => <Val>{usdCompact(r.float_usd)}</Val> },
  { key: "spread", label: "Spread", hint: "Bid/ask spread as a percentage of price",
    title: (r) => (r.spread_pct === null ? "No national best bid/offer on this feed" : ""), cell: (r) => <Val>{pct(r.spread_pct)}</Val> },
  { key: "vwap", label: "VWAP (dist)", hint: "Sorts by distance from VWAP", cell: (r) => (
    <><Val>{price(r.vwap)}</Val>{r.vwap_dist_pct !== null && <span className="ml-1.5 text-mute">{signedPct(r.vwap_dist_pct)}</span>}</>
  ) },
  { key: "signal", label: "Signal", left: true, cell: (r, s) => <SignalText row={r} strategy={s} /> },
  { key: "score", label: "Score", title: (r) => (r.priority ? PRIORITY[r.priority] : "Not scored"), cell: (r) => <Score row={r} /> },
  { key: "news", label: "News", left: true, title: newsTitle, cell: (r) => <News row={r} /> },
];

function rvolTitle(r: StockRow) {
  return `Same time of day: ${times(r.rvol)} (${r.rvol_sample} prior sessions). Against a full average day: ${times(r.rvol_daily)}.`;
}
function newsTitle({ catalyst: c }: StockRow) {
  if (c.status === "found") return `${c.headline} (${c.source}, ${stampET(c.published_at)})`;
  return c.status === "none" ? "No recent news found" : "News is unavailable";
}

function SignalText({ row, strategy }: { row: StockRow; strategy?: Strategy }) {
  const s = topSignal(row, strategy);
  if (!s) return <span className="text-mute">None</span>;
  return (
    <span className="flex min-w-0 items-center gap-1.5" title={`${s.label}. ${s.level ? `${s.level.name} ${price(s.level.price)}. ` : ""}Signal bar closed ${stampET(s.at)}, ${s.age_bars} bars ago.`}>
      <DirectionMark direction={s.direction} />
      <span className={`truncate md:max-w-44 ${s.state === "failed" ? "text-mute line-through" : ""}`}>{s.label}</span>
      {s.state !== "confirmed" && <span className="tag text-mute">{s.state === "forming" ? "Forming" : "Failed"}</span>}
    </span>
  );
}

function Score({ row }: { row: StockRow }) {
  if (row.score === null) return <Val>n/a</Val>;
  return (
    <span className="inline-flex items-center gap-1.5">
      {row.priority === "high" && <span className="tag text-acc">High</span>}
      <span className={row.priority === "low" ? "text-mute" : "font-semibold"}>{row.score.toFixed(0)}</span>
    </span>
  );
}

function News({ row: { catalyst } }: { row: StockRow }) {
  if (catalyst.status === "unavailable") return <Val>n/a</Val>;
  if (catalyst.status === "none") return <span className="text-mute">None</span>;
  return <span className="inline-flex items-center gap-1 align-middle"><Icon name="news" size={14} />{catalyst.count}<span className="sr-only"> articles</span></span>;
}

export function Star({ symbol, size = 15 }: { symbol: string; size?: number }) {
  const { favorites, toggleFavorite, watchlists } = useLive();
  const { busy, error, run } = useAction();
  const on = favorites.has(symbol);
  return (
    <button type="button" aria-pressed={on} disabled={busy || !watchlists} aria-label={`Favorite ${symbol}`}
      title={error ? `Could not update favorites. ${error}` : on ? "Remove from favorites" : "Add to favorites"}
      onClick={(e) => { e.stopPropagation(); run(() => toggleFavorite(symbol)); }}
      className={`-m-1 p-1 ${error ? "text-down" : on ? "text-warn" : "text-mute hover:text-ink"}`}>
      <Icon name="star" size={size} filled={on} />
    </button>
  );
}

function Flags({ row }: { row: StockRow }) {
  return (
    <>
      {row.halted && <span className="tag text-down">Halted</span>}
      {!row.in_universe && <span className="tag text-mute" title={row.exclusion_reasons.join("; ")}>Not eligible</span>}
    </>
  );
}

const href = (symbol: string) => `/stock/${encodeURIComponent(symbol)}`;
interface RowProps { row: StockRow; strategy?: Strategy; action?: (symbol: string) => React.ReactNode; cols?: Column[] }

const Row = memo(function Row({ row, strategy, action, cols = COLUMNS }: RowProps) {
  const router = useRouter();
  return (
    <tr onClick={(e) => {
      // The ticker is the real link; this only widens the click target.
      if (!(e.target as HTMLElement).closest("a, button") && !getSelection()?.toString()) router.push(href(row.symbol));
    }}>
      <td className="pin l">
        <span className="flex items-center gap-2">
          <Star symbol={row.symbol} />
          <Link href={href(row.symbol)} className="font-semibold hover:underline">{row.symbol}</Link>
          <Flags row={row} />
        </span>
      </td>
      {cols.map((c) => (
        <td key={c.key} className={c.left ? "l" : undefined} title={c.title?.(row)}>{c.cell(row, strategy)}</td>
      ))}
      {action && <td>{action(row.symbol)}</td>}
    </tr>
  );
});

const Card = memo(function Card({ row, strategy, action }: RowProps) {
  return (
    <li className="relative border-b border-line px-3 py-2.5 last:border-0">
      <div className="flex items-center gap-2">
        <span className="relative z-1"><Star symbol={row.symbol} size={18} /></span>
        <Link href={href(row.symbol)} className="text-[16px] font-semibold after:absolute after:inset-0">{row.symbol}</Link>
        <Flags row={row} />
        <span className="ml-auto flex items-center gap-2"><Spark values={row.spark} /><Val className="text-[16px]">{price(row.price)}</Val></span>
        <span className="min-w-15 text-right"><Change value={row.change_pct} /></span>
      </div>
      <div className="mt-1 flex items-center justify-between gap-3">
        <span className="min-w-0 truncate"><SignalText row={row} strategy={strategy} /></span>
        <span className="shrink-0"><span className="text-mute">Score </span><Score row={row} /></span>
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3 text-[12px] text-mute">
        <span>RVOL {times(row.rvol)}</span>
        <span>Vol {compact(row.volume)}</span>
        <span>ATR {pct(row.atr_pct)}</span>
        <span>VWAP {signedPct(row.vwap_dist_pct)}</span>
        {row.catalyst.status === "found" && <News row={row} />}
        {action && <span className="relative z-1 ml-auto">{action(row.symbol)}</span>}
      </div>
    </li>
  );
});

/** Sortable, filterable stock list. `rows` arrive in rank order, which is the default sort. */
export function StockTable({ rows, label, empty, strategy, action, filters: showFilters = true, columns }: {
  rows: StockRow[]; label: string; empty: React.ReactNode; strategy?: Strategy; filters?: boolean;
  /** Show only these columns (ticker is always shown). */
  columns?: SortKey[];
  action?: (symbol: string) => React.ReactNode;
}) {
  const [sort, setSort] = useState<Sort | null>(null);
  const [filters, setFilters] = useState(NO_FILTERS);
  const cols = useMemo(() => (columns ? COLUMNS.filter((c) => columns.includes(c.key)) : COLUMNS), [columns]);
  const wide = useMedia("(min-width: 768px)");
  const shown = useMemo(() => sortRows(filterRows(rows, filters, strategy), sort, strategy), [rows, filters, sort, strategy]);

  const heading = (key: SortKey, text: string, hint?: string, className?: string) => (
    <th key={key} scope="col" title={hint} className={className}
      aria-sort={sort?.key === key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => setSort(nextSort(sort, key))} className={`inline-flex items-center gap-1 hover:text-ink ${sort?.key === key ? "text-ink" : ""}`}>
        {text}
        {sort?.key === key && (
          <svg width="7" height="7" viewBox="0 0 8 8" aria-hidden="true">
            <path d={sort.dir === "asc" ? "M0 7l4-6 4 6z" : "M0 1l4 6 4-6z"} fill="currentColor" />
          </svg>
        )}
      </button>
    </th>
  );

  if (!rows.length) return <div className="p-3"><Notice tone="info">{empty}</Notice></div>;
  return (
    <>
      {showFilters && (
        <FilterBar filters={filters} onChange={setFilters} shown={shown.length} total={rows.length}
          sort={wide ? undefined : { value: sort, set: setSort, options: [["symbol", "Ticker"], ...COLUMNS.map((c) => [c.key, c.label] as [SortKey, string])] }} />
      )}
      {!shown.length ? (
        <p className="p-3 text-mute">No stocks match these filters.</p>
      ) : wide ? (
        <div tabIndex={0} role="region" aria-label={`${label}, scrollable`} className="live relative max-h-[max(380px,calc(100dvh-230px))] overflow-auto">
          <table className="tbl tbl-stock">
            <caption className="sr-only">{label}</caption>
            <thead>
              <tr>
                {heading("symbol", "Ticker", undefined, "pin l")}
                {cols.map((c) => heading(c.key, c.label, c.hint, c.left ? "l" : undefined))}
                {action && <th scope="col"><span className="sr-only">Actions</span></th>}
              </tr>
            </thead>
            <tbody>{shown.map((r) => <Row key={r.symbol} row={r} strategy={strategy} action={action} cols={cols} />)}</tbody>
          </table>
        </div>
      ) : (
        <ul aria-label={label} className="live">{shown.map((r) => <Card key={r.symbol} row={r} strategy={strategy} action={action} />)}</ul>
      )}
    </>
  );
}
