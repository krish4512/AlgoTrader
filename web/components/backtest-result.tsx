"use client";
import { int, isoDay, num, pct, price, range, rMultiple, stampET } from "@/lib/format";
import type { BacktestResult, BacktestRun, BacktestTrade, Metrics, Strategy } from "@/lib/types";
import { EquityChart } from "./equity-chart";
import { Badge, DirectionMark, Notice, Panel, signClass, STRATEGIES, Val } from "./ui";

const VERDICT: Record<BacktestResult["verdict"]["level"], [string, string]> = {
  insufficient: ["Not enough data to judge", "border-l-mute"],
  negative: ["No edge found", "border-l-down"],
  inconclusive: ["Inconclusive", "border-l-warn"],
  positive: ["Positive in this sample", "border-l-up"],
};

const R = ({ value, digits }: { value: number | null; digits?: number }) => <Val className={signClass(value)}>{rMultiple(value, digits)}</Val>;
/** Averages sit close to zero, where two decimals would hide the difference. */
const fineR = (n: number) => rMultiple(n, 3);
/** Adverse excursion arrives as a size; show it as the loss it was. */
const adverse = (n: number | null) => (n === null ? null : -Math.abs(n));

const ROWS: [string, (m: Metrics) => React.ReactNode, string?][] = [
  ["Trades", (m) => int(m.trades)],
  ["Signals per session", (m) => num(m.signals_per_session, 1)],
  ["Average R per trade", (m) => <R value={m.avg_r} digits={3} />, "Mean result after costs"],
  ["95% range of average R", (m) => <Val>{range(m.avg_r_ci, fineR)}</Val>, "Bootstrapped by session. A range that includes 0 is consistent with no edge."],
  ["Win rate", (m) => <Val>{pct(m.win_rate, 1)}</Val>],
  ["95% range of win rate", (m) => <Val>{range(m.win_rate_ci, (n) => pct(n, 1))}</Val>],
  ["Total R", (m) => <R value={m.total_r} />],
  ["Profit factor", (m) => <Val>{num(m.profit_factor)}</Val>, "Gross gains divided by gross losses"],
  ["Average win / average loss", (m) => <Val>{num(m.payoff_ratio)}</Val>],
  ["Largest drawdown", (m) => <Val>{m.max_drawdown_r === 0 ? "0.00R" : `${num(Math.abs(m.max_drawdown_r))}R`}</Val>, "Peak-to-trough fall of the running total"],
  ["Average best excursion", (m) => <R value={m.avg_mfe_r} />, "How far trades moved in favour before exit"],
  ["Average worst excursion", (m) => <R value={adverse(m.avg_mae_r)} />, "How far trades moved against before exit"],
];

