"use client";
import { useState, useSyncExternalStore } from "react";
import { api } from "@/lib/api";
import { parseNumberList } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import type { AlertConfig, AlertRule } from "@/lib/types";
import { AlertList } from "./alert-list";
import { NOTIFY_KEY, useLive } from "./live-provider";
import { Check, Field, Notice, Panel, Pending, useAction } from "./ui";

const SCOPES: Record<AlertConfig["scope"], string> = {
  candidates: "Top candidates only",
  watchlist: "My watchlists only",
  all: "Every stock passing a scanner, plus my watchlists",
};

type Draft = Omit<AlertRule, "cooldown_minutes" | "thresholds"> & { cooldown: string; thresholds: string | null };

function ConfigForm({ initial, onSaved }: { initial: AlertConfig; onSaved: (c: AlertConfig) => void }) {
  const [scope, setScope] = useState(initial.scope);
  const [rules, setRules] = useState<Draft[]>(() =>
    initial.rules.map(({ cooldown_minutes, thresholds, ...r }) => ({
      ...r, cooldown: String(cooldown_minutes), thresholds: thresholds?.join(", ") ?? null,
    })),
  );
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  const badCooldown = (r: Draft) => r.cooldown.trim() === "" || !(Number(r.cooldown) >= 0);
  const badThresholds = (r: Draft) => r.thresholds !== null && !parseNumberList(r.thresholds)?.length;
  const invalid = rules.some((r) => badCooldown(r) || badThresholds(r));
  const edit = (key: string, patch: Partial<Draft>) => {
    setSaved(false);
    setRules(rules.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  };
  const save = () =>
    run(async () => {
      const body: AlertConfig = {
        scope,
        rules: rules.map(({ cooldown, thresholds, ...r }) => ({
          ...r, cooldown_minutes: Number(cooldown), thresholds: thresholds === null ? null : parseNumberList(thresholds),
        })),
      };
      onSaved(await api<AlertConfig>("/alerts/config", "PUT", body));
      setSaved(true);
    });
  return (
    <form onSubmit={(e) => { e.preventDefault(); save(); }}>
      <div className="p-3">
        <Field label="Alert me about">
          <select className="field" value={scope} onChange={(e) => { setSaved(false); setScope(e.target.value as AlertConfig["scope"]); }}>
            {Object.entries(SCOPES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </Field>
      </div>
      <ul className="border-t border-line">
        {rules.map((r) => (
          <li key={r.key} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line px-3 py-1.5">
            <div className="flex-1 basis-40"><Check label={r.label} checked={r.enabled} onChange={(enabled) => edit(r.key, { enabled })} /></div>
            <div className="ml-auto flex flex-wrap justify-end gap-x-4 gap-y-1">
              {r.thresholds !== null && (
                <label className="flex items-center gap-2 text-mute">Thresholds
                  <input className="field w-24! text-ink" value={r.thresholds} aria-invalid={badThresholds(r)} title="Numbers separated by commas"
                    onChange={(e) => edit(r.key, { thresholds: e.target.value })} />
                </label>
              )}
              <label className="flex items-center gap-2 text-mute">Cooldown
                <input type="number" min="0" className="field w-18! text-ink" value={r.cooldown} aria-invalid={badCooldown(r)}
                  onChange={(e) => edit(r.key, { cooldown: e.target.value })} />
                min
              </label>
            </div>
          </li>
        ))}
      </ul>
      <div className="space-y-2 p-3">
        {invalid && <p className="text-down">Thresholds need numbers separated by commas, and cooldowns need 0 or more minutes.</p>}
        {error && <Notice tone="bad">Could not save. {error}</Notice>}
        <div className="flex items-center gap-3">
          <button className="btn btn-primary" disabled={busy || invalid}>Save alert rules</button>
          <span role="status" className="text-mute">{saved ? "Alert rules saved." : ""}</span>
        </div>
      </div>
    </form>
  );
}

function BrowserNotifications() {
  const [enabled, setEnabled] = useStored(NOTIFY_KEY, false);
  const [, rerender] = useState(0);
  const permission = useSyncExternalStore(
    () => () => {},
    () => ("Notification" in window ? Notification.permission : "unsupported"),
    () => "default",
  );
  if (permission === "unsupported") return <p className="text-mute">This browser does not support notifications. Alerts still appear inside the app.</p>;
  if (permission === "denied") return <p className="text-mute">Notifications are blocked for this site. Allow them in the browser&apos;s site settings. Alerts still appear inside the app.</p>;
  if (permission === "granted") {
    return <Check label="Show browser notifications on this device while the scanner is open" checked={enabled} onChange={setEnabled} />;
  }
  return (
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" className="btn" onClick={async () => {
        if ((await Notification.requestPermission()) === "granted") setEnabled(true);
        rerender((n) => n + 1);
      }}>Allow browser notifications</button>
      <span className="text-mute">Alerts always appear inside the app.</span>
    </div>
  );
}

export function AlertsView() {
  const { alerts } = useLive();
  const { data, error, set } = useApi<AlertConfig>("/alerts/config");
  return (
    <>
      <h1 className="mb-4">Alerts</h1>
      <div className="grid items-start gap-4 lg:grid-cols-[1fr_minmax(0,480px)]">
        <Panel title="Alert history" aside={<span className="text-mute">Newest first</span>} pad={false}><AlertList alerts={alerts} /></Panel>
        <div className="min-w-0 space-y-4">
          <Panel title="Browser notifications"><BrowserNotifications /></Panel>
          <Panel title="Alert rules" pad={false}>
            {data ? <ConfigForm initial={data} onSaved={set} /> : <div className="p-3"><Pending what="alert rules" error={error} /></div>}
          </Panel>
        </div>
      </div>
    </>
  );
}
