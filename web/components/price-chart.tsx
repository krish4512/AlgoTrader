"use client";
import {
  CandlestickSeries, ColorType, createChart, HistogramSeries, LineSeries, LineStyle,
  type AutoscaleInfo, type IChartApi, type ISeriesApi, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { lineBreaks, toEtClock } from "@/lib/bars";
import { compact, price } from "@/lib/format";
import type { Bar, ChartData, Level, LinePoint, TradePlan } from "@/lib/types";

// Canvas cannot read CSS variables; these match globals.css.
const C = {
  ink: "#dde3f0", mute: "#8c98b1", line: "#1c2537", edge: "#33405c", panel: "#0b101b",
  up: "#37c88e", down: "#f0707f", acc: "#6ea6f7", upVolume: "#37c88e66", downVolume: "#f0707f66",
};
/** The EMAs are one ordered family, so they step through one hue from fast to slow. */
export const LINES = {
  vwap: { label: "VWAP", color: "#c98500" },
  ema9: { label: "EMA 9", color: "#b5d5fb" },
  ema20: { label: "EMA 20", color: "#4b96f0" },
  ema50: { label: "EMA 50", color: "#2b62ad" },
} as const;
type LineKey = keyof typeof LINES;
const LINE_KEYS = Object.keys(LINES) as LineKey[];

export const LEVEL_GROUPS = {
  prevDay: { label: "Prior day", kinds: ["pdh", "pdl"] },
  premarket: { label: "Premarket", kinds: ["pmh", "pml"] },
  openingRange: { label: "Opening range", kinds: ["orh", "orl"] },
  structure: { label: "Support / resistance", kinds: ["resistance", "support"] },
} as const;
const SHORT: Record<Level["kind"], string> = {
  pdh: "PDH", pdl: "PDL", pmh: "PMH", pml: "PML", orh: "ORH", orl: "ORL", resistance: "R", support: "S",
};

export type Layers = Record<LineKey | "volume" | keyof typeof LEVEL_GROUPS | "entry" | "invalidation" | "targets", boolean>;
export const ALL_LAYERS: Layers = {
  vwap: true, ema9: true, ema20: true, ema50: true, volume: true, prevDay: true, premarket: true,
  openingRange: true, structure: true, entry: true, invalidation: true, targets: true,
};

/** Empty bars on the right, so the price-line labels do not cover the latest candles. */
const ROOM = 11;

const at = (time: number) => toEtClock(time) as UTCTimestamp;

function linePoints(points: LinePoint[], bars: Bar[], resets: boolean) {
  const ends = lineBreaks(points, bars, resets);
  // A point's colour paints the segment that leaves it.
  return points.map((p, i) => ({ time: at(p.time), value: p.value, ...(ends[i] && { color: "transparent" }) }));
}

/** Horizontal lines for the visible levels and the selected plan. */
function priceLines(levels: Level[], plan: TradePlan | null, show: Layers) {
  const out: { price: number; title: string; color: string; lineStyle: LineStyle }[] = [];
  const add = (p: number, title: string, color: string, lineStyle: LineStyle) => out.push({ price: p, title, color, lineStyle });
  for (const [key, group] of Object.entries(LEVEL_GROUPS)) {
    if (!show[key as keyof typeof LEVEL_GROUPS]) continue;
    for (const l of levels) {
      if ((group.kinds as readonly string[]).includes(l.kind)) add(l.price, SHORT[l.kind], C.mute, LineStyle.Dotted);
    }
  }
  if (plan && show.entry) {
    add(plan.entry_low, "Entry low", C.acc, LineStyle.Solid);
    add(plan.entry_high, "Entry high", C.acc, LineStyle.Solid);
  }
  if (plan && show.invalidation) add(plan.invalidation, "Invalidation", C.down, LineStyle.Dashed);
  if (plan && show.targets) plan.targets.forEach((t, i) => add(t.price, `T${i + 1}`, C.up, LineStyle.Dashed));
  return out;
}

interface Built {
  chart: IChartApi;
  candles: ISeriesApi<"Candlestick">;
  volume: ISeriesApi<"Histogram">;
  lines: Record<LineKey, ISeriesApi<"Line">>;
}

export function PriceChart({ data, bars, levels, plan, layers }: {
  data: ChartData; bars: Bar[]; levels: Level[]; plan: TradePlan | null; layers: Layers;
}) {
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
    const line = (key: LineKey) => chart.addSeries(LineSeries, {
      color: LINES[key].color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    });
    const lines = { vwap: line("vwap"), ema9: line("ema9"), ema20: line("ema20"), ema50: line("ema50") };
    const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false }, 1);
    chart.panes()[0].setStretchFactor(4);
    chart.panes()[1].setStretchFactor(1);
    chart.subscribeCrosshairMove((e) => setHover(e.time ?? null));
    alive.current = chart;
    setBuilt({ chart, candles, volume, lines });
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

  useEffect(() => {
    if (!built || alive.current !== built.chart) return;
    for (const key of LINE_KEYS) built.lines[key].setData(linePoints(data[key], data.bars, key === "vwap"));
  }, [built, data]);

  useEffect(() => {
    if (!built || alive.current !== built.chart) return;
    for (const key of LINE_KEYS) built.lines[key].applyOptions({ visible: layers[key] });
    built.volume.applyOptions({ visible: layers.volume });
    built.chart.panes()[1]?.setStretchFactor(layers.volume ? 1 : 0.001);
  }, [built, layers]);

  useEffect(() => {
    if (!built || alive.current !== built.chart) return;
    const { candles } = built;
    const made = priceLines(levels, plan, layers).map((l) => candles.createPriceLine({
      ...l, lineWidth: 1, axisLabelVisible: true,
      ...(l.color === C.mute && { axisLabelColor: C.edge, axisLabelTextColor: C.ink }),
    }));
    // Keep the selected plan on screen even when price has moved away from it.
    const wanted = plan ? priceLines([], plan, layers).map((l) => l.price) : [];
    candles.applyOptions({
      autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
        const info = original();
        if (!info?.priceRange || !wanted.length) return info;
        const { minValue, maxValue } = info.priceRange;
        return { ...info, priceRange: { minValue: Math.min(minValue, ...wanted), maxValue: Math.max(maxValue, ...wanted) } };
      },
    });
    return () => {
      if (alive.current === built.chart) made.forEach((l) => candles.removePriceLine(l));
    };
  }, [built, levels, plan, layers]);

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
      <div ref={box} role="img" aria-label={`${data.symbol} ${data.tf}-minute candlestick chart, times in US Eastern. Key levels are listed on this page.`}
        className="h-[380px] md:h-[520px]" />
    </div>
  );
}
