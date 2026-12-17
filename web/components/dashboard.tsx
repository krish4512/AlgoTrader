"use client";
import Link from "next/link";
import { useMemo } from "react";
import { dayET, price } from "@/lib/format";
import type { SortKey } from "@/lib/table";
import { AlertStrip } from "./alert-list";
import { UpcomingEvents } from "./calendar-view";
import { useLive } from "./live-provider";
import { MarketNews } from "./news-panel";
import { useEmptyText } from "./scan-meta";
import { useRows } from "./scanner-view";
import { StockTable } from "./stock-table";
import { Change, Panel } from "./ui";

const KEY_COLUMNS: SortKey[] = ["name", "price", "change", "signal", "score"];

function Favorites() {
  const { favorites } = useLive();
  const rows = useRows(useMemo(() => [...favorites], [favorites]));
  return (
    <Panel title="Favorites" pad={false} aside={<Link href="/watchlist" className="link">Manage</Link>}>
      {!rows.length ? (
        <p className="p-3 text-mute">Star a stock to keep it here.</p>
      ) : (
        <ul>
          {rows.map((r) => (
            <li key={r.symbol} className="flex items-center gap-2 px-3 py-1.5">
              <Link href={`/stock/${encodeURIComponent(r.symbol)}`} className="w-12 shrink-0 font-semibold hover:underline">{r.symbol}</Link>
              <span className="min-w-0 flex-1 truncate text-mute">{r.name}</span>
              <span className="tabular-nums">{price(r.price)}</span>
              <span className="w-16 text-right"><Change value={r.change_pct} /></span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function Dashboard() {
  const { status, scan, alerts } = useLive();
  const candidates = useRows(scan?.candidates);
  const empty = useEmptyText("No stock qualifies as a top candidate right now.");
  const closed = (status?.phase ?? scan?.phase) === "closed";
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="flex shrink-0 items-baseline gap-3">
          <h1>Dashboard</h1>
          {closed && scan?.as_of && <span className="text-mute">Showing the last session, {dayET(scan.as_of)}</span>}
        </div>
        <AlertStrip alerts={alerts} />
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
        <Panel title="Top candidates" pad={false}>
          {scan?.candidate_note && <p className="border-b border-line px-3 py-2 text-mute">{scan.candidate_note}</p>}
          <StockTable rows={candidates} label="Top candidates" empty={empty} filters={false} columns={KEY_COLUMNS} />
        </Panel>
        <div className="space-y-4">
          <Favorites />
          <MarketNews />
          <UpcomingEvents limit={3} title="Next US events" />
        </div>
      </div>
    </>
  );
}
