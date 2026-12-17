/** Pure helpers for the economic calendar page. */
import type { CalendarEvent } from "./types";

export const IMPACTS = ["High", "Medium", "Low", "Holiday"] as const;

const dayKeyFmt = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" });
const dayLabelFmt = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", weekday: "long", month: "short", day: "numeric" });

export function filterEvents(events: CalendarEvent[], currencies: string[], impacts: string[]): CalendarEvent[] {
  // An empty selection means "everything", so a cleared filter never shows a blank page.
  return events.filter((e) =>
    (!currencies.length || currencies.includes(e.country)) && (!impacts.length || impacts.includes(e.impact)));
}

/** Events grouped by New York calendar day, in time order. */
export function byDay(events: CalendarEvent[]): { key: string; label: string; events: CalendarEvent[] }[] {
  const out = new Map<string, { key: string; label: string; events: CalendarEvent[] }>();
  for (const e of [...events].sort((a, b) => Date.parse(a.at) - Date.parse(b.at))) {
    const d = new Date(e.at);
    const key = dayKeyFmt.format(d);
    if (!out.has(key)) out.set(key, { key, label: dayLabelFmt.format(d), events: [] });
    out.get(key)!.events.push(e);
  }
  return [...out.values()];
}

/** The first event at or after `now`. Several events can share that time; all of them are "next". */
export function upcoming(events: CalendarEvent[], now: number): CalendarEvent[] {
  return events.filter((e) => Date.parse(e.at) >= now).sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
}

/** "in 2h 05m", "in 3d 4h", or "now" within a minute. */
export function until(iso: string, now: number): string {
  const m = Math.round((Date.parse(iso) - now) / 60_000);
  if (m <= 0) return "now";
  if (m < 60) return `in ${m}m`;
  if (m < 1440) return `in ${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
  return `in ${Math.floor(m / 1440)}d ${Math.floor((m % 1440) / 60)}h`;
}
