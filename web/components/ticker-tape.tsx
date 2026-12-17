"use client";
import Link from "next/link";
import { useMemo } from "react";
import { price } from "@/lib/format";
import { useLive } from "./live-provider";
import { useRows } from "./scanner-view";
import { Change, DirectionMark } from "./ui";

const href = (symbol: string) => `/stock/${encodeURIComponent(symbol)}`;

/** Looping strip of favorites, top candidates and the latest alerts. Hover pauses it. */
export function TickerTape() {
  const { scan, favorites, alerts } = useLive();
  const symbols = useMemo(() => [...new Set([...favorites, ...(scan?.candidates ?? [])])], [favorites, scan?.candidates]);
  const rows = useRows(symbols);
  const latest = alerts.slice(0, 3);
  const count = rows.length + latest.length;
  if (!count) return <div className="min-w-0 flex-1" />;

  const items = (
    <>
      {rows.map((r) => (
        <Link key={r.symbol} href={href(r.symbol)} className="inline-flex items-center gap-1.5 hover:text-ink">
          {favorites.has(r.symbol) && <span className="text-warn" aria-label="Favorite">★</span>}
          <span className="font-medium text-ink">{r.symbol}</span>
          <span className="tabular-nums">{price(r.price)}</span>
          <Change value={r.change_pct} />
        </Link>
      ))}
      {latest.map((a) => (
        <Link key={a.id} href={href(a.symbol)} className="inline-flex items-center gap-1.5 hover:text-ink">
          <DirectionMark direction={a.direction} />
          <span className="font-medium text-ink">{a.symbol}</span>
          {a.title}
        </Link>
      ))}
    </>
  );
  return (
    <div className="tape relative hidden min-w-0 flex-1 overflow-hidden md:block" aria-label="Ticker">
      {/* Two copies side by side; sliding by half loops without a seam. */}
      <div className="tape-track flex w-max text-mute" style={{ animationDuration: `${Math.max(20, count * 5)}s` }}>
        <div className="flex gap-6 pr-6">{items}</div>
        <div className="flex gap-6 pr-6" aria-hidden="true" inert>{items}</div>
      </div>
    </div>
  );
}
