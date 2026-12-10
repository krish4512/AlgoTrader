import assert from "node:assert/strict";
import { test } from "node:test";
import * as f from "../lib/format.ts";

test("missing values are n/a, and zero stays zero", () => {
  for (const fn of [f.int, f.price, f.usd, f.signedPct, f.pct, f.times, f.rMultiple, f.compact, f.usdCompact]) {
    assert.equal(fn(null), "n/a");
    assert.equal(fn(NaN), "n/a");
    assert.notEqual(fn(0), "n/a");
  }
  assert.equal(f.range(null, f.rMultiple), "n/a");
  assert.equal(f.stampET(null), "n/a");
  assert.equal(f.stampET("garbage"), "n/a");
});

test("numbers", () => {
  assert.equal(f.price(1234.5), "1,234.50");
  assert.equal(f.price(0.1234), "0.1234");
  assert.equal(f.signedPct(1.234), "+1.23%");
  assert.equal(f.signedPct(-1.5), "-1.50%");
  assert.equal(f.signedPct(0.001), "0.00%");
  assert.equal(f.usd(-12.5), "-$12.50");
  assert.equal(f.usdCompact(2_450_000_000), "$2.45B");
  assert.equal(f.times(3.456), "3.46x");
});

test("times are shown in New York, with the date when it is not today", () => {
  const now = new Date("2026-12-08T20:00:00Z");
  assert.equal(f.stampET("2026-12-08T19:45:02Z", now), "14:45:02 ET");
  assert.equal(f.stampET("2026-12-07T21:00:00Z", now), "Dec 7, 16:00:00 ET");
  assert.equal(f.hmET("2026-07-01T13:30:00Z"), "09:30"); // daylight time
  assert.equal(f.isoDay("2026-12-08"), "Dec 8, 2026");
});

test("threshold lists", () => {
  assert.deepEqual(f.parseNumberList("2, 3.5 5"), [2, 3.5, 5]);
  assert.deepEqual(f.parseNumberList(""), []);
  assert.equal(f.parseNumberList("2, x"), null);
});
