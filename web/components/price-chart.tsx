"use client";
import {
  CandlestickSeries, ColorType, createChart, HistogramSeries,
  type IChartApi, type ISeriesApi, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { toEtClock } from "@/lib/bars";
import { compact, price } from "@/lib/format";
import type { Bar, ChartData } from "@/lib/types";

// Canvas cannot read CSS variables; these match globals.css.
const C = {
  ink: "#e6e8ee", mute: "#8b909c", line: "#23262e", edge: "#363a45", panel: "#121318",
  up: "#37c88e", down: "#f0707f", acc: "#6ea6f7", upVolume: "#37c88e66", downVolume: "#f0707f66",
};
/** A little room on the right, so the last candle is not pressed against the price axis. */
const ROOM = 3;

const at = (time: number) => toEtClock(time) as UTCTimestamp;

interface Built {
  chart: IChartApi;
  candles: ISeriesApi<"Candlestick">;
  volume: ISeriesApi<"Histogram">;
}

/** Candles and volume only: no indicator lines or level markers. */
export function PriceChart({ data, bars }: { data: ChartData; bars: Bar[] }) {
  const box = useRef<HTMLDivElement>(null);
  // Effects clean up in order, so the chart is already gone when the later ones do; they check this first.
  const alive = useRef<IChartApi | null>(null);
  const [built, setBuilt] = useState<Built | null>(null);
  const [hover, setHover] = useState<Time | null>(null);

  useEffect(() => {
    if (!box.current) return;
    const chart = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: C.panel }, textColor: C.mute, fontSize: 11,
        fontFamily: getComputedStyle(document.body).fontFamily,
        panes: { separatorColor: C.line, separatorHoverColor: C.edge },
      },
      grid: { vertLines: { color: C.line }, horzLines: { color: C.line } },
      crosshair: { mode: 0, vertLine: { color: C.mute, labelBackgroundColor: C.edge }, horzLine: { color: C.mute, labelBackgroundColor: C.edge } },
      rightPriceScale: { borderColor: C.line },
      timeScale: { borderColor: C.line, timeVisible: true, secondsVisible: false, rightOffset: ROOM },
      localization: { locale: "en-US" },
    });
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: C.up, downColor: C.down, wickUpColor: C.up, wickDownColor: C.down, borderVisible: false,
    });
    const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false }, 1);
    chart.panes()[0].setStretchFactor(4);
    chart.panes()[1].setStretchFactor(1);
    chart.subscribeCrosshairMove((e) => setHover(e.time ?? null));
    alive.current = chart;
    setBuilt({ chart, candles, volume });
    return () => {
      alive.current = null;
      setBuilt(null);
      chart.remove();
    };
  }, []);

  useEffect(() => {
    if (!built || alive.current !== built.chart) return;
    const decimals = (bars.at(-1)?.close ?? 1) < 1 ? 4 : 2;
    built.candles.applyOptions({ priceFormat: { type: "price", precision: decimals, minMove: 10 ** -decimals } });
    built.candles.setData(bars.map((b) => ({ ...b, time: at(b.time) })));
    built.volume.setData(bars.map((b) => ({ time: at(b.time), value: b.volume, color: b.close >= b.open ? C.upVolume : C.downVolume })));
  }, [built, bars]);

  // Start each timeframe on the most recent bars; later refreshes leave the user's zoom alone.
  const view = `${data.symbol}-${data.tf}`;
  const count = bars.length;
  const framed = useRef<{ view: string; built: Built } | null>(null);
  useEffect(() => {
    if (!built || alive.current !== built.chart || !count || (framed.current?.view === view && framed.current.built === built)) return;
    framed.current = { view, built };
    const width = box.current?.clientWidth ?? 800;
    built.chart.timeScale().setVisibleLogicalRange({ from: count - Math.round(width / 8), to: count + ROOM });
  }, [built, view, count]);

  const shown = useMemo(() => (hover === null ? undefined : bars.find((b) => at(b.time) === hover)) ?? bars.at(-1), [hover, bars]);
  return (
    <div>
      {shown && (
        <p className="flex flex-wrap gap-x-3 px-3 pt-2 text-mute">
          {(["open", "high", "low", "close"] as const).map((k) => (
            <span key={k} className="capitalize">{k} <span className="text-ink">{price(shown[k])}</span></span>
          ))}
          <span>Volume <span className="text-ink">{compact(shown.volume)}</span></span>
        </p>
      )}
      <div ref={box} role="img" aria-label={`${data.symbol} ${data.tf}-minute candlestick chart with volume, times in US Eastern`}
        className="h-[380px] md:h-[520px]" />
    </div>
  );
}
