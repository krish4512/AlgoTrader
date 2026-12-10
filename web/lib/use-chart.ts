"use client";
import { useEffect, useMemo, useState } from "react";
import { useLive } from "@/components/live-provider";
import { extendWithMinutes, upsertBar } from "./bars";
import { useApi } from "./hooks";
import type { Bar, ChartData } from "./types";

const REFRESH_MS = 60_000;

/**
 * Candles that follow the stream. Indicator lines come from the backend and refresh each minute;
 * streamed 1-minute bars extend the candles in between.
 */
export function useChart(symbol: string, tf: ChartData["tf"]) {
  const { onBar } = useLive();
  const path = `/stocks/${encodeURIComponent(symbol)}/chart`;
  const { data, error } = useApi<ChartData>(`${path}?tf=${tf}`, REFRESH_MS);
  // Rolling minutes into 5 or 15 needs every minute of the candle that is still forming.
  const minute = useApi<ChartData>(tf === 1 ? null : `${path}?tf=1`, REFRESH_MS);
  const [live, setLive] = useState<Bar[]>([]);

  useEffect(
    () => onBar((s, bar) => {
      if (s === symbol) setLive((bars) => upsertBar(bars, bar).slice(-120));
    }),
    [onBar, symbol],
  );

  const base = tf === 1 ? data?.bars : minute.data?.bars;
  const bars = useMemo(() => {
    if (!data || !base) return data?.bars ?? [];
    const from = base.at(-1)?.time ?? 0;
    const minutes = live.filter((b) => b.time >= from).reduce(upsertBar, base);
    return tf === 1 ? minutes : extendWithMinutes(data.bars, minutes, tf);
  }, [data, base, live, tf]);
  return { data, bars, error };
}
