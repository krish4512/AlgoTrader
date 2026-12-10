import assert from "node:assert/strict";
import { test } from "node:test";
import { aggregate, extendWithMinutes, lineBreaks, toEtClock, upsertBar } from "../lib/bars.ts";
import type { Bar } from "../lib/types.ts";

const OPEN = Date.UTC(2026, 11, 8, 14, 30) / 1000; // 09:30 ET
const bar = (minute: number, close: number, volume = 10): Bar =>
  ({ time: OPEN + minute * 60, open: close - 1, high: close + 2, low: close - 2, close, volume });

test("1-minute bars roll into 5 and 15 minutes aligned to the open", () => {
  const minutes = Array.from({ length: 17 }, (_, i) => bar(i, 100 + i));
  const five = aggregate(minutes, 5);
  assert.deepEqual(five.map((b) => (b.time - OPEN) / 60), [0, 5, 10, 15]);
  assert.deepEqual(five[0], { time: OPEN, open: 99, high: 106, low: 98, close: 104, volume: 50 });
  assert.deepEqual(aggregate(minutes, 15).map((b) => b.volume), [150, 20]);
  assert.equal(minutes[0].volume, 10, "input is not modified");
});

test("a repeated minute replaces the earlier one", () => {
  const bars = [bar(0, 100), bar(1, 101)];
  assert.deepEqual(upsertBar(bars, bar(1, 105)).map((b) => b.close), [100, 105]);
  assert.deepEqual(upsertBar(bars, bar(2, 102)).map((b) => b.close), [100, 101, 102]);
  assert.deepEqual(upsertBar([bar(0, 100), bar(2, 102)], bar(1, 101)).map((b) => b.close), [100, 101, 102]);
});

test("the forming candle is rebuilt without double counting volume", () => {
  const minutes = [0, 1, 2, 3, 4, 5, 6].map((i) => bar(i, 100 + i));
  const server = aggregate(minutes, 5);
  const next = extendWithMinutes(server, upsertBar(minutes, bar(6, 120, 30)), 5);
  assert.equal(next.length, 2);
  assert.equal(next[1].volume, 40);
  assert.equal(next[1].close, 120);
  // Minutes that start mid-candle cannot rebuild it, only add later ones.
  const partial = extendWithMinutes(server, [bar(7, 130), bar(10, 140)], 5);
  assert.deepEqual(partial.map((b) => b.close), [104, 106, 140]);
});

test("chart clock follows New York across daylight saving", () => {
  const hour = (t: number) => new Date(toEtClock(t) * 1000).getUTCHours();
  assert.equal(hour(Date.UTC(2026, 11, 8, 14, 30) / 1000), 9);
  assert.equal(hour(Date.UTC(2026, 6, 8, 13, 30) / 1000), 9);
});

test("lines stop at a session reset and where bars have no value", () => {
  // 18:00 and 20:00 ET on one day (the second is already tomorrow in UTC), then 10:00 ET the next day.
  const bars = [23, 25, 39].map((h) => ({ ...bar(0, 100), time: Date.UTC(2026, 11, 8, h) / 1000 }));
  const points = bars.map((b) => ({ time: b.time, value: 1 }));
  assert.deepEqual(lineBreaks(points, bars, true), [false, true, false]);
  assert.deepEqual(lineBreaks(points, bars, false), [false, false, false]);
  assert.deepEqual(lineBreaks([points[0], points[2]], bars, false), [true, false]);
});
