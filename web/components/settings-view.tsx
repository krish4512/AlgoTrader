"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { SettingField } from "@/lib/types";
import { Notice, Panel, Pending, useAction } from "./ui";

type Draft = Record<string, string | boolean>;
const toDraft = (f: SettingField, v: SettingField["value"]) => (f.type === "boolean" ? Boolean(v) : String(v));

function problem(f: SettingField, v: string | boolean): string | null {
  if (typeof v === "boolean") return null;
  const n = Number(v);
  if (v.trim() === "" || !Number.isFinite(n)) return "Enter a number.";
  if (f.type === "integer" && !Number.isInteger(n)) return "Enter a whole number.";
  if (f.min !== null && n < f.min) return `Enter ${f.min} or more.`;
  if (f.max !== null && n > f.max) return `Enter ${f.max} or less.`;
  return null;
}

function Setting({ field: f, value, onChange }: { field: SettingField; value: string | boolean; onChange: (v: string | boolean) => void }) {
  const issue = problem(f, value);
  const changed = value !== toDraft(f, f.default);
  const id = `setting-${f.key}`;
  return (
    <div className="grid gap-x-4 gap-y-1 border-b border-line px-3 py-2 last:border-0 sm:grid-cols-[1fr_120px_150px] sm:items-center">
      <div>
        <label htmlFor={id} className="font-medium">{f.label}</label>
        <p id={`${id}-help`} className="max-w-[70ch] text-mute">{f.help}</p>
      </div>
      <div>
        {typeof value === "boolean" ? (
          <input id={id} type="checkbox" aria-describedby={`${id}-help`} checked={value} onChange={(e) => onChange(e.target.checked)} />
        ) : (
          <input id={id} type="number" className="field" aria-describedby={`${id}-help`} aria-invalid={issue !== null} step={f.type === "integer" ? 1 : "any"}
            min={f.min ?? undefined} max={f.max ?? undefined} value={value} onChange={(e) => onChange(e.target.value)} />
        )}
        {issue && <p className="text-[12px] text-down">{issue}</p>}
      </div>
      <div className="text-mute">
        Default {typeof f.default === "boolean" ? (f.default ? "on" : "off") : f.default.toLocaleString("en-US", { maximumFractionDigits: 10 })}
        {changed && <button type="button" className="link ml-2" aria-label={`Reset ${f.label}`} onClick={() => onChange(toDraft(f, f.default))}>Reset</button>}
      </div>
    </div>
  );
}

function SettingsForm({ fields, onSaved }: { fields: SettingField[]; onSaved: (f: SettingField[]) => void }) {
  const [draft, setDraft] = useState<Draft>(() => Object.fromEntries(fields.map((f) => [f.key, toDraft(f, f.value)])));
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  const update = (next: Draft) => { setSaved(false); setDraft(next); };
  const dirty = fields.filter((f) => draft[f.key] !== toDraft(f, f.value));
  const invalid = fields.some((f) => problem(f, draft[f.key]) !== null);
  const groups = [...new Set(fields.map((f) => f.group))];
  const save = () =>
    run(async () => {
      const body = Object.fromEntries(dirty.map((f) => [f.key, f.type === "boolean" ? draft[f.key] : Number(draft[f.key])]));
      const next = await api<SettingField[]>("/settings", "PUT", body);
      onSaved(next);
      setDraft(Object.fromEntries(next.map((f) => [f.key, toDraft(f, f.value)])));
      setSaved(true);
    });
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
      {groups.map((g) => (
        <Panel key={g} title={g} pad={false}>
          {fields.filter((f) => f.group === g).map((f) => (
            <Setting key={f.key} field={f} value={draft[f.key]} onChange={(v) => update({ ...draft, [f.key]: v })} />
          ))}
        </Panel>
      ))}
      <div className="sticky bottom-14 z-10 space-y-2 border border-edge bg-raised p-3 md:bottom-0">
        {error && <Notice tone="bad">Could not save. {error}</Notice>}
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={busy || invalid || !dirty.length}>Save settings</button>
          <button type="button" className="btn" disabled={busy || !dirty.length}
            onClick={() => update(Object.fromEntries(fields.map((f) => [f.key, toDraft(f, f.value)])))}>Discard changes</button>
          <button type="button" className="btn" disabled={busy}
            onClick={() => update(Object.fromEntries(fields.map((f) => [f.key, toDraft(f, f.default)])))}>Reset all to defaults</button>
          <span role="status" className="text-mute">
            {dirty.length ? `${dirty.length} unsaved ${dirty.length === 1 ? "change" : "changes"}` : saved ? "Settings saved." : ""}
          </span>
        </div>
      </div>
    </form>
  );
}

export function SettingsView() {
  const { data, error, set } = useApi<SettingField[]>("/settings");
  return (
    <div className="max-w-4xl">
      <h1 className="mb-4">Settings</h1>
      {data ? <SettingsForm fields={data} onSaved={set} /> : <Pending what="settings" error={error} />}
    </div>
  );
}
