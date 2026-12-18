"use client";
import { useState } from "react";
import { stampET } from "@/lib/format";
import { useChart } from "@/lib/use-chart";
import type { ChartData } from "@/lib/types";
import { PriceChart } from "./price-chart";
import { Notice, Panel, Pending } from "./ui";

export function ChartPanel({ symbol }: { symbol: string }) {
  const [tf, setTf] = useState<ChartData["tf"]>(5);
  const { data, bars, error } = useChart(symbol, tf);
  return (
    <Panel title="Chart" pad={false} aside={
      <div className="flex items-center gap-3">
        {data && <span className="text-mute">As of {stampET(data.as_of)}</span>}
        <div className="flex" role="group" aria-label="Timeframe">
          {([1, 5, 15] as const).map((n) => (
            <button key={n} type="button" className="seg -ml-px first:ml-0" aria-pressed={tf === n} onClick={() => setTf(n)}>{n}m</button>
          ))}
        </div>
      </div>
    }>
      {error && data && <div className="p-2"><Notice tone="warn">The chart could not be refreshed. {error}</Notice></div>}
      <div className="live min-h-[400px] md:min-h-[545px]">
        {!data ? <div className="p-3"><Pending what="the chart" error={error} /></div>
          : !bars.length ? <p className="p-3 text-mute">No {tf}-minute bars are available for {symbol}.</p>
          : <PriceChart data={data} bars={bars} />}
      </div>
    </Panel>
  );
}
