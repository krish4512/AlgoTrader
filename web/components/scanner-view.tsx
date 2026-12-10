"use client";
import { useMemo } from "react";
import type { StockRow, Strategy } from "@/lib/types";
import { useLive } from "./live-provider";
import { ScanHeading, useEmptyText } from "./scan-meta";
import { StockTable } from "./stock-table";
import { Funnel, Panel } from "./ui";

const TEXT: Record<Strategy, [string, string]> = {
  momentum: ["Momentum", "Stocks moving with unusual volume and aligned trend indicators on 5-minute bars."],
  breakout: ["Breakout", "Stocks testing or clearing a key level: opening range, premarket, prior day or recent resistance and support."],
  vwap: ["VWAP", "Stocks reclaiming, rejecting or pulling back to the session's volume-weighted average price."],
};

export function useRows(symbols: string[] | undefined): StockRow[] {
  const { rows } = useLive();
  return useMemo(() => (symbols ?? []).flatMap((s) => rows.get(s) ?? []), [symbols, rows]);
}

export function ScannerView({ strategy }: { strategy: Strategy }) {
  const { scan } = useLive();
  const result = scan?.scanners[strategy];
  const rows = useRows(result?.symbols);
  const [title, about] = TEXT[strategy];
  const empty = useEmptyText(`No stock passes the ${title} filters right now. The filter counts show where they dropped out.`);
  return (
    <>
      <ScanHeading title={title}>{about}</ScanHeading>
      <div className="space-y-4">
        <section className="panel" aria-label={`${title} results`}>
          <StockTable rows={rows} strategy={strategy} label={`${title} results`} empty={empty} />
        </section>
        <Panel title="Filter funnel" aside={<span className="text-mute">Stocks left after each filter</span>}>
          <div className="max-w-2xl"><Funnel steps={result?.funnel ?? []} /></div>
        </Panel>
      </div>
    </>
  );
}
