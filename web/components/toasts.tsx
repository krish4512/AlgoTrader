"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import type { Alert } from "@/lib/types";
import { useLive } from "./live-provider";
import { DirectionMark, Icon } from "./ui";

const SHOW_MS = 10_000;

function Toast({ alert, dismiss }: { alert: Alert; dismiss: (id: number) => void }) {
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (held) return;
    const t = setTimeout(() => dismiss(alert.id), SHOW_MS);
    return () => clearTimeout(t);
  }, [held, alert.id, dismiss]);
  return (
    <li onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}
      className="flex items-start gap-2 border border-edge bg-raised p-3">
      <span className="pt-0.5"><DirectionMark direction={alert.direction} /></span>
      <div className="min-w-0 flex-1">
        <Link href={`/stock/${encodeURIComponent(alert.symbol)}`} className="link font-semibold">{alert.symbol}: {alert.title}</Link>
        <p className="text-mute">{alert.message}</p>
      </div>
      <button type="button" aria-label={`Dismiss alert: ${alert.symbol}, ${alert.title}`} onClick={() => dismiss(alert.id)} className="-m-1 p-1 text-mute hover:text-ink">
        <Icon name="close" />
      </button>
    </li>
  );
}

export function Toasts() {
  const { toasts, dismiss } = useLive();
  return (
    <ul aria-live="polite" aria-label="New alerts"
      className="fixed right-3 bottom-18 z-50 flex w-[min(360px,calc(100vw-24px))] flex-col gap-2 md:right-4 md:bottom-4">
      {toasts.map((a) => <Toast key={a.id} alert={a} dismiss={dismiss} />)}
    </ul>
  );
}
