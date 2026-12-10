import assert from "node:assert/strict";
import { test } from "node:test";
import { filterRows, NO_FILTERS, nextSort, sortRows } from "../lib/table.ts";
import type { StockRow } from "../lib/types.ts";

const row = (symbol: string, over: Partial<StockRow> = {}) =>
  ({ symbol, name: `${symbol} Inc`, price: 10, rvol: null, score: null, priority: null, signals: [], catalyst: { status: "none", count: 0 }, ...over }) as StockRow;
const symbols = (rows: StockRow[]) => rows.map((r) => r.symbol).join("");

test("nulls sort last in both directions and zero is a value", () => {
  const rows = [row("A"), row("B", { rvol: 2 }), row("C", { rvol: 0 }), row("D"), row("E", { rvol: 5 })];
  assert.equal(symbols(sortRows(rows, { key: "rvol", dir: "desc" })), "EBCAD");
  assert.equal(symbols(sortRows(rows, { key: "rvol", dir: "asc" })), "CBEAD");
  assert.equal(symbols(sortRows(rows, null)), "ABCDE");
});

test("unavailable news sorts after no news", () => {
  const news = (status: string, count: number) => ({ catalyst: { status, count } }) as Partial<StockRow>;
  const rows = [row("A", news("unavailable", 0)), row("B", news("none", 0)), row("C", news("found", 2))];
  assert.equal(symbols(sortRows(rows, { key: "news", dir: "desc" })), "CBA");
  assert.equal(symbols(sortRows(rows, { key: "news", dir: "asc" })), "BCA");
});

test("header clicks cycle: first direction, reversed, back to rank", () => {
  const one = nextSort(null, "score");
  assert.deepEqual(one, { key: "score", dir: "desc" });
  const two = nextSort(one, "score");
  assert.deepEqual(two, { key: "score", dir: "asc" });
  assert.equal(nextSort(two, "score"), null);
  assert.deepEqual(nextSort(two, "symbol"), { key: "symbol", dir: "asc" });
});

test("filters", () => {
  const signal = (strategy: string, direction: string) => ({ strategy, direction }) as StockRow["signals"][number];
  const rows = [
    row("AAA", { score: 80, rvol: 3, priority: "high", signals: [signal("momentum", "bullish"), signal("vwap", "bearish")] }),
    row("BBB", { score: 50, rvol: null, catalyst: { status: "found", count: 1 } as StockRow["catalyst"] }),
  ];
  const run = (patch: object, strategy?: "vwap") => symbols(filterRows(rows, { ...NO_FILTERS, ...patch }, strategy));
  assert.equal(run({}), "AAABBB");
  assert.equal(run({ text: " bbb i" }), "BBB");
  assert.equal(run({ minScore: 60 }), "AAA");
  assert.equal(run({ minRvol: 0 }), "AAA"); // an unknown value cannot meet a minimum
  assert.equal(run({ news: true }), "BBB");
  assert.equal(run({ priority: "high" }), "AAA");
  assert.equal(run({ direction: "bearish" }), "");
  assert.equal(run({ direction: "bearish" }, "vwap"), "AAA"); // uses that scanner's signal
});
