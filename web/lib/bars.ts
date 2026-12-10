/** Candle helpers for the analysis chart. Times are unix seconds (UTC) at the bar's start. */
import type { Bar, LinePoint } from "./types";

/** Insert a bar or replace the one with the same start time. Input must be sorted. */
export function upsertBar(bars: Bar[], bar: Bar): Bar[] {
  let i = bars.length;
  while (i > 0 && bars[i - 1].time > bar.time) i--;
  const replace = i > 0 && bars[i - 1].time === bar.time;
  return [...bars.slice(0, replace ? i - 1 : i), bar, ...bars.slice(i)];
}

/** Roll sorted 1-minute bars into `minutes`-long bars aligned to the clock. */
export function aggregate(bars: Bar[], minutes: number): Bar[] {
  const size = minutes * 60;
  const out: Bar[] = [];
  for (const b of bars) {
    const time = Math.floor(b.time / size) * size;
    const last = out.at(-1);
    if (last?.time === time) {
      last.high = Math.max(last.high, b.high);
      last.low = Math.min(last.low, b.low);
      last.close = b.close;
      last.volume += b.volume;
    } else {
      out.push({ ...b, time });
    }
  }
  return out;
}

/**
 * Extend server candles with live minutes. The last server candle may still be forming, so it is
 * rebuilt from minutes, but only when the minutes cover it from the start.
 */
export function extendWithMinutes(bars: Bar[], minutes: Bar[], tf: number): Bar[] {
  const last = bars.at(-1);
  if (!last) return aggregate(minutes, tf);
  const from = minutes.length && minutes[0].time <= last.time ? last.time : last.time + tf * 60;
  const tail = aggregate(minutes.filter((m) => m.time >= from), tf);
  return tail.length ? [...bars.filter((b) => b.time < tail[0].time), ...tail] : bars;
}

const parts = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", hourCycle: "h23",
  year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
});
const offsets = new Map<number, number>();

/** The chart library only knows UTC: shift a time so its "UTC" reading is New York wall-clock time. */
export function toEtClock(time: number): number {
  const hour = Math.floor(time / 3600);
  let offset = offsets.get(hour);
  if (offset === undefined) {
    const at = hour * 3600;
    const p = Object.fromEntries(parts.formatToParts(at * 1000).map((x) => [x.type, Number(x.value)]));
    offset = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) / 1000 - at;
    offsets.set(hour, offset);
  }
  return time + offset;
}

/**
 * For each point, whether the line should stop there. It stops where the next bars have no value (an
 * indicator that ignores extended hours) and, with `resets`, at the end of each ET session.
 */
export function lineBreaks(points: LinePoint[], bars: Bar[], resets: boolean): boolean[] {
  const index = new Map(bars.map((b, i) => [b.time, i]));
  const day = (p: LinePoint) => Math.floor(toEtClock(p.time) / 86_400);
  return points.map((p, i) => {
    const next = points[i + 1];
    if (!next) return false;
    return index.get(next.time)! - index.get(p.time)! > 1 || (resets && day(next) !== day(p));
  });
}
