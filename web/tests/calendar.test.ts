import assert from "node:assert/strict";
import { test } from "node:test";
import { byDay, filterEvents, until, upcoming } from "../lib/calendar.ts";
import type { CalendarEvent } from "../lib/types.ts";

const ev = (title: string, at: string, country = "USD", impact = "High"): CalendarEvent =>
  ({ title, at, country, impact, forecast: null, previous: null });
const E = [ev("CPI", "2026-12-10T13:30:00Z"), ev("ECB", "2026-12-10T13:15:00Z", "EUR"), ev("Claims", "2026-12-11T13:30:00Z", "USD", "Medium"),
  ev("Late", "2026-12-11T03:30:00Z")];

test("filters treat an empty selection as everything", () => {
  assert.deepEqual(filterEvents(E, ["USD"], ["High"]).map((e) => e.title), ["CPI", "Late"]);
  assert.equal(filterEvents(E, [], []).length, 4);
});

test("days follow New York time, not UTC", () => {
  const days = byDay(E);
  // 03:30 UTC on the 11th is 22:30 on the 10th in New York
  assert.deepEqual(days.map((d) => [d.key, d.events.map((e) => e.title)]),
    [["2026-12-10", ["ECB", "CPI", "Late"]], ["2026-12-11", ["Claims"]]]);
  assert.match(days[0].label, /Thursday, Dec 10/);
});

test("upcoming and countdown", () => {
  const now = Date.parse("2026-12-10T13:20:00Z");
  assert.deepEqual(upcoming(E, now).map((e) => e.title), ["CPI", "Late", "Claims"]);
  assert.equal(until("2026-12-10T13:30:00Z", now), "in 10m");
  assert.equal(until("2026-12-10T15:25:00Z", now), "in 2h 05m");
  assert.equal(until("2026-12-12T16:20:00Z", now), "in 2d 3h");
  assert.equal(until("2026-12-10T13:00:00Z", now), "now");
});
