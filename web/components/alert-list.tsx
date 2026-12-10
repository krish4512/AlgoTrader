import Link from "next/link";
import { price, stampET } from "@/lib/format";
import type { Alert } from "@/lib/types";
import { DirectionMark } from "./ui";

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
