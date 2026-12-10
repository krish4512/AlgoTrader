"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import type { Watchlist } from "@/lib/types";
import { useLive } from "./live-provider";
import { ScanHeading, useEmptyText } from "./scan-meta";
import { useRows } from "./scanner-view";
import { StockTable } from "./stock-table";
import { SymbolSearch } from "./symbol-search";
import { Icon, Notice, Pending, useAction } from "./ui";

function NameForm({ initial = "", label, submit, onSubmit, onCancel }: {
  initial?: string; label: string; submit: string; onSubmit: (name: string) => void; onCancel: () => void;
}) {
  const [name, setName] = useState(initial);
  return (
    <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) onSubmit(name.trim()); }}>
      <input autoFocus aria-label={label} placeholder={label} maxLength={60} className="field w-48!" value={name}
        onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Escape" && onCancel()} />
      <button className="btn" disabled={!name.trim()}>{submit}</button>
      <button type="button" className="btn" onClick={onCancel}>Cancel</button>
    </form>
  );
}

function ListPanel({ list, onDeleted }: { list: Watchlist; onDeleted: () => void }) {
  const { rows, reloadWatchlists } = useLive();
  const { busy, error, run } = useAction();
  const [renaming, setRenaming] = useState(false);
  const known = useRows(list.symbols);
  const waiting = list.symbols.filter((s) => !rows.has(s));
  const change = (path: string, method: string, body?: unknown) =>
    run(async () => {
      await api(`/watchlists/${list.id}${path}`, method, body);
      await reloadWatchlists();
    });
  const remove = (symbol: string) => (
    <button type="button" disabled={busy} aria-label={`Remove ${symbol} from ${list.name}`} title={`Remove from ${list.name}`}
      onClick={() => change(`/symbols/${encodeURIComponent(symbol)}`, "DELETE")} className="-m-1 p-1 align-middle text-mute hover:text-ink">
      <Icon name="close" size={14} />
    </button>
  );
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b border-line p-2">
        <div className="w-full sm:w-72">
          <SymbolSearch label={`Add a symbol to ${list.name}`} placeholder={`Add a symbol to ${list.name}`}
            onPick={(s) => change(`/symbols/${encodeURIComponent(s)}`, "PUT")} />
        </div>
        {!list.is_favorites && (renaming ? (
          <NameForm initial={list.name} label="Watchlist name" submit="Rename" onCancel={() => setRenaming(false)}
            onSubmit={async (name) => { if (await change("", "PATCH", { name })) setRenaming(false); }} />
        ) : (
          <>
            <button type="button" className="btn" onClick={() => setRenaming(true)}>Rename</button>
            <button type="button" className="btn" disabled={busy} onClick={async () => {
              if (confirm(`Delete the watchlist "${list.name}"? This cannot be undone.`) && (await change("", "DELETE"))) onDeleted();
            }}>Delete</button>
          </>
        ))}
      </div>
      {error && <div className="p-2"><Notice tone="bad">{error}</Notice></div>}
      {waiting.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line px-3 py-2">
          <span className="text-mute">Waiting for the next scan:</span>
          {waiting.map((s) => (
            <span key={s} className="inline-flex items-center gap-1.5">
              <Link href={`/stock/${encodeURIComponent(s)}`} className="font-semibold hover:underline">{s}</Link>
              {remove(s)}
            </span>
          ))}
        </div>
      )}
      {(known.length > 0 || !waiting.length) && (
        <StockTable rows={known} label={list.name} action={remove} empty={`${list.name} is empty. Search for a symbol above to add it.`} />
      )}
    </>
  );
}

export function WatchlistView() {
  const { scan, watchlists, conn, reloadWatchlists } = useLive();
  const { error, run } = useAction();
  const [selected, setSelected] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const candidates = useRows(scan?.candidates);
  const empty = useEmptyText(scan?.candidate_note || "No stock qualifies as a top candidate right now.");
  const list = watchlists?.find((w) => w.id === selected) ?? null;
  const ordered = [...(watchlists ?? [])].sort((a, b) => Number(b.is_favorites) - Number(a.is_favorites));
  const tabs = [
    { id: null, name: "Ranked candidates", count: scan?.candidates.length ?? 0 },
    ...ordered.map((w) => ({ id: w.id, name: w.name, count: w.symbols.length })),
  ];
  return (
    <>
      <ScanHeading title="Master watchlist" />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="flex max-w-full overflow-x-auto" role="group" aria-label="Watchlists">
          {tabs.map((t) => (
            <button key={t.id ?? "ranked"} type="button" aria-pressed={t.id === (list?.id ?? null)} onClick={() => setSelected(t.id)} className="seg -ml-px first:ml-0">
              {t.name} <span className="text-mute">{t.count}</span>
            </button>
          ))}
        </div>
        {creating ? (
          <NameForm label="New watchlist name" submit="Create" onCancel={() => setCreating(false)}
            onSubmit={(name) => run(async () => {
              const made = await api<Watchlist>("/watchlists", "POST", { name });
              await reloadWatchlists();
              setSelected(made.id);
              setCreating(false);
            })} />
        ) : (
          <button type="button" className="btn" disabled={!watchlists} onClick={() => setCreating(true)}>New watchlist</button>
        )}
      </div>
      {error && <div className="mb-3"><Notice tone="bad">{error}</Notice></div>}
      {!watchlists && <div className="mb-3"><Pending what="your watchlists" error={conn === "lost" ? "The scanner backend is not reachable." : undefined} /></div>}
      <section className="panel" aria-label={list?.name ?? "Ranked candidates"}>
        {list ? (
          <ListPanel key={list.id} list={list} onDeleted={() => setSelected(null)} />
        ) : (
          <>
            {candidates.length > 0 && scan?.candidate_note && <p className="border-b border-line px-3 py-2 text-mute">{scan.candidate_note}</p>}
            <StockTable rows={candidates} label="Ranked candidates" empty={empty} />
          </>
        )}
      </section>
    </>
  );
}
