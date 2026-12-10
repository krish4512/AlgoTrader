"use client";
import { useState } from "react";
import { isoDay, rMultiple } from "@/lib/format";
import { useMedia } from "@/lib/hooks";
import type { BacktestResult } from "@/lib/types";

const H = 260, LEFT = 44, RIGHT = 12, TOP = 22, BOTTOM = 24;

function ticks(lo: number, hi: number): number[] {
  const raw = (hi - lo) / 6 || 1;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const step = unit * ([1, 2, 2.5, 5, 10].find((m) => m * unit >= raw) ?? 10);
  const out = [];
  for (let i = Math.ceil(lo / step); i * step <= hi; i++) out.push(i * step || 0); // "|| 0" turns -0 into 0
  return out;
}

/** Cumulative result by session, with the out-of-sample stretch shaded and labelled. */
export function EquityChart({ points }: { points: BacktestResult["equity"] }) {
  const [hover, setHover] = useState<number | null>(null);
  // Drawn narrower on phones so the labels keep a readable size when scaled.
  const W = useMedia("(min-width: 768px)") ? 800 : 360;
  if (points.length < 2) return <p className="text-mute">Not enough sessions to draw a curve.</p>;

  const values = points.map((p) => p.cum_r);
  const lo = Math.min(0, ...values);
  const hi = Math.max(0, ...values) || (lo === 0 ? 1 : 0);
  const x = (i: number) => LEFT + (i / (points.length - 1)) * (W - LEFT - RIGHT);
  const y = (v: number) => TOP + ((hi - v) / (hi - lo)) * (H - TOP - BOTTOM);
  const split = points.findIndex((p) => p.out_of_sample);
  const at = hover ?? points.length - 1;
  const point = points[at];
  const move = (dir: number) => setHover(Math.min(points.length - 1, Math.max(0, at + dir)));

  return (
    <figure>
      <figcaption className="mb-1 flex flex-wrap gap-x-4" aria-live="polite">
        <span>{isoDay(point.date)}</span>
        <span className="font-semibold">{rMultiple(point.cum_r)}</span>
        <span className="text-mute">{point.out_of_sample ? "Out of sample" : "In sample"}</span>
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} className="block w-full touch-pan-y" tabIndex={0} role="img"
        aria-label={`Running total in R over ${points.length} sessions, ending at ${rMultiple(values.at(-1))}. Use the arrow keys to read each session.`}
        onKeyDown={(e) => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); move(e.key === "ArrowLeft" ? -1 : 1); } }}
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const px = ((e.clientX - box.left) / box.width) * W;
          const i = Math.round(((px - LEFT) / (W - LEFT - RIGHT)) * (points.length - 1));
          setHover(Math.min(points.length - 1, Math.max(0, i)));
        }}
        onPointerLeave={() => setHover(null)} onBlur={() => setHover(null)}>
        {split >= 0 && (
          <g>
            <rect x={x(split)} y={TOP} width={W - RIGHT - x(split)} height={H - TOP - BOTTOM} className="fill-raised" />
            <line x1={x(split)} x2={x(split)} y1={TOP} y2={H - BOTTOM} className="stroke-edge" />
            <text x={x(split) + 6} y={TOP - 7} className="fill-ink text-[12px]">Out of sample</text>
            {split > points.length / 5 && <text x={LEFT} y={TOP - 7} className="fill-mute text-[12px]">In sample</text>}
          </g>
        )}
        {ticks(lo, hi).map((t) => (
          <g key={t}>
            <line x1={LEFT} x2={W - RIGHT} y1={y(t)} y2={y(t)} className={t === 0 ? "stroke-mute" : "stroke-line"} />
            <text x={LEFT - 6} y={y(t) + 4} textAnchor="end" className="fill-mute text-[12px]">{Number(t.toFixed(2)).toLocaleString("en-US")}</text>
          </g>
        ))}
        <text x={LEFT} y={H - 6} className="fill-mute text-[12px]">{isoDay(points[0].date)}</text>
        <text x={W - RIGHT} y={H - 6} textAnchor="end" className="fill-mute text-[12px]">{isoDay(points.at(-1)?.date)}</text>
        <polyline points={points.map((p, i) => `${x(i).toFixed(1)},${y(p.cum_r).toFixed(1)}`).join(" ")}
          fill="none" strokeWidth="2" strokeLinejoin="round" className="stroke-acc" />
        {hover !== null && <line x1={x(at)} x2={x(at)} y1={TOP} y2={H - BOTTOM} className="stroke-mute" />}
        <circle cx={x(at)} cy={y(point.cum_r)} r="4" strokeWidth="2" className="fill-acc stroke-panel" />
      </svg>
    </figure>
  );
}
