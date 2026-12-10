"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { pct, stampET } from "@/lib/format";
import { useApi, useMedia } from "@/lib/hooks";
import type { BacktestParams, BacktestRun, Strategy } from "@/lib/types";
import { BacktestResultView } from "./backtest-result";
import { Check, Field, Notice, Panel, Pending, STRATEGIES, useAction } from "./ui";

const POLL_MS = 2_000;
const IDLE_MS = 30_000;
const ACTIVE = (r: BacktestRun) => r.status === "queued" || r.status === "running";
const STATUS: Record<BacktestRun["status"], string> = { queued: "Queued", running: "Running", done: "Done", error: "Failed" };

type NumberKey = { [K in keyof BacktestParams]: BacktestParams[K] extends number ? K : never }[keyof BacktestParams];
const NUMBERS: { key: NumberKey; label: string; value: number; min: number; max?: number; step?: string; hint?: string }[] = [
  { key: "sessions", label: "Sessions", value: 40, min: 5, max: 250, step: "1", hint: "5 to 250 trading days" },
  { key: "max_symbols", label: "Stocks", value: 200, min: 10, max: 2000, step: "1", hint: "10 to 2,000" },
  { key: "slippage_bps", label: "Slippage (bps)", value: 5, min: 0, max: 200, hint: "On entry and on stop or time exits" },
  { key: "commission_per_share", label: "Commission ($/share)", value: 0, min: 0, max: 1 },
  { key: "target_r", label: "Target (R)", value: 2, min: 0.5, max: 10, hint: "Multiple of the risk" },
  { key: "oos_fraction", label: "Out-of-sample share", value: 0.4, min: 0.2, max: 0.6, hint: "0.2 to 0.6, most recent sessions" },
  { key: "seed", label: "Random seed", value: 7, min: 0, step: "1", hint: "Same seed, same sample" },
];

function RunForm({ busyRun, onStarted }: { busyRun: boolean; onStarted: (run: BacktestRun) => void }) {
  const [values, setValues] = useState(() => Object.fromEntries(NUMBERS.map((n) => [n.key, String(n.value)])) as Record<NumberKey, string>);
  const [strategies, setStrategies] = useState<Strategy[]>(["momentum", "breakout", "vwap"]);
  const [delisted, setDelisted] = useState(true);
  const { busy, error, run } = useAction();
  const start = () =>
    run(async () => {
      const numbers = Object.fromEntries(NUMBERS.map((n) => [n.key, Number(values[n.key])])) as Pick<BacktestParams, NumberKey>;
      onStarted(await api<BacktestRun>("/backtests", "POST", { ...numbers, strategies, include_delisted: delisted } satisfies BacktestParams));
    });
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); start(); }}>
      <div className="grid grid-cols-2 gap-3">
        {NUMBERS.map((n) => (
          <Field key={n.key} label={n.label} hint={n.hint}>
            <input type="number" required className="field" min={n.min} max={n.max} step={n.step ?? "any"} value={values[n.key]}
              onChange={(e) => setValues({ ...values, [n.key]: e.target.value })} />
          </Field>
        ))}
      </div>
      <fieldset>
        <legend className="text-mute">Scanners</legend>
        <div className="flex flex-wrap gap-x-4">
          {(Object.entries(STRATEGIES) as [Strategy, string][]).map(([key, label]) => (
            <Check key={key} label={label} checked={strategies.includes(key)}
              onChange={(on) => setStrategies(on ? [...strategies, key] : strategies.filter((s) => s !== key))} />
          ))}
        </div>
      </fieldset>
      <Check label="Include delisted stocks (reduces survivorship bias)" checked={delisted} onChange={setDelisted} />
      {error && <Notice tone="bad">Could not start the backtest. {error}</Notice>}
      <button className="btn btn-primary w-full" disabled={busy || busyRun || !strategies.length}>
        {busyRun ? "A backtest is running" : "Run backtest"}
      </button>
    </form>
  );
}

function RunDetail({ id, summary }: { id: number; summary?: BacktestRun }) {
  const active = summary ? ACTIVE(summary) : false;
  // The status is part of the version, so the result loads as soon as the run finishes.
  const { data, error } = useApi<BacktestRun>(active ? null : `/backtests/${id}`, undefined, summary?.status);
  if (active) {
    return (
      <Panel title={`Run ${id}`}>
        <p role="status">{STATUS[summary!.status]}. {summary!.progress ?? "Waiting to start."}</p>
        <p className="mt-1 text-mute">You can leave this page. The run continues in the backend.</p>
      </Panel>
    );
  }
  if (!data) return <Pending what={`run ${id}`} error={error} />;
  if (data.status === "error") return <Notice tone="bad">Run {id} failed. {data.error}</Notice>;
  if (!data.result) return <Pending what={`the result of run ${id}`} />;
  return <BacktestResultView run={data} result={data.result} />;
}

export function BacktestView() {
  const [picked, setPicked] = useState<number | null>(null);
  const wide = useMedia("(min-width: 1024px)");
  const [polling, setPolling] = useState(false);
  const { data: runs, error, reload } = useApi<BacktestRun[]>("/backtests", polling ? POLL_MS : IDLE_MS);
  const running = runs?.some(ACTIVE) ?? false;
  if (running !== polling && runs) setPolling(running);
  const id = picked ?? runs?.[0]?.id ?? null;
  return (
    <>
      <h1>Backtest</h1>
      <p className="mb-4 max-w-[80ch] text-mute">
        Replays the scanner rules over past sessions with costs. Results are in R, where 1R is the amount risked on a trade. Past results do not predict future ones.
      </p>
      <div className="grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
        <div className="space-y-4">
          <details className="panel" open={wide || runs?.length === 0}>
            <summary className="px-3 py-2 font-semibold">New run</summary>
            <div className="border-t border-line p-3">
              <RunForm busyRun={running} onStarted={(r) => { setPicked(r.id); setPolling(true); reload(); }} />
            </div>
          </details>
          <Panel title="Runs" pad={false}>
            {!runs && <div className="p-3"><Pending what="past runs" error={error} /></div>}
            {runs && error && <div className="p-2"><Notice tone="warn">Progress could not be refreshed. {error}</Notice></div>}
            {runs?.length === 0 && <p className="p-3 text-mute">No runs yet.</p>}
            <ul className="max-h-96 overflow-y-auto">
              {runs?.map((r) => (
                <li key={r.id}>
                  <button type="button" aria-pressed={r.id === id} onClick={() => setPicked(r.id)}
                    className={`w-full border-b border-l-2 border-b-line px-3 py-2 text-left hover:bg-raised ${r.id === id ? "border-l-acc bg-raised" : "border-l-transparent"}`}>
                    <span className="flex justify-between gap-2">
                      <span className="font-medium">Run {r.id}{r.simulated && <span className="tag ml-2 text-down">Simulated</span>}</span>
                      <span className={r.status === "error" ? "text-down" : r.status === "done" ? "text-mute" : "text-acc"}>{STATUS[r.status]}</span>
                    </span>
                    <span className="block text-[12px] text-mute">
                      {stampET(r.created_at)}. {r.params.sessions} sessions, {r.params.max_symbols} stocks, {pct(r.params.oos_fraction * 100, 0)} out of sample
                    </span>
                    {ACTIVE(r) && r.progress && <span className="block text-[12px]">{r.progress}</span>}
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
        <div className="min-w-0">
          {id === null ? (runs && <Notice tone="info">Run a backtest to see whether the scanner rules held up on past data.</Notice>)
            : <RunDetail key={id} id={id} summary={runs?.find((r) => r.id === id)} />}
        </div>
      </div>
    </>
  );
}
