"use client";
import { useEffect, useMemo, useState } from "react";
import { api, message } from "@/lib/api";
import { int, num, pct, price, usd } from "@/lib/format";
import { useApi, useDebounced, useStored } from "@/lib/hooks";
import type { PositionRequest, PositionResult, RiskDefaults } from "@/lib/types";
import { Facts, Field, Notice, Pending } from "./ui";

export interface Prefill { entry: number; stop: number; target: number | null }
const positive = (text: string) => (Number(text) > 0 && Number.isFinite(Number(text)) ? Number(text) : null);

/** Risk-based sizing, computed by the backend. Remount with a new `key` to apply another prefill. */
export function PositionCalculator({ prefill, stacked = false }: { prefill?: Prefill; stacked?: boolean }) {
  const defaults = useApi<RiskDefaults>("/risk/defaults");
  const [balance, setBalance] = useStored("scanner.balance", "");
  const [riskText, setRisk] = useStored("scanner.risk", "");
  const [entry, setEntry] = useState(prefill ? String(prefill.entry) : "");
  const [stop, setStop] = useState(prefill ? String(prefill.stop) : "");
  const [target, setTarget] = useState(prefill?.target != null ? String(prefill.target) : "");
  const [answer, setAnswer] = useState<{ key: string; result?: PositionResult; error?: string } | null>(null);
  const risk = riskText || (defaults.data ? String(defaults.data.risk_pct) : "");

  const request = useMemo<PositionRequest | null>(() => {
    const r = { account_balance: positive(balance), risk_pct: positive(risk), entry: positive(entry), stop: positive(stop) };
    if (!r.account_balance || !r.risk_pct || !r.entry || !r.stop || r.entry === r.stop) return null;
    if (target !== "" && !positive(target)) return null;
    return { ...r, target: positive(target) } as PositionRequest;
  }, [balance, risk, entry, stop, target]);
  const key = request ? JSON.stringify(request) : "";
  const settled = useDebounced(key, 300);

  useEffect(() => {
    if (!settled) return;
    let live = true;
    api<PositionResult>("/risk/position-size", "POST", JSON.parse(settled)).then(
      (result) => live && setAnswer({ key: settled, result }),
      (e) => live && setAnswer({ key: settled, error: message(e) }),
    );
    return () => { live = false; };
  }, [settled]);

  const d = defaults.data;
  const current = answer?.key === key ? answer : null;
  const r = current?.result;
  const input = (label: string, value: string, set: (v: string) => void, hint?: string) => (
    <Field label={label} hint={hint}>
      <input type="number" min="0" step="any" inputMode="decimal" className="field" value={value} onChange={(e) => set(e.target.value)}
        aria-invalid={value !== "" && !positive(value)} />
    </Field>
  );
  return (
    <div className={stacked ? "space-y-4" : "grid gap-6 md:grid-cols-2"}>
      <div className="grid grid-cols-2 content-start gap-3">
        {input("Account balance ($)", balance, setBalance)}
        {input("Risk per trade (%)", risk, setRisk, d && `Suggested ${d.risk_pct_range[0]} to ${d.risk_pct_range[1]}%`)}
        {input("Entry price", entry, setEntry)}
        {input("Stop (invalidation)", stop, setStop)}
        <div className="col-span-2">{input("Target (optional)", target, setTarget, d && `Blank uses ${d.min_rr} times the risk`)}</div>
      </div>
      <div aria-live="polite">
        {defaults.error && !d && <Pending what="risk defaults" error={defaults.error} />}
        {entry !== "" && entry === stop && <Notice tone="warn">Entry and stop must be different prices.</Notice>}
        {!request && <p className="text-mute">Enter an account balance, risk, entry and stop to size the position.</p>}
        {request && !current && <p className="text-mute">Calculating...</p>}
        {current?.error && <Notice tone="bad">{current.error}</Notice>}
        {r && d && (
          <>
            <p className="mb-2 text-[19px] font-semibold">{int(r.shares)} shares <span className="text-[13px] font-normal text-mute">{r.direction}</span></p>
            <Facts items={[
              ["Position value", usd(r.position_value)],
              ["Risk budget", usd(r.dollar_risk)],
              ["Risk per share", usd(r.risk_per_share, r.risk_per_share < 1 ? 4 : 2)],
              ["Risk with whole shares", usd(r.actual_risk)],
              ["Target used", price(r.target)],
              ["Potential reward at target", usd(r.potential_reward)],
              ["Reward to risk", `${num(r.rr)} to 1`],
              [`Daily loss limit (${d.daily_loss_pct_range.map((p) => pct(p, p % 1 ? 1 : 0)).join(" to ")})`, r.daily_loss_limit.map((x) => usd(x)).join(" to ")],
            ]} />
            {r.warnings.length > 0 && <ul className="mt-3 space-y-2">{r.warnings.map((w) => <li key={w}><Notice tone="warn">{w}</Notice></li>)}</ul>}
            <p className="mt-3 text-mute">Indicative arithmetic only. Gaps and slippage can lose more than the risk budget.</p>
          </>
        )}
      </div>
    </div>
  );
}
