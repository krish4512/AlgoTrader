import assert from "node:assert/strict";
import { test } from "node:test";
import { backoffMs, dataAsOf, feedBadge, mergeAlerts, mergeQuote, mergeQuotes, newestScan, pruneQuotes } from "../lib/live.ts";
import type { Alert, ScanPayload, Status, StockRow } from "../lib/types.ts";

const T1 = "2026-12-08T15:00:00Z", T2 = "2026-12-08T15:00:30.5+00:00", T3 = "2026-12-08T15:01:00Z";
const row = { symbol: "A", price: 10, price_time: T2, change_pct: 1, spread_pct: null, vwap: 10, vwap_dist_pct: 0 } as StockRow;

test("backoff grows from 1s to 30s with jitter", () => {
  assert.equal(backoffMs(0, 0), 1000);
  assert.equal(backoffMs(0, 1), 1000);
  assert.deepEqual([backoffMs(3, 0), backoffMs(3, 1)], [4000, 8000]);
  assert.deepEqual([backoffMs(50, 0), backoffMs(50, 1)], [15_000, 30_000]);
});

test("quotes update a row only when newer, and VWAP distance follows the price", () => {
  const next = mergeQuote(row, { price: 11, price_time: T3 });
  assert.equal(next.price, 11);
  assert.equal(next.change_pct, 1);
  assert.ok(Math.abs(next.vwap_dist_pct! - 10) < 1e-9);
  assert.equal(mergeQuote(row, { price: 9, price_time: T1 }), row);
  assert.equal(mergeQuote(row, undefined), row);
  assert.equal(mergeQuote(row, { spread_pct: 0.1 }).price, 10);
});

test("partial quotes accumulate and are dropped once a scan catches up", () => {
  const quotes = mergeQuotes({ A: { price: 11, price_time: T1 } }, { A: { spread_pct: 0.2 }, B: { price: 5, price_time: T3 } });
  assert.deepEqual(quotes.A, { price: 11, price_time: T1, spread_pct: 0.2 });
  assert.deepEqual(Object.keys(pruneQuotes(quotes, [row])), ["B"]);
  assert.deepEqual(Object.keys(pruneQuotes({ A: { price: 11, price_time: T3 } }, [row])), ["A"]);
});

test("a late REST scan cannot replace a newer one, but a restarted backend can", () => {
  const scan = (seq: number, generated_at: string | null) => ({ seq, generated_at, as_of: generated_at }) as ScanPayload;
  const newer = scan(9, T3);
  assert.equal(newestScan(newer, scan(8, T1)), newer);
  assert.equal(newestScan(scan(9, T1), scan(1, T3)).seq, 1);
  assert.equal(dataAsOf(scan(1, T1), { A: { price_time: T3 } }), T3);
  assert.equal(dataAsOf(scan(1, T3), { A: { price_time: T1 } }), T3);
  assert.equal(dataAsOf(null, {}), null);
});

test("alerts are deduplicated by id, newest first", () => {
  const a = (id: number) => ({ id }) as Alert;
  assert.deepEqual(mergeAlerts([a(3), a(1)], [a(2), a(3)]).map((x) => x.id), [3, 2, 1]);
  assert.equal(mergeAlerts([], [a(1), a(2), a(3)], 2).length, 2);
});

test("the feed badge never overstates the data", () => {
  const badge = (feed: object, kind = "alpaca", conn: "live" | "lost" = "live") =>
    feedBadge({ source: { kind }, feed: { name: "sip", label: "", detail: "", mode: "realtime", consolidated: true, delay_minutes: 0, ...feed } } as Status, conn).text;
  assert.equal(badge({}), "REAL-TIME CONSOLIDATED");
  assert.equal(badge({ name: "iex", consolidated: false }), "REAL-TIME IEX ONLY");
  assert.equal(badge({ mode: "delayed", delay_minutes: 15 }), "DELAYED 15 MIN");
  assert.equal(badge({ mode: "unavailable" }), "UNAVAILABLE");
  assert.equal(badge({}, "simulated"), "SIMULATED");
  assert.equal(badge({}, "alpaca", "lost"), "DISCONNECTED");
  assert.equal(feedBadge(null, "connecting").text, "CONNECTING");
});
