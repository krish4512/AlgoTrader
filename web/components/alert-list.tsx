import Link from "next/link";
import { price, stampET } from "@/lib/format";
import type { Alert } from "@/lib/types";
import { DirectionMark } from "./ui";

const short = (iso: string) => stampET(iso).replace(/:\d\d ET$/, "");

export function AlertList({ alerts }: { alerts: Alert[] }) {
  if (!alerts.length) return <p className="p-3 text-mute">No alerts yet. They appear here as rules trigger during the session.</p>;
  return (
    <ul>
      {alerts.map((a) => (
        <li key={a.id} className="grid grid-cols-[auto_1fr_auto] items-baseline gap-x-2 border-b border-line px-3 py-1.5 last:border-0">
          <DirectionMark direction={a.direction} />
          <span className="min-w-0">
            <Link href={`/stock/${encodeURIComponent(a.symbol)}`} className="mr-2 font-semibold hover:underline">{a.symbol}</Link>
            {a.title}
            <span className="block text-mute">{a.message}</span>
          </span>
          <span className="text-right text-mute">
            {stampET(a.at)}
            {a.price !== null && <span className="block">at {price(a.price)}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

/**
 * One line of alerts for the page title row, newest on the left. A new alert slides in once;
 * older ones fall off the right edge. Hover a chip for the full message.
 */
export function AlertStrip({ alerts }: { alerts: Alert[] }) {
  return (
    <div className="flex min-w-0 flex-1 items-center gap-3">
      <div className="strip flex min-w-0 flex-1 gap-2 overflow-hidden" aria-label="Latest alerts" aria-live="polite">
        {!alerts.length && <span className="text-mute">No alerts yet this session</span>}
        {alerts.slice(0, 12).map((a, i) => (
          <span key={a.id} title={a.message}
            className={`strip-chip inline-flex shrink-0 items-center gap-1.5 rounded-md border bg-panel px-2 py-1 ${i === 0 ? "border-edge" : "border-line"}`}>
            <DirectionMark direction={a.direction} />
            <Link href={`/stock/${encodeURIComponent(a.symbol)}`} className="font-semibold hover:underline">{a.symbol}</Link>
            {a.title}
            <span className="text-[12px] text-mute">{short(a.at).split(", ").at(-1)}</span>
          </span>
        ))}
      </div>
      <Link href="/alerts" className="link shrink-0">All alerts</Link>
    </div>
  );
}
