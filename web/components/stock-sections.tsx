"use client";
import { compact, isoDay, num, pct, price, rMultiple, signedPct, stampET, times, usd, usdCompact } from "@/lib/format";
import type { Evidence, Signal, StockRow, TradePlan } from "@/lib/types";
import { Star } from "./stock-table";
import { Badge, Change, DirectionMark, Icon, Notice, Panel, PRIORITY, STRATEGIES, Val } from "./ui";

export function Quote({ row, asOf, aside }: { row: StockRow; asOf: string | null; aside?: React.ReactNode }) {
  const facts: [string, string, string?][] = [
    ["Relative volume", times(row.rvol), `Same time of day, from ${row.rvol_sample} prior sessions`],
    ["Daily RVOL", times(row.rvol_daily), "Volume so far against a full average day"],
    ["Volume", compact(row.volume)],
    ["Average volume", compact(row.avg_volume), "20 sessions"],
    ["Average $ volume", usdCompact(row.avg_dollar_volume)],
    ["ATR", pct(row.atr_pct), "Average true range as a percentage of price"],
    ["VWAP", row.vwap === null ? "n/a" : `${price(row.vwap)} (${signedPct(row.vwap_dist_pct)})`, "Distance from VWAP in brackets"],
    ["Spread", pct(row.spread_pct), row.spread_pct === null ? "No national best bid/offer on this feed" : undefined],
    ["Market cap", usdCompact(row.market_cap)],
    ["Public float (USD)", usdCompact(row.float_usd), `SEC filing value as of ${isoDay(row.float_as_of)}, not a share count`],
  ];
  return (
    <div className="mb-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Star symbol={row.symbol} size={18} />
        <h1>{row.symbol} <span className="font-normal text-mute">{row.name}</span></h1>
        <span className="text-mute">{row.exchange}{row.security_type === "adr" ? ", ADR" : ""}</span>
        {row.halted && <Badge tone="bad">TRADING HALTED</Badge>}
      </div>
      <div className="live">
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-2">
          <p className="flex flex-wrap items-baseline gap-x-3">
            <span className="text-[28px] leading-9 font-medium"><Val>{price(row.price)}</Val></span>
            <span className="text-[16px]"><Change value={row.change_pct} /></span>
            <span className="text-mute">Price at {stampET(row.price_time)}. Analysis as of {stampET(asOf)}.</span>
          </p>
          {aside}
        </div>
        <dl className="mt-3 grid grid-cols-2 rounded-lg border border-line bg-panel py-1 sm:grid-cols-3 lg:grid-cols-5">
          {facts.map(([label, value, title]) => (
            <div key={label} title={title} className="px-3 py-1.5">
              <dt className="text-[12px] text-mute">{label}</dt>
              <dd><Val>{value}</Val></dd>
            </div>
          ))}
        </dl>
      </div>
      {!row.in_universe && (
        <div className="mt-3"><Notice tone="info">
          {row.symbol} is not eligible for the scanners. {row.exclusion_reasons.join("; ")}
        </Notice></div>
      )}
    </div>
  );
}

