"use client";
import { useState } from "react";
import { stampET } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Article, MarketNews as MarketNewsDoc, NewsSource } from "@/lib/types";
import { Badge, Panel, Pending } from "./ui";

const FIRST = 10;
const PROVIDERS: Record<Article["provider"], string> = { sec: "SEC filings", alpaca: "Alpaca", yahoo: "Yahoo Finance", finnhub: "Finnhub" };
const STATE = { ok: "", error: "text-down", off: "text-mute" } as const;

/** Merged news from every source, with a filter per source and each source's health. */
export function NewsPanel({ news, sources }: { news: Article[]; sources: NewsSource[] }) {
  const [only, setOnly] = useState<string>("all");
  const [all, setAll] = useState(false);
  const shown = news.filter((a) => only === "all" || a.provider === only);
  const visible = all ? shown : shown.slice(0, FIRST);
  const choices: [string, string][] = [["all", `All (${news.length})`],
    ...Object.entries(PROVIDERS).flatMap(([k, label]) => {
      const n = news.filter((a) => a.provider === k).length;
      return n ? [[k, `${label} (${n})`] as [string, string]] : [];
    })];
  return (
    <Panel title="News about this stock" aside={<span className="text-mute">Last 7 days, newest first</span>}>
      <p className="mb-2 text-[12px] text-mute">
        {sources.map((s, i) => (
          <span key={s.name} className={STATE[s.state]} title={s.detail || undefined}>
            {i > 0 && " · "}{s.name}: {s.state === "ok" ? s.count : s.state === "off" ? "off" : "failed"}
          </span>
        ))}
      </p>
      {sources.filter((s) => s.state !== "ok" && s.detail).map((s) => (
        <p key={s.name} className="mb-1 text-[12px] text-mute">{s.name}: {s.detail}</p>
      ))}
      {news.length > 1 && (
        <div className="my-2 flex flex-wrap" role="group" aria-label="Filter news by source">
          {choices.map(([k, label]) => (
            <button key={k} type="button" className="seg -ml-px mb-1 first:ml-0" aria-pressed={only === k} onClick={() => setOnly(k)}>{label}</button>
          ))}
        </div>
      )}
      {!news.length && <p className="text-mute">No news in the last 7 days from the sources above.</p>}
      <ul className="space-y-3">
        {visible.map((a) => (
          <li key={a.id}>
            <div className="flex items-start gap-2">
              {a.kind === "filing" && <Badge tone="info" title="The company's own filing with the SEC">Filing</Badge>}
              {a.url ? <a href={a.url} target="_blank" rel="noopener noreferrer" className="link">{a.headline}</a> : <span>{a.headline}</span>}
            </div>
            {a.summary && <p className="mt-0.5 line-clamp-2 max-w-[90ch] text-[13px] text-mute">{a.summary}</p>}
            <div className="text-[12px] text-mute">{a.source}, {stampET(a.published_at)}</div>
          </li>
        ))}
      </ul>
      {shown.length > visible.length && (
        <button type="button" className="btn mt-3" onClick={() => setAll(true)}>Show all {shown.length}</button>
      )}
    </Panel>
  );
}

/** General market headlines for the dashboard, refreshed every few minutes. */
export function MarketNews({ limit = 6 }: { limit?: number }) {
  const { data, error } = useApi<MarketNewsDoc>("/news", 3 * 60_000);
  return (
    <Panel title="Market news" pad={false} aside={data && <span className="text-[12px] text-mute">{data.source.split(" ")[0]}</span>}>
      {!data && <div className="p-3"><Pending what="market news" error={error} /></div>}
      {data && !data.articles.length && <p className="p-3 text-mute">No market headlines right now.</p>}
      <ul>
        {data?.articles.slice(0, limit).map((a) => (
          <li key={a.id} className="px-3 py-1.5">
            {a.url ? <a href={a.url} target="_blank" rel="noopener noreferrer" className="line-clamp-2 hover:underline">{a.headline}</a>
              : <span className="line-clamp-2">{a.headline}</span>}
            <span className="text-[12px] text-mute">{a.source}, {stampET(a.published_at).replace(/:\d\d ET$/, " ET")}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
