"use client";
import { useEffect, useState } from "react";
import { num, price, signedPct } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { mergeQuote } from "@/lib/live";
import type { StockDetail, TradePlan } from "@/lib/types";
import { ChartPanel } from "./chart-panel";
import { NewsPanel } from "./news-panel";
import { useLive } from "./live-provider";
import { Plans, Quote, ScoreBreakdown, Signals } from "./stock-sections";
import { SwingFacts } from "./swing-view";
import { Facts, Notice, Panel, Pending, Val } from "./ui";

const DETAIL_MS = 60_000;

/** A green B or red S box with the rule behind it; nothing when the value is missing. */
function Call({ buy, why }: { buy: boolean | null; why: [string, string] }) {
  if (buy === null) return null;
  const text = buy ? `Buy: ${why[0]}` : `Sell: ${why[1]}`;
  return (
    <span title={text} aria-label={text}
      className={`ml-2 inline-flex size-5 items-center justify-center rounded-sm text-[11px] font-semibold text-bg align-middle ${buy ? "bg-up" : "bg-down"}`}>
      {buy ? "B" : "S"}
    </span>
  );
}

const above = (p: number | null, x: number | null) => (p === null || x === null ? null : p > x);

/** RSI by the usual ranges: oversold under 30 is a buy, overbought over 70 a sell, and 50 splits bullish from bearish momentum. */
const rsiCall = (r: number | null) => (r === null ? null : r < 30 || (r >= 50 && r <= 70));
const rsiWhy = (r: number | null): [string, string] =>
  r !== null && r < 30 ? ["under 30, oversold", ""] : r !== null && r > 70 ? ["", "over 70, overbought"] : ["between 50 and 70, bullish momentum", "between 30 and 50, bearish momentum"];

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
  return (
    <>
      <Quote row={row} asOf={detail.as_of} aside={<SwingFacts symbol={symbol} />} />
      {error && <div className="mb-4"><Notice tone="warn">This analysis could not be refreshed. {error}</Notice></div>}
      {notes.length > 0 && (
        <div className="mb-4"><Notice tone="warn">
          <h2>Data notes</h2>
          <ul className="list-disc pl-4">{notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </Notice></div>
      )}
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="min-w-0 space-y-4">
          <ChartPanel symbol={symbol} />
          <NewsPanel news={news} sources={detail.news_sources} />
          <ScoreBreakdown row={row} />
          <Signals signals={row.signals} />
          <Panel title="How relative volume is measured"><p className="max-w-[75ch]">{detail.rvol_method}</p></Panel>
        </div>
        <div className="grid min-w-0 items-start gap-4 md:grid-cols-2 xl:grid-cols-1">
          <Panel title="Trade plans" pad={false}><Plans plans={plans} selected={plan} onSelect={(p) => setPicked(planKey(p))} /></Panel>
          <Panel title="Indicators" aside={<span className="text-mute">5-minute bars · hover a box for its rule</span>}>
            <div className="live"><Facts items={[
              ...([["EMA 9", ind.ema9], ["EMA 20", ind.ema20], ["EMA 50", ind.ema50]] as const).map(([name, v]) => [name,
                <span key="v"><Val>{price(v)}</Val><Call buy={above(row.price, v)} why={["price is above it, uptrend", "price is below it, downtrend"]} /></span>,
              ] as [string, React.ReactNode]),
              ["RSI", <span key="v"><Val>{num(ind.rsi, 1)}</Val><Call buy={rsiCall(ind.rsi)} why={rsiWhy(ind.rsi)} /></span>],
              ["MACD", <span key="v"><Val>{num(ind.macd, 3)}</Val><Call buy={above(ind.macd, 0)} why={["above zero, bullish trend", "below zero, bearish trend"]} /></span>],
              ["MACD signal", <span key="v"><Val>{num(ind.macd_signal, 3)}</Val><Call buy={above(ind.macd, ind.macd_signal)} why={["MACD is above its signal line", "MACD is below its signal line"]} /></span>],
              ["MACD histogram", <span key="v"><Val>{num(ind.macd_hist, 3)}</Val><Call buy={above(ind.macd_hist, 0)} why={["positive, momentum rising", "negative, momentum falling"]} /></span>],
            ]} /></div>
          </Panel>
          <Panel title="Key levels">
            {levels.length ? (
              <div className="live"><Facts items={[...levels].sort((a, b) => b.price - a.price).map((l) => [
                l.name,
                <span key="v">{price(l.price)} <span className="ml-1 inline-block min-w-14 text-mute">{row.price ? signedPct(((l.price - row.price) / row.price) * 100) : ""}</span>
                  <Call buy={above(row.price, l.price)} why={["price is above it, so it acts as support", "price is below it, so it acts as resistance"]} /></span>,
                "Percentage is the distance from the current price. B: price above the level (support). S: price below it (resistance)",
              ])} /></div>
            ) : <p className="text-mute">No key levels available.</p>}
          </Panel>
        </div>
      </div>
    </>
  );
}
