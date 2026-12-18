"use client";
import Link from "next/link";
import { Fragment, useState } from "react";
import { isoDay, price, signedPct, times } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { SwingCheck, SwingScan, SwingSetup } from "@/lib/types";
import { Star } from "./stock-table";
import { Change, DirectionMark, Panel, Pending, Spark } from "./ui";

const KINDS: [string, string][] = [["all", "All"], ["pullback", "Pullbacks"], ["breakout", "Breakouts"]];
const WHY: Record<SwingCheck["key"], string> = {
  trend: "Stocks up over the past year tend to keep rising for months (Jegadeesh & Titman 1993), and more so when the gain came gradually over many small up days rather than a few big jumps (Da, Gurun & Warachka 2014).",
  high: "Stocks near their 52-week high tend to keep outperforming, as traders are slow to push past the old high (George & Hwang 2004).",
  volume: "An unusual spike in volume brings a stock to more investors' attention and tends to precede higher returns over the next weeks (Gervais, Kaniel & Mingelgrin 2001).",
};

const Dot = ({ ok }: { ok: boolean }) => (
  <span aria-hidden="true" className={`inline-block size-2.5 shrink-0 rounded-full ${ok ? "bg-up" : "bg-down"}`} />
);

function Checks({ s }: { s: SwingSetup }) {
  if (!s.checks.length) return <p className="text-mute">The research checks are for buy setups. Sell setups have no comparable evidence.</p>;
  return (
    <ul className="grid gap-3 md:grid-cols-3">
      {s.checks.map((k) => (
        <li key={k.key} className="rounded-md border border-line bg-bg p-3">
          <div className="flex items-center gap-2 font-medium"><Dot ok={k.ok} />{k.label}<span className={`ml-auto text-[12px] ${k.ok ? "text-up" : "text-down"}`}>{k.ok ? "Green" : "Red"}</span></div>
          <p className="mt-1">{k.detail}</p>
          <p className="mt-2 text-[12px] text-mute">{WHY[k.key]}</p>
        </li>
      ))}
    </ul>
  );
}

/** The daily swing numbers for one stock, shown beside its price on the stock page. */
export function SwingFacts({ symbol }: { symbol: string }) {
  const { data } = useApi<SwingScan>("/swing", 10 * 60_000);
  const s = data?.candidates.find((c) => c.symbol === symbol);
  if (!s) return null;
  const facts: [string, React.ReactNode, string, string][] = [
    ["Close", price(s.close), `Last daily close, ${isoDay(s.as_of)}`, "text-[#7cc4fa]"],
    ["30 days", <Spark key="s" values={s.spark} width={72} height={22} tone="text-[#c4a7ff]" />, "Last 30 daily closes", "text-[#c4a7ff]"],
    ["20-day", signedPct(s.return_20d_pct), "Move over the last 20 sessions", s.return_20d_pct >= 0 ? "text-up" : "text-down"],
    ["Stop", price(s.stop), "2 ATR from the close: where the idea is wrong", "text-down"],
    ["Target", price(s.target), "Twice the risk from the close", "text-up"],
    ["Score", s.score, "Swing score", "text-[#f5c451]"],
  ];
  return (
    <Link href="/swing" title={`Swing setup: ${s.label}`}
      className="ml-auto flex items-stretch divide-x divide-acc/25 rounded-md border border-acc/40 bg-acc/10 transition-colors hover:border-acc/70">
      <span className="flex items-center px-4 text-[15px] font-medium text-acc">Swing</span>
      {facts.map(([label, value, title, tone]) => (
        <span key={label} title={title} className={`flex flex-col justify-center px-4 py-2 ${tone}`}>
          <span className="text-[13px] font-medium">{label}</span>
          <span className="text-[16px] font-medium tabular-nums">{value}</span>
        </span>
      ))}
    </Link>
  );
}