function SampleTable({ overall }: { overall: BacktestResult["overall"] }) {
  return (
    <div className="overflow-x-auto">
      <table className="tbl">
        <thead><tr><th scope="col" className="l">Measure</th><th scope="col">In sample</th><th scope="col" className="text-ink!">Out of sample</th><th scope="col" className="hidden sm:table-cell">All</th></tr></thead>
        <tbody>
          {ROWS.map(([label, cell, title]) => (
            <tr key={label} title={title}>
              <th scope="row" className="l whitespace-normal">{label}</th>
              <td>{cell(overall.in_sample)}</td>
              <td className="bg-raised font-semibold">{cell(overall.out_of_sample)}</td>
              <td className="hidden sm:table-cell">{cell(overall.all)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One metrics row per group. */
function GroupTable({ first, rows }: { first: string; rows: { key: string; label: React.ReactNode; m: Metrics }[] }) {
  if (!rows.length) return <p className="p-3 text-mute">No trades to group.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="tbl">
        <thead><tr><th scope="col" className="l">{first}</th><th scope="col">Trades</th><th scope="col">Avg R</th><th scope="col">95% range</th><th scope="col">Win rate</th><th scope="col">Profit factor</th><th scope="col">Total R</th></tr></thead>
        <tbody>
          {rows.map(({ key, label, m }) => (
            <tr key={key}>
              <th scope="row" className="l text-ink!">{label}</th>
              <td>{int(m.trades)}</td>
              <td><R value={m.avg_r} digits={3} /></td>
              <td><Val className="text-mute">{range(m.avg_r_ci, fineR)}</Val></td>
              <td><Val>{pct(m.win_rate, 1)}</Val></td>
              <td><Val>{num(m.profit_factor)}</Val></td>
              <td><R value={m.total_r} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const EXIT: Record<BacktestTrade["exit_reason"], string> = { target: "Target", stop: "Stop", time: "Time limit" };

function Trades({ trades }: { trades: BacktestTrade[] }) {
  if (!trades.length) return <p className="p-3 text-mute">No trades.</p>;
  return (
    <div className="max-h-[480px] overflow-auto" tabIndex={0} role="region" aria-label="Backtest trades, scrollable">
      <table className="tbl [&_thead_th]:sticky [&_thead_th]:top-0">
        <thead><tr>
          {["Stock", "Signal", "Entered"].map((h) => <th key={h} scope="col" className="l">{h}</th>)}
          {["Entry", "Stop", "Target", "Exit"].map((h) => <th key={h} scope="col">{h}</th>)}
          <th scope="col" className="l">Exit reason</th>
          <th scope="col">Result</th>
          <th scope="col" title="Best and worst excursion during the trade">Best / worst</th>
        </tr></thead>
        <tbody>
          {trades.map((t) => (
            <tr key={`${t.symbol}-${t.signal}-${t.entry_at}`}>
              <td className="l font-semibold">{t.symbol}</td>
              <td className="l"><DirectionMark direction={t.direction} /> {t.signal}</td>
              <td className="l" title={`Signal ${stampET(t.signal_at)}, exit ${stampET(t.exit_at)}`}>{stampET(t.entry_at)}</td>
              <td>{price(t.entry)}</td><td>{price(t.stop)}</td><td>{price(t.target)}</td><td>{price(t.exit)}</td>
              <td className="l">{EXIT[t.exit_reason]}</td>
              <td><R value={t.r} /></td>
              <td className="text-mute">{rMultiple(t.mfe_r)} / {rMultiple(adverse(t.mae_r))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function BacktestResultView({ run, result: r }: { run: BacktestRun; result: BacktestResult }) {
  const [title, edge] = VERDICT[r.verdict.level];
  const strategies = (Object.entries(STRATEGIES) as [Strategy, string][]).flatMap(([key, label]) => {
    const split = r.by_strategy[key];
    return split ? [{ key, label, split }] : [];
  });
  return (
    <div className="space-y-4">
      <section className={`border border-l-4 border-line bg-panel p-4 ${edge}`} aria-label="Verdict">
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-[19px] font-semibold">{title}</p>
          {run.simulated && <Badge tone="bad">SIMULATED DATA</Badge>}
        </div>
        <p className="mt-1 max-w-[80ch] text-[14px]">{r.verdict.text}</p>
        <p className="mt-2 text-mute">
          Run {run.id}: {r.sessions} sessions from {isoDay(r.first_session)} to {isoDay(r.last_session)}, {int(r.symbols)} stocks.
          Out-of-sample sessions start {isoDay(r.oos_start)}. Slippage {run.params.slippage_bps} bps, commission ${run.params.commission_per_share} per share,
          target {run.params.target_r}R, delisted stocks {run.params.include_delisted ? "included" : "excluded"}.
        </p>
      </section>
      {r.caveats.length > 0 && (
        <Notice tone="warn"><h2>Caveats</h2><ul className="list-disc pl-4">{r.caveats.map((c) => <li key={c}>{c}</li>)}</ul></Notice>
      )}
      <Panel title="In sample and out of sample" pad={false}><SampleTable overall={r.overall} /></Panel>
      <Panel title="Running total (R)"><EquityChart points={r.equity} /></Panel>
      <Panel title="By scanner" pad={false}>
        <GroupTable first="Scanner" rows={strategies.flatMap(({ key, label, split }) => [
          { key: `${key}-in`, label: <>{label} <span className="text-mute">in sample</span></>, m: split.in_sample },
          { key: `${key}-out`, label: <>{label} <span className="text-mute">out of sample</span></>, m: split.out_of_sample },
        ])} />
      </Panel>
      <Panel title="By time of day" aside={<span className="text-mute">Time of the signal candle, ET</span>} pad={false}>
        <GroupTable first="Time" rows={r.by_time.map((b) => ({ key: b.bucket, label: b.bucket, m: b.metrics }))} />
      </Panel>
      <Panel title="By signal" pad={false}>
        <GroupTable first="Signal" rows={r.by_signal.map((s) => ({
          key: `${s.strategy}-${s.signal}`, label: <>{s.signal} <span className="text-mute">{STRATEGIES[s.strategy]}</span></>, m: s.metrics,
        }))} />
      </Panel>
      <Panel title="Trades" aside={<span className="text-mute">Most recent {r.trades.length}</span>} pad={false}><Trades trades={r.trades} /></Panel>
    </div>
  );
}
