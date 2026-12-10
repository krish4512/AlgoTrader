"use client";
import { useEffect, useState } from "react";
import { num, price, signedPct, stampET } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { mergeQuote } from "@/lib/live";
import type { StockDetail, TradePlan } from "@/lib/types";
import { ChartPanel } from "./chart-panel";
import { useLive } from "./live-provider";
import { PositionCalculator, type Prefill } from "./position-calculator";
import { Plans, Quote, ScoreBreakdown, Signals } from "./stock-sections";
import { Facts, Notice, Panel, Pending, Val } from "./ui";

const DETAIL_MS = 60_000;

const tick = (p: number) => Number(p.toFixed(p < 1 ? 4 : 2));

/** The plan's own risk per share fixes the entry; its reward/risk names the structural target. */
function prefill(plan: TradePlan): Prefill {
  const side = plan.direction === "bearish" ? -1 : 1;
  const target = plan.targets.find((t) => plan.rr !== null && Math.abs(t.r_multiple - plan.rr) < 0.01) ?? plan.targets[0];
  return {
    entry: tick(plan.invalidation + side * plan.risk_per_share),
    stop: tick(plan.invalidation),
    target: target ? tick(target.price) : null,
  };
}

const planKey = (p: TradePlan) => `${p.strategy} ${p.signal} ${p.direction}`;

export function StockView({ symbol }: { symbol: string }) {
  const { focus, scan, rows, quotes } = useLive();
  const { data: detail, error } = useApi<StockDetail>(`/stocks/${encodeURIComponent(symbol)}`, DETAIL_MS, scan?.generated_at);
  const [picked, setPicked] = useState<string | null>(null);

  useEffect(() => {
    focus(symbol);
    return () => focus(null);
  }, [focus, symbol]);

  if (!detail) {
    return (
      <>
        <h1 className="mb-4">{symbol}</h1>
        <Pending what={`the analysis for ${symbol}`} error={error} />
      </>
    );
  }
  const row = rows.get(symbol) ?? mergeQuote(detail.row, quotes[symbol]);
  const { indicators: ind, plans, levels, notes, news } = detail;
  const plan = plans.find((p) => planKey(p) === picked) ?? plans[0] ?? null;
  const start = plan && prefill(plan);
  return (
    <>
      <Quote row={row} asOf={detail.as_of} />
      {error && <div className="mb-4"><Notice tone="warn">This analysis could not be refreshed. {error}</Notice></div>}
      {notes.length > 0 && (
        <div className="mb-4"><Notice tone="warn">
          <h2>Data notes</h2>
          <ul className="list-disc pl-4">{notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </Notice></div>
      )}
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="min-w-0 space-y-4">
          <ChartPanel symbol={symbol} levels={levels} plan={plan} />
          <ScoreBreakdown row={row} />
          <Signals signals={row.signals} />
          <Panel title="News">
            {row.catalyst.status === "unavailable" && <p className="text-mute">News is unavailable.</p>}
            {row.catalyst.status !== "unavailable" && !news.length && <p className="text-mute">No recent news found.</p>}
            <ul className="space-y-3">
              {news.map((a) => (
                <li key={a.id}>
                  {a.url ? <a href={a.url} target="_blank" rel="noopener noreferrer" className="link">{a.headline}</a> : a.headline}
                  <div className="text-[12px] text-mute">{a.source}, {stampET(a.published_at)}</div>
                </li>
              ))}
            </ul>
          </Panel>
          <Panel title="How relative volume is measured"><p className="max-w-[75ch]">{detail.rvol_method}</p></Panel>
        </div>
        <div className="grid min-w-0 items-start gap-4 md:grid-cols-2 xl:grid-cols-1">
          <Panel title="Trade plans" pad={false}><Plans plans={plans} selected={plan} onSelect={(p) => setPicked(planKey(p))} /></Panel>
          <Panel title="Position size" aside={plan && <span className="text-mute">From the selected plan</span>}>
            <PositionCalculator key={start ? `${planKey(plan)} ${start.entry} ${start.stop} ${start.target}` : "blank"} prefill={start ?? undefined} stacked />
          </Panel>
          <Panel title="Indicators" aside={<span className="text-mute">5-minute bars</span>}>
            <div className="live"><Facts items={[
              ["EMA 9", <Val key="v">{price(ind.ema9)}</Val>],
              ["EMA 20", <Val key="v">{price(ind.ema20)}</Val>],
              ["EMA 50", <Val key="v">{price(ind.ema50)}</Val>],
              ["RSI", <Val key="v">{num(ind.rsi, 1)}</Val>],
              ["MACD", <Val key="v">{num(ind.macd, 3)}</Val>],
              ["MACD signal", <Val key="v">{num(ind.macd_signal, 3)}</Val>],
              ["MACD histogram", <Val key="v">{num(ind.macd_hist, 3)}</Val>],
            ]} /></div>
          </Panel>
          <Panel title="Key levels">
            {levels.length ? (
              <div className="live"><Facts items={[...levels].sort((a, b) => b.price - a.price).map((l) => [
                l.name,
                <span key="v">{price(l.price)} <span className="ml-1 inline-block min-w-14 text-mute">{row.price ? signedPct(((l.price - row.price) / row.price) * 100) : ""}</span></span>,
                "Percentage is the distance from the current price",
              ])} /></div>
            ) : <p className="text-mute">No key levels available.</p>}
          </Panel>
        </div>
      </div>
    </>
  );
}