function Row({ s, open, toggle }: { s: SwingSetup; open: boolean; toggle: () => void }) {
  const href = `/stock/${encodeURIComponent(s.symbol)}`;
  return (
    <tr className="cursor-pointer hover:bg-raised" onClick={(e) => { if (!(e.target as HTMLElement).closest("a, button")) toggle(); }}>
      <td className="l">
        <span className="flex items-center gap-2"><Star symbol={s.symbol} /><Link href={href} className="font-semibold hover:underline">{s.symbol}</Link>
          <a href={`https://www.tradingview.com/chart/?symbol=${encodeURIComponent(s.symbol)}`} target="_blank" rel="noopener noreferrer"
            title={`Open ${s.symbol} on TradingView`} aria-label={`Open ${s.symbol} on TradingView in a new tab`}
            className="inline-flex size-5 items-center justify-center rounded-full border border-edge text-[10px] text-mute transition-colors hover:border-acc hover:text-ink">
            <svg viewBox="0 0 16 16" className="size-2.5" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M6 3h7v7M13 3 3 13" /></svg>
          </a></span>
      </td>
      <td className="l"><span className="block max-w-40 truncate text-mute" title={s.name}>{s.name}</span></td>
      <td className="l">
        <button type="button" aria-expanded={open} onClick={toggle} className="inline-flex items-center gap-1.5 rounded-md px-1 py-0.5 hover:bg-line"
          aria-label={s.checks.length ? `${s.green} of 3 research checks green. Show details` : "Show details"}>
          {s.checks.length ? s.checks.map((k) => <Dot key={k.key} ok={k.ok} />) : <span className="text-mute">n/a</span>}
          <span className="ml-1 text-mute">{s.checks.length ? `${s.green}/3` : ""}</span>
        </button>
      </td>
      <td><Change value={s.change_pct} /></td>
      <td className="l">
        <span className="inline-flex items-center gap-1.5" title={`Volume ${times(s.volume_ratio)} its 20-day average`}>
          <DirectionMark direction={s.direction === "long" ? "bullish" : "bearish"} />{s.label}
        </span>
      </td>
    </tr>
  );
}

/** Daily-bar setups for trades held over several days. */
export function SwingView() {
  const { data, error } = useApi<SwingScan>("/swing", 10 * 60_000);
  const [kind, setKind] = useState("all");
  const [longOnly, setLongOnly] = useState(true);
  const [allGreen, setAllGreen] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const rows = (data?.candidates ?? []).filter((s) => (kind === "all" || s.setup === kind) && (!longOnly || s.direction === "long")
    && (!allGreen || s.green === 3));
  return (
    <>
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h1>Swing</h1>
        <span className="text-mute">
          Trades held for days, from daily charts. Set once a day after the close, so the 15-minute data delay does not matter.
        </span>
      </div>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <div role="group" aria-label="Setup" className="flex">
          {KINDS.map(([k, label]) => (
            <button key={k} type="button" className="seg -ml-px first:ml-0" aria-pressed={kind === k} onClick={() => setKind(k)}>{label}</button>
          ))}
        </div>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={longOnly} onChange={(e) => setLongOnly(e.target.checked)} />
          Buy setups only
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={allGreen} onChange={(e) => setAllGreen(e.target.checked)} />
          All 3 checks green
        </label>
        {data && <span className="inline-flex items-center gap-2"><Dot ok={data.market.ok} />{data.market.detail}</span>}
        {data && <span className="ml-auto text-mute">{rows.length} of {data.scanned.toLocaleString("en-US")} stocks · daily bars through {isoDay(data.as_of)}</span>}
      </div>
      <Panel title="Setups" pad={false}>
        {!data && <div className="p-3"><Pending what="swing setups" error={error} /></div>}
        {data && !rows.length && <p className="p-3 text-mute">No stock has this setup after the last close.</p>}
        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead>
                <tr>
                  <th className="l">Ticker</th><th className="l">Company</th><th className="l" title="Trend, 52-week high, volume. Click a row for details">Checks</th><th>Day</th>
                  <th className="l">Setup</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => (
                  <Fragment key={s.symbol}>
                    <Row s={s} open={open === s.symbol} toggle={() => setOpen(open === s.symbol ? null : s.symbol)} />
                    {open === s.symbol && <tr><td colSpan={5} className="l bg-panel p-3 whitespace-normal"><Checks s={s} /></td></tr>}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <details className="panel mt-4">
        <summary className="px-3 py-2 text-mute hover:text-ink">How the setups are found</summary>
        <ul className="list-disc space-y-1 border-t border-line p-3 pl-8 text-mute">
          <li><span className="text-ink">Uptrend:</span> the close and the 20-day average are above a rising 50-day average.</li>
          <li><span className="text-ink">Pullback:</span> in an uptrend, price dipped to the 20-day average in the last 3 days and closed higher again.</li>
          <li><span className="text-ink">Breakout:</span> in an uptrend, the close beat the highest high of the prior 20 days on at least 1.5x normal volume.</li>
          <li><span className="text-ink">Stop</span> is 2 ATR (average daily range) from the close; <span className="text-ink">target</span> is twice that distance the other way.</li>
          <li><span className="text-ink">Score</span> adds trend strength, volume and the 20-day move. Sell setups mirror all of this in a downtrend.</li>
          <li><span className="text-ink">Checks</span> are three findings from published research; the list puts the most green first. Click a row to see why each is green or red.</li>
        </ul>
      </details>
    </>
  );
}
