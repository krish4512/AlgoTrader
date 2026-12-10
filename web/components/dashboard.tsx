"use client";
import Link from "next/link";
import { hmET, int, isoDay, price, stampET, times } from "@/lib/format";
import { feedBadge } from "@/lib/live";
import type { ScanPayload, Status } from "@/lib/types";
import { AlertList } from "./alert-list";
import { UpcomingEvents } from "./calendar-view";
import { useLive } from "./live-provider";
import { ScanHeading, useEmptyText } from "./scan-meta";
import { useRows } from "./scanner-view";
import { StockTable } from "./stock-table";
import { Change, Funnel, Panel, Val } from "./ui";

function Tile({ label, value, note, title }: { label: string; value: string; note?: string; title?: string }) {
  return (
    <div className="border-r border-b border-line px-3 py-2.5" title={title}>
      <dt className="text-mute">{label}</dt>
      <dd className="mt-0.5 text-[19px] leading-6 font-semibold"><Val>{value}</Val></dd>
      {note && <dd className="text-[12px] text-mute">{note}</dd>}
    </div>
  );
}

function sessionNote({ session, next_open }: Status): string {
  if (session) return `${hmET(session.open)} to ${hmET(session.close)} ET${session.early_close ? ", early close" : ""}`;
  return next_open ? `Opens ${stampET(next_open)}` : "Session times n/a";
}

function Overview({ overview: o, asOf }: { overview: ScanPayload["overview"]; asOf: string }) {
  const moved = o.advancers + o.decliners + o.unchanged;
  const share = (n: number) => `${moved ? (n / moved) * 100 : 0}%`;
  return (
    <Panel title="Market overview" aside={<span className="text-mute">As of {stampET(asOf)}</span>} pad={false}>
      <div className="live grid grid-cols-2 sm:grid-cols-4 lg:flex lg:flex-wrap">
        {o.indices.map((q) => (
          <div key={q.symbol} className="border-r border-b border-line px-3 py-2 lg:min-w-32 lg:flex-1 lg:border-b-0" title={q.name}>
            <div className="truncate text-mute"><span className="font-medium text-ink">{q.symbol}</span> {q.name}</div>
            <div className="flex justify-between gap-2"><Val>{price(q.price)}</Val><Change value={q.change_pct} /></div>
          </div>
        ))}
        <div className="col-span-full px-3 py-2 sm:col-span-3 lg:min-w-72 lg:flex-2">
          <div className="flex justify-between gap-3">
            <span>{int(o.advancers)} up</span>
            <span className="text-mute">{int(o.unchanged)} unchanged</span>
            <span>{int(o.decliners)} down</span>
          </div>
          <div className="mt-1.5 flex h-1.5 gap-0.5" aria-hidden="true">
            <div className="bg-up" style={{ width: share(o.advancers) }} />
            <div className="bg-edge" style={{ width: share(o.unchanged) }} />
            <div className="bg-down" style={{ width: share(o.decliners) }} />
          </div>
        </div>
        <div className="col-span-full border-line px-3 py-2 sm:col-span-1 sm:border-l" title="Median relative volume across eligible stocks, against the same time of day">
          <div className="text-mute">Median RVOL</div>
          <Val>{times(o.median_rvol)}</Val>
        </div>
      </div>
    </Panel>
  );
}

export function Dashboard() {
  const { status, scan, conn, alerts, asOf } = useLive();
  const candidates = useRows(scan?.candidates);
  const ready = status?.universe.state === "ready";
  const high = scan?.as_of ? scan.rows.filter((r) => r.in_universe && r.priority === "high").length : null;
  const empty = useEmptyText("No stock qualifies as a top candidate right now.");
  return (
    <>
      <ScanHeading title="Dashboard" />
      <div className="space-y-4">
        <dl className="live grid grid-cols-2 border-t border-l border-line bg-panel sm:grid-cols-3 xl:grid-cols-6">
          <Tile label="Stocks scanned" value={int(ready ? status.universe.common_stocks : null)} note="US common stocks" />
          <Tile label="Eligible" value={int(ready ? status.universe.eligible : null)} note="Pass price and liquidity filters" />
          <Tile label="High priority" value={int(high)} note={scan?.as_of ? `${scan.candidates.length} top candidates` : "No scan yet"} />
          <Tile label="Market status" value={status?.phase_label ?? "n/a"} note={status ? sessionNote(status) : undefined}
            title={status?.session ? `Session ${isoDay(status.session.date)}` : undefined} />
          <Tile label="Data feed" value={status?.feed.label ?? "n/a"} note={feedBadge(status, conn).text} title={status?.feed.detail} />
          <Tile label="Last update" value={asOf ? stampET(asOf) : "n/a"} note={status?.last_scan_at ? `Scan ran ${stampET(status.last_scan_at)}` : "No scan yet"} />
        </dl>
        {scan?.as_of && <Overview overview={scan.overview} asOf={scan.as_of} />}
        <Panel title="Top candidates" pad={false} aside={<Link href="/watchlist" className="link">Open watchlist</Link>}>
          {scan?.candidate_note && <p className="border-b border-line px-3 py-2 text-mute">{scan.candidate_note}</p>}
          <StockTable rows={candidates} label="Top candidates" empty={empty} filters={false} />
        </Panel>
        <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">
          <UpcomingEvents />
          <Panel title="Recent alerts" aside={<Link href="/alerts" className="link">All alerts</Link>} pad={false}>
            <AlertList alerts={alerts.slice(0, 8)} />
          </Panel>
          <Panel title="Universe funnel" aside={<span className="text-mute">Refreshed {stampET(status?.universe.refreshed_at)}</span>}>
            <Funnel steps={status?.universe.funnel ?? []} />
            {status?.fundamentals.state === "unavailable" && (
              <p className="mt-3 text-mute">Market cap and public float are not available. {status.fundamentals.detail}.</p>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}
