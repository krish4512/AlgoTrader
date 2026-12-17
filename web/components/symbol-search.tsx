"use client";
import { useEffect, useId, useRef, useState } from "react";
import { useApi, useDebounced } from "@/lib/hooks";
import type { SearchHit } from "@/lib/types";
import { Icon } from "./ui";

/** Ticker/company search. `hotkey` focuses it when "/" is pressed outside a text field. */
export function SymbolSearch({ label, placeholder, hotkey = false, onPick }: {
  label: string; placeholder: string; hotkey?: boolean; onPick: (symbol: string) => void;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const query = useDebounced(text.trim(), 150);
  const { data, error } = useApi<SearchHit[]>(query ? `/search?q=${encodeURIComponent(query)}` : null);
  const hits = data ?? [];
  const show = open && query !== "" && text.trim() !== "";

  useEffect(() => {
    if (!hotkey) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || t.closest("input, textarea, select, [contenteditable]")) return;
      e.preventDefault();
      input.current?.focus();
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [hotkey]);

  const pick = (symbol: string) => {
    setText("");
    setOpen(false);
    input.current?.blur();
    onPick(symbol);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      setOpen(false);
      input.current?.blur();
    } else if (e.key === "Enter" && show && query === text.trim() && hits[active]) {
      e.preventDefault();
      pick(hits[active].symbol);
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && hits.length) {
      e.preventDefault();
      const next = (active + (e.key === "ArrowDown" ? 1 : hits.length - 1)) % hits.length;
      setActive(next);
      document.getElementById(`${id}-${next}`)?.scrollIntoView({ block: "nearest" });
    }
  };

  return (
    <div className="relative w-full">
      <span className="pointer-events-none absolute top-2 left-2 text-mute"><Icon name="search" /></span>
      <input
        ref={input} type="search" role="combobox" className="field pl-8!" autoComplete="off" spellCheck={false}
        aria-label={label} placeholder={placeholder} value={text}
        aria-expanded={show} aria-controls={`${id}-list`} aria-autocomplete="list"
        aria-activedescendant={show && hits[active] ? `${id}-${active}` : undefined}
        onChange={(e) => { setText(e.target.value); setOpen(true); setActive(0); }}
        onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={onKeyDown}
      />
      {hotkey && !text && (
        <kbd aria-hidden="true" className="pointer-events-none absolute top-1.5 right-1.5 rounded-sm border border-edge px-1.5 font-sans text-[12px] leading-5 text-mute">/</kbd>
      )}
      {show && (
        <ul id={`${id}-list`} role="listbox" aria-label={label}
          className="absolute top-full right-0 left-0 z-50 mt-1 max-h-80 overflow-auto rounded-lg border border-edge bg-raised p-1">
          {hits.map((h, i) => (
            <li key={h.symbol} id={`${id}-${i}`} role="option" aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()} onMouseMove={() => setActive(i)} onClick={() => pick(h.symbol)}
              className={`flex cursor-pointer items-baseline gap-2 rounded-md px-2 py-1.5 ${i === active ? "bg-line" : ""}`}>
              <span className="w-14 shrink-0 font-semibold">{h.symbol}</span>
              <span className="min-w-0 flex-1 truncate text-mute">{h.name}</span>
              <span className="shrink-0 text-[12px] text-mute">{h.eligible ? h.exchange : "Not in scan"}</span>
            </li>
          ))}
          {!hits.length && (
            <li role="option" aria-selected={false} aria-disabled className="px-3 py-1.5 text-mute">
              {error ?? (data ? `No symbol or company matches "${query}".` : "Searching...")}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
