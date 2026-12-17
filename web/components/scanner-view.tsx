"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo } from "react";
import type { StockRow, Strategy } from "@/lib/types";
import { useLive } from "./live-provider";
import { ScanHeading, useEmptyText } from "./scan-meta";
import { StockTable } from "./stock-table";
import { Funnel } from "./ui";

const TEXT: Record<Strategy, [string, string]> = {
  momentum: ["Momentum", "Stocks moving with unusual volume and aligned trend indicators on 5-minute bars."],
  breakout: ["Breakout", "Stocks testing or clearing a key level: opening range, premarket, prior day or recent resistance and support."],
  vwap: ["VWAP", "Stocks reclaiming, rejecting or pulling back to the session's volume-weighted average price."],
};

export function useRows(symbols: string[] | undefined): StockRow[] {
  const { rows } = useLive();
  return useMemo(() => (symbols ?? []).flatMap((s) => rows.get(s) ?? []), [symbols, rows]);
}

const STRATEGIES: Strategy[] = ["momentum", "breakout", "vwap"];
const isStrategy = (v: string | null): v is Strategy => STRATEGIES.includes(v as Strategy);

/** Momentum, breakout and VWAP results on one page, one tab each; the tab lives in `?s=`. */
export function ScannersView() {
  const { scan } = useLive();
  const params = useSearchParams();
  const router = useRouter();
  const strategy: Strategy = isStrategy(params.get("s")) ? (params.get("s") as Strategy) : "momentum";
  const result = scan?.scanners[strategy];
  const rows = useRows(result?.symbols);
  const [title, about] = TEXT[strategy];
  const empty = useEmptyText(`No stock passes the ${title} filters right now.`);
  return (
    <>
      <ScanHeading title="Scanners" />
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <div role="group" aria-label="Scanner" className="flex">
          {STRATEGIES.map((s) => (
            <button key={s} type="button" className="seg -ml-px first:ml-0" aria-pressed={s === strategy}
              onClick={() => router.replace(`/scanners?s=${s}`, { scroll: false })}>
              {TEXT[s][0]}
              <span className="ml-1.5 text-mute">{scan?.scanners[s]?.symbols.length ?? ""}</span>
            </button>
          ))}
        </div>
        <p className="text-mute">{about}</p>
      </div>
      <div className="space-y-4">
        <section className="panel" aria-label={`${title} results`}>
          <StockTable key={strategy} rows={rows} strategy={strategy} label={`${title} results`} empty={empty} />
        </section>
        <details className="panel">
          <summary className="px-3 py-2 text-mute hover:text-ink">Why stocks were filtered out</summary>
          <div className="max-w-2xl border-t border-line p-3"><Funnel steps={result?.funnel ?? []} /></div>
        </details>
      </div>
    </>
  );
}
