"use client";
import { NO_FILTERS, nextSort, type Filters, type Sort, type SortKey } from "@/lib/table";

const toNumber = (text: string) => (text === "" || !Number.isFinite(Number(text)) ? null : Number(text));

/** Filters for a stock table. On phones, where there are no column headers, it also holds the sort. */
export function FilterBar({ filters: f, onChange, shown, total, sort }: {
  filters: Filters; onChange: (f: Filters) => void; shown: number; total: number;
  sort?: { value: Sort | null; set: (s: Sort | null) => void; options: [SortKey, string][] };
}) {
  const set = (patch: Partial<Filters>) => onChange({ ...f, ...patch });
  const filtered = JSON.stringify(f) !== JSON.stringify(NO_FILTERS);
  return (
    <div className="grid grid-cols-2 items-center gap-2 border-b border-line p-2 md:flex md:flex-wrap">
      <input type="search" aria-label="Filter by ticker or company" placeholder="Filter ticker or company" className="field col-span-2 md:w-48!"
        value={f.text} onChange={(e) => set({ text: e.target.value })} />
      <select aria-label="Direction" className="field md:w-auto!" value={f.direction} onChange={(e) => set({ direction: e.target.value as Filters["direction"] })}>
        <option value="">Any direction</option>
        <option value="bullish">Bullish</option>
        <option value="bearish">Bearish</option>
        <option value="neutral">Neutral</option>
      </select>
      <select aria-label="Priority" className="field md:w-auto!" value={f.priority} onChange={(e) => set({ priority: e.target.value as Filters["priority"] })}>
        <option value="">Any priority</option>
        <option value="high">High priority</option>
        <option value="watch">Watch</option>
        <option value="low">Low</option>
      </select>
      <input type="number" min="0" max="100" aria-label="Minimum score" placeholder="Min score" className="field md:w-24!"
        value={f.minScore ?? ""} onChange={(e) => set({ minScore: toNumber(e.target.value) })} />
      <input type="number" min="0" step="0.1" aria-label="Minimum relative volume" placeholder="Min RVOL" className="field md:w-24!"
        value={f.minRvol ?? ""} onChange={(e) => set({ minRvol: toNumber(e.target.value) })} />
      {sort && (
        <select aria-label="Sort by" className="field" value={sort.value?.key ?? ""}
          onChange={(e) => sort.set(e.target.value ? nextSort(null, e.target.value as SortKey) : null)}>
          <option value="">Sort: rank</option>
          {sort.options.map(([key, label]) => <option key={key} value={key}>Sort: {label}</option>)}
        </select>
      )}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={f.news} onChange={(e) => set({ news: e.target.checked })} />
        Has news
      </label>
      <span className="col-span-2 flex items-center gap-3 text-mute md:ml-auto" role="status">
        {filtered && <button type="button" className="link" onClick={() => onChange(NO_FILTERS)}>Clear filters</button>}
        {filtered ? `${shown} of ${total}` : total} {total === 1 ? "stock" : "stocks"}
      </span>
    </div>
  );
}
