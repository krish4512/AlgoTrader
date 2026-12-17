"use client";
import Link from "next/link";
import { useSyncExternalStore } from "react";
import { IMPACTS, byDay, filterEvents, until, upcoming } from "@/lib/calendar";
import { hmET, stampET } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import type { CalendarEvent, EconCalendar } from "@/lib/types";
import { Badge, Notice, Panel, Pending } from "./ui";

const REFRESH_MS = 10 * 60_000;
const DEFAULT_CURRENCIES = ["USD"];
const DEFAULT_IMPACTS = ["High", "Medium"];
const TONE = { High: "bad", Medium: "warn", Low: "mute", Holiday: "info" } as const;

function Impact({ impact }: { impact: string }) {
  return <Badge tone={TONE[impact as keyof typeof TONE] ?? "mute"}>{impact}</Badge>;
}

/** The current minute, re-rendering when it changes. Prerendering sees 0 and the client fills in the time. */
const everyMinute = (notify: () => void) => {
  const t = setInterval(notify, 10_000);
  return () => clearInterval(t);
};
const useNow = () => useSyncExternalStore(everyMinute, () => Math.floor(Date.now() / 60_000) * 60_000, () => 0);

function Toggle({ label, on, onClick }: { label: string; on: boolean; onClick: () => void }) {
  return <button type="button" className="seg -ml-px mb-1 first:ml-0" aria-pressed={on} onClick={onClick}>{label}</button>;
}
const flip = (list: string[], x: string) => (list.includes(x) ? list.filter((y) => y !== x) : [...list, x]);

export function CalendarView() {
  const { data, error } = useApi<EconCalendar>("/calendar", REFRESH_MS);
  const [currencies, setCurrencies] = useStored<string[]>("calendar.currencies", DEFAULT_CURRENCIES);
  const [impacts, setImpacts] = useStored<string[]>("calendar.impacts", DEFAULT_IMPACTS);
  const now = useNow();
  if (!data) return <><h1 className="mb-4">Economic calendar</h1><Pending what="the economic calendar" error={error} /></>;
  const all = [...new Set(data.events.map((e) => e.country))].sort();
  const shown = filterEvents(data.events, currencies, impacts);
  const next = upcoming(shown, now)[0];
  return (
    <div className="max-w-5xl">
      <h1>Economic calendar</h1>
      <p className="mb-4 max-w-[75ch] text-mute">
        Scheduled releases this week. High-impact US events (CPI, jobs, Fed decisions) often move the whole market around the
        release time. Times are New York time.
      </p>
      {(data.stale || error) && <div className="mb-4"><Notice tone="warn">{data.note ?? `Could not refresh. ${error}`}</Notice></div>}
      <Panel title="Filters">
        <div className="space-y-2">
          <div role="group" aria-label="Currencies" className="flex flex-wrap items-center gap-x-2">
            <span className="mr-1 w-20 text-mute">Currency</span>
            <div className="flex flex-wrap">{all.map((c) => <Toggle key={c} label={c} on={currencies.includes(c)} onClick={() => setCurrencies(flip(currencies, c))} />)}</div>
          </div>
          <div role="group" aria-label="Impact" className="flex flex-wrap items-center gap-x-2">
            <span className="mr-1 w-20 text-mute">Impact</span>
            <div className="flex flex-wrap">{IMPACTS.map((i) => <Toggle key={i} label={i} on={impacts.includes(i)} onClick={() => setImpacts(flip(impacts, i))} />)}</div>
          </div>
          <p className="text-[12px] text-mute">Nothing selected in a row means all of them.</p>
        </div>
      </Panel>
      {next && (
        <div className="mt-4"><Notice tone="info">
          Next: <b>{next.country} {next.title}</b> at {hmET(next.at)} ET ({until(next.at, now)}){next.forecast && `, forecast ${next.forecast}`}
        </Notice></div>
      )}
      <div className="mt-4 space-y-4">
        {byDay(shown).map((d) => (
          <Panel key={d.key} title={d.label} pad={false}>
            <table className="w-full text-left">
              <thead className="text-[12px] text-mute">
                <tr><th className="w-16 px-3 py-1 font-normal">Time</th><th className="w-14 font-normal">Cur.</th><th className="w-20 font-normal">Impact</th>
                  <th className="font-normal">Event</th><th className="w-20 pr-3 text-right font-normal">Forecast</th><th className="w-20 pr-3 text-right font-normal">Previous</th></tr>
              </thead>
              <tbody>{d.events.map((e) => <Row key={`${e.at}${e.country}${e.title}`} e={e} past={Date.parse(e.at) < now} />)}</tbody>
            </table>
          </Panel>
        ))}
        {!shown.length && <p className="text-mute">No events match these filters this week.</p>}
      </div>
      <p className="mt-4 text-[12px] text-mute">Source: {data.source} Updated {stampET(data.fetched_at)}.</p>
    </div>
  );
}

function Row({ e, past }: { e: CalendarEvent; past: boolean }) {
  return (
    <tr className={`border-t border-line ${past ? "text-mute" : ""}`}>
      <td className="px-3 py-1.5 tabular-nums">{hmET(e.at)}</td>
      <td>{e.country}</td>
      <td><Impact impact={e.impact} /></td>
      <td className="py-1.5">{e.title}</td>
      <td className="pr-3 text-right tabular-nums">{e.forecast ?? <span className="text-mute">-</span>}</td>
      <td className="pr-3 text-right tabular-nums">{e.previous ?? <span className="text-mute">-</span>}</td>
    </tr>
  );
}

/** Dashboard panel: the next few high-impact US releases. */
export function UpcomingEvents({ limit = 6, title = "Upcoming US high-impact events" }: { limit?: number; title?: string }) {
  const { data, error } = useApi<EconCalendar>("/calendar", REFRESH_MS);
  const now = useNow();
  const list = data ? upcoming(filterEvents(data.events, ["USD"], ["High"]), now).slice(0, limit) : [];
  return (
    <Panel title={title} aside={<Link href="/calendar" className="link">Full week</Link>}>
      {!data && <Pending what="the economic calendar" error={error} />}
      {data && !list.length && <p className="text-mute">No more high-impact US releases this week.</p>}
      <ul className="space-y-1.5">
        {list.map((e) => (
          <li key={`${e.at}${e.title}`} className="flex justify-between gap-3">
            <span>{e.title}{e.forecast && <span className="text-mute"> (f/c {e.forecast})</span>}</span>
            <span className="shrink-0 text-mute tabular-nums">{stampET(e.at).replace(/:00 ET$/, " ET")} · {until(e.at, now)}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
