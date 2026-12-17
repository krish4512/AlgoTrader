import Link from "next/link";
import { price, stampET } from "@/lib/format";
import type { Alert } from "@/lib/types";
import { DirectionMark } from "./ui";

const short = (iso: string) => stampET(iso).replace(/:\d\d ET$/, "");

export function AlertList({ alerts, compact = false }: { alerts: Alert[]; compact?: boolean }) {
  if (!alerts.length) return <p className="p-3 text-mute">No alerts yet. They appear here as rules trigger during the session.</p>;
  if (compact) return (
    <ul>
      {alerts.map((a) => (
        <li key={a.id} className="flex items-center gap-2 px-3 py-1.5" title={a.message}>
          <DirectionMark direction={a.direction} />
          <Link href={`/stock/${encodeURIComponent(a.symbol)}`} className="w-12 shrink-0 font-semibold hover:underline">{a.symbol}</Link>
          <span className="min-w-0 flex-1 truncate">{a.title}</span>
          <span className="shrink-0 text-[12px] text-mute">{short(a.at)}</span>
        </li>
      ))}
    </ul>
  );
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
