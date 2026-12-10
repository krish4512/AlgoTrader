"use client";
import { useMemo, useState } from "react";
import { stampET } from "@/lib/format";
import { useStored } from "@/lib/hooks";
import { useChart } from "@/lib/use-chart";
import type { ChartData, Level, TradePlan } from "@/lib/types";
import { ALL_LAYERS, LEVEL_GROUPS, LINES, PriceChart, type Layers } from "./price-chart";
import { Notice, Panel, Pending } from "./ui";

const NO_CHOICES: Partial<Layers> = {};

export function ChartPanel({ symbol, levels, plan }: { symbol: string; levels: Level[]; plan: TradePlan | null }) {
  const [tf, setTf] = useState<ChartData["tf"]>(5);
  const [stored, setStored] = useStored<Partial<Layers>>("scanner.chart-layers", NO_CHOICES);
  const layers = useMemo<Layers>(() => ({ ...ALL_LAYERS, ...stored }), [stored]);
  const { data, bars, error } = useChart(symbol, tf);

  const toggles: [keyof Layers, string, string?][] = [
    ...Object.entries(LINES).map(([k, l]) => [k, l.label, l.color] as [keyof Layers, string, string]),
    ["volume", "Volume"],
    ...Object.entries(LEVEL_GROUPS)
      .filter(([, g]) => levels.some((l) => (g.kinds as readonly string[]).includes(l.kind)))
      .map(([k, g]) => [k, g.label] as [keyof Layers, string]),
    ...(plan ? ([["entry", "Entry zone"], ["invalidation", "Invalidation"], ["targets", "Targets"]] as [keyof Layers, string][]) : []),
  ];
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
      <div className="flex flex-wrap gap-1 border-b border-line p-2" role="group" aria-label="Chart layers">
        {toggles.map(([key, label, color]) => (
          <button key={key} type="button" className="seg inline-flex items-center gap-1.5" aria-pressed={layers[key]}
            onClick={() => setStored({ ...layers, [key]: !layers[key] })}>
            {color && <span className="h-0.5 w-3.5" style={{ background: color, opacity: layers[key] ? 1 : 0.4 }} />}
            {label}
          </button>
        ))}
      </div>
      {error && data && <div className="p-2"><Notice tone="warn">The chart could not be refreshed. {error}</Notice></div>}
      <div className="live min-h-[400px] md:min-h-[545px]">
        {!data ? <div className="p-3"><Pending what="the chart" error={error} /></div>
          : !bars.length ? <p className="p-3 text-mute">No {tf}-minute bars are available for {symbol}.</p>
          : <PriceChart data={data} bars={bars} levels={levels} plan={plan} layers={layers} />}
      </div>
    </Panel>
  );
}
