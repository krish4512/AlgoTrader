"use client";
import { useState } from "react";
import { message } from "@/lib/api";
import { NA, signedPct } from "@/lib/format";
import type { Tone } from "@/lib/live";
import type { Direction, FunnelStep, Priority, Strategy } from "@/lib/types";

const ICONS = {
  dashboard: "M2 2h5v6H2zM9 2h5v3H9zM9 7h5v7H9zM2 10h5v4H2z",
  momentum: "M2 12l4-5 3 3 5-7M10 3h4v4",
  breakout: "M2 5h12M3 13l3-4 3 2 4-10M2 8h3",
  vwap: "M2 9c3-5 5-5 7-2s3 2 5-1M2 13h12",
  watchlist: "M2 4h1M2 8h1M2 12h1M5 4h9M5 8h9M5 12h9",
  alerts: "M4 11V7a4 4 0 018 0v4l1 1H3zM7 14h2",
  backtest: "M8 2a6 6 0 106 6M8 5v3l2 2M14 2v4h-4",
  risk: "M3 2h10v12H3zM5 4h6v2H5zM5 9h1M8 9h1M5 12h1M8 12h1M11 9v3",
  settings: "M2 4h7M12 4h2M2 8h2M7 8h7M2 12h6M11 12h3M9 2v4M4 6v4M8 10v4",
  external: "M9 2h5v5M14 2L7 9M6 3H2v11h11v-4",
  search: "M7 2a5 5 0 100 10A5 5 0 007 2zM11 11l3 3",
  more: "M3 4h10M3 8h10M3 12h10",
  close: "M4 4l8 8M12 4l-8 8",
  check: "M3 8l3 4 7-8",
  star: "M8 2l1.8 4 4.2.4-3.2 2.9 1 4.2L8 11.3l-3.8 2.2 1-4.2L2 6.4l4.2-.4z",
  news: "M2 3h12v10H2zM4 6h8M4 8h8M4 10h5",
  calendar: "M2 4h12v10H2zM2 7h12M5 2v3M11 2v3M5 10h2M9 10h2",
};
export type IconName = keyof typeof ICONS;

export function Icon({ name, size = 16, filled }: { name: IconName; size?: number; filled?: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill={filled ? "currentColor" : "none"}
      stroke="currentColor" strokeWidth="1.3" aria-hidden="true" className="shrink-0">
      <path d={ICONS[name]} />
    </svg>
  );
}

/** A formatted value; missing ones are muted so they never read as a number. */
export function Val({ children, className = "" }: { children: string; className?: string }) {
  return <span className={children === NA ? "text-mute" : className}>{children}</span>;
}

/** The sign carries the direction; colour only repeats it. */
export function signClass(n: number | null | undefined) {
  return n == null || n === 0 ? "" : n > 0 ? "text-up" : "text-down";
}
export const Change = ({ value }: { value: number | null }) => (
  <Val className={signClass(value)}>{signedPct(value)}</Val>
);

const DIRECTION: Record<Direction, [string, string, string]> = {
  bullish: ["Bullish", "text-up", "M1 7l4-6 4 6z"],
  bearish: ["Bearish", "text-down", "M1 2l4 6 4-6z"],
  neutral: ["Neutral", "text-mute", "M1 4h8v1.5H1z"],
};
export function DirectionMark({ direction, label = false }: { direction: Direction; label?: boolean }) {
  const [text, color, path] = DIRECTION[direction];
  return (
    <span className={`inline-flex items-center gap-1 ${color}`}>
      <svg width="9" height="9" viewBox="0 0 10 9" aria-hidden="true"><path d={path} fill="currentColor" /></svg>
      <span className={label ? "" : "sr-only"}>{text}</span>
    </span>
  );
}

export const STRATEGIES: Record<Strategy, string> = { momentum: "Momentum", breakout: "Breakout", vwap: "VWAP" };
export const PRIORITY: Record<Priority, string> = { high: "High priority", watch: "Watch", low: "Low" };