export function ScoreBreakdown({ row }: { row: StockRow }) {
  return (
    <Panel title="Score" aside={row.priority && <span className="text-mute">{PRIORITY[row.priority]}</span>}>
      <p className="mb-3">
        <span className="text-[20px] font-medium"><Val>{row.score === null ? "n/a" : num(row.score, 0)}</Val></span>
        {row.score !== null && <span className="text-mute"> out of 100. Ranks how well conditions line up, not the chance of a profit.</span>}
      </p>
      {!row.breakdown.length && <p className="text-mute">No score breakdown: this stock has not passed a scanner.</p>}
      <ul>
        {row.breakdown.map((c) => (
          <li key={c.key} className="grid grid-cols-[1fr_auto] gap-x-4 border-t border-line py-2 md:grid-cols-[130px_64px_120px_1fr] md:items-baseline">
            <span className="font-medium">{c.label}</span>
            <span className="text-right">{num(c.points, c.points % 1 ? 1 : 0)} <span className="text-mute">/ {c.max}</span></span>
            <span className="col-span-2 my-1 h-1.5 self-center bg-raised md:col-span-1 md:my-0" aria-hidden="true">
              <span className="block h-full bg-acc" style={{ width: `${(c.points / c.max) * 100}%` }} />
            </span>
            <span className="col-span-2 text-mute md:col-span-1">{c.explanation}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function EvidenceItem({ item }: { item: Evidence }) {
  const [word, color] = item.ok === null ? ["Not evaluated", "text-mute"] : item.ok ? ["Met", "text-up"] : ["Not met", "text-down"];
  return (
    <li className="grid grid-cols-[14px_1fr] gap-x-2 py-0.5">
      <span className={`mt-0.5 ${color}`} title={word}>
        {item.ok === null ? <span aria-hidden="true">?</span> : <Icon name={item.ok ? "check" : "close"} size={14} />}
        <span className="sr-only">{word}: </span>
      </span>
      <span>{item.label} <span className="text-mute">{item.detail}</span></span>
    </li>
  );
}

const STATE: Record<Signal["state"], string> = { confirmed: "Confirmed", forming: "Forming", failed: "Failed" };

export function Signals({ signals }: { signals: Signal[] }) {
  return (
    <Panel title="Signals" pad={false}>
      {!signals.length && <p className="p-3 text-mute">No scanner signal is active for this stock.</p>}
      {signals.map((s) => (
        <article key={`${s.strategy}-${s.code}-${s.direction}`} className="border-b border-line p-3 last:border-0">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h3 className="font-semibold">{s.label}</h3>
            <DirectionMark direction={s.direction} label />
            <span className={`tag ${s.state === "failed" ? "text-down" : s.state === "confirmed" ? "text-ink" : "text-mute"}`}>{STATE[s.state]}</span>
            <span className="ml-auto text-mute">Signal score {num(s.score, 0)}</span>
          </div>
          <p className="mt-0.5 text-mute">
            {STRATEGIES[s.strategy]} scanner.
            {s.level && ` ${s.level.name} at ${price(s.level.price)}.`} Bar closed {stampET(s.at)}, {s.age_bars === 0 ? "the latest bar" : `${s.age_bars} bars ago`}.
          </p>
          <ul className="mt-2 grid gap-x-6 md:grid-cols-2">{s.evidence.map((e) => <EvidenceItem key={e.label} item={e} />)}</ul>
        </article>
      ))}
    </Panel>
  );
}

export function Plans({ plans, selected, onSelect }: { plans: TradePlan[]; selected: TradePlan | null; onSelect: (p: TradePlan) => void }) {
  if (!plans.length) return <p className="p-3 text-mute">No plan: there is no active signal with usable levels.</p>;
  return (
    <>
      <p className="border-b border-line px-3 py-2 text-mute">Indicative levels from past price structure, not a prediction or advice.</p>
      <div role="radiogroup" aria-label="Trade plan shown on the chart">
        {plans.map((p, i) => (
          <label key={i} className={`block cursor-pointer border-b border-l-2 border-b-line p-3 last:border-b-0 ${p === selected ? "border-l-acc bg-raised" : "border-l-transparent"}`}>
            <span className="flex items-center gap-2">
              <input type="radio" name="plan" checked={p === selected} onChange={() => onSelect(p)} />
              <span className="font-semibold">{p.signal}</span>
              <DirectionMark direction={p.direction} label />
            </span>
            <span className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5">
              <span className="text-mute">Entry zone</span><span className="text-right">{price(p.entry_low)} to {price(p.entry_high)}</span>
              <span className="text-mute">Invalidation</span><span className="text-right">{price(p.invalidation)}</span>
              <span className="text-mute">Risk per share</span><span className="text-right">{usd(p.risk_per_share, p.risk_per_share < 1 ? 4 : 2)}</span>
              {p.targets.map((t, n) => (
                <span key={n} className="contents">
                  <span className="text-mute">T{n + 1}: {t.label}</span>
                  <span className="text-right">{price(t.price)} <span className="ml-1 inline-block min-w-13 text-mute">{rMultiple(t.r_multiple)}</span></span>
                </span>
              ))}
              <span className="text-mute">Reward to risk</span>
              <span className="text-right"><Val>{p.rr === null ? "n/a" : `${num(p.rr)} to 1`}</Val></span>
            </span>
            {!p.meets_min_rr && (
              <span className="mt-2 block border-l-2 border-warn pl-2 text-warn">
                {p.rr === null ? "No structural target, so reward to risk is unknown." : "Reward to risk is below your minimum."}
              </span>
            )}
            <span className="mt-2 block text-mute">{p.basis}</span>
          </label>
        ))}
      </div>
    </>
  );
}