const TONE: Record<Tone, string> = {
  ok: "border-up text-up",
  info: "border-acc text-acc",
  warn: "border-warn bg-warn text-bg",
  bad: "border-bad bg-bad text-white",
  mute: "border-edge text-mute",
};
export function Badge({ tone, title, children }: { tone: Tone; title?: string; children: React.ReactNode }) {
  return (
    <span title={title} className={`inline-block rounded-sm border px-1.5 text-[11px] leading-[18px] font-semibold whitespace-nowrap ${TONE[tone]}`}>
      {children}
    </span>
  );
}

export function Panel({ title, aside, children, pad = true, className = "" }: {
  title: string; aside?: React.ReactNode; children: React.ReactNode; pad?: boolean; className?: string;
}) {
  return (
    <section className={`panel min-w-0 ${className}`}>
      <div className="flex min-h-9 flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-3 py-1.5">
        <h2>{title}</h2>
        {aside}
      </div>
      <div className={pad ? "p-3" : ""}>{children}</div>
    </section>
  );
}

export function Notice({ tone, children }: { tone: "warn" | "bad" | "info"; children: React.ReactNode }) {
  const edge = { warn: "border-warn", bad: "border-down", info: "border-acc" }[tone];
  return <div role={tone === "bad" ? "alert" : "status"} className={`border-l-2 bg-raised px-3 py-2 ${edge}`}>{children}</div>;
}

/** Loading or failure text for a panel whose data has not arrived. */
export function Pending({ error, what }: { error?: string; what: string }) {
  return error
    ? <Notice tone="bad">Could not load {what}. {error}</Notice>
    : <p className="text-mute">Loading {what}...</p>;
}

export function Field({ label, hint, children }: { label: string; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <label className="flex min-w-0 flex-col gap-1">
      <span className="text-mute">{label}</span>
      {children}
      {hint && <span className="text-[12px] text-mute">{hint}</span>}
    </label>
  );
}

export function Check({ label, checked, onChange }: { label: React.ReactNode; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex min-h-[30px] items-center gap-2">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

/** Label/value pairs divided by hairlines. */
export function Facts({ items }: { items: [string, React.ReactNode, string?][] }) {
  return (
    <dl>
      {items.map(([label, value, title], i) => (
        <div key={i} title={title} className="flex justify-between gap-4 border-b border-line py-1 last:border-0">
          <dt className="text-mute">{label}</dt>
          <dd className="text-right">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** How many stocks survived each filter, in order. */
export function Funnel({ steps }: { steps: FunnelStep[] }) {
  if (!steps.length) return <p className="text-mute">No filter counts yet.</p>;
  const top = Math.max(...steps.map((s) => s.count), 1);
  return (
    <ol className="space-y-2">
      {steps.map((s, i) => (
        <li key={i}>
          <div className="flex justify-between gap-4">
            <span>{s.label}</span>
            <span>{s.count.toLocaleString("en-US")}</span>
          </div>
          <div className="mt-0.5 h-1 bg-raised">
            <div className="h-full bg-acc" style={{ width: `${(s.count / top) * 100}%`, minWidth: s.count ? 2 : 0 }} />
          </div>
        </li>
      ))}
    </ol>
  );
}

export function Spark({ values, width = 56, height = 18 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return <span className="inline-block" style={{ width, height }} />;
  const lo = Math.min(...values);
  const span = Math.max(...values) - lo || 1;
  const points = values
    .map((v, i) => `${((i / (values.length - 1)) * width).toFixed(1)},${(height - 1 - ((v - lo) / span) * (height - 2)).toFixed(1)}`)
    .join(" ");
  return (
    <svg width={width} height={height} aria-hidden="true" className="inline-block shrink-0 text-mute">
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.2" />
    </svg>
  );
}

/** Runs an async action, tracking whether it is busy and what went wrong. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}
