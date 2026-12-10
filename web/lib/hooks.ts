"use client";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { api, message } from "./api";

/** GET a path, refetching every `everyMs` and whenever `version` changes. Data from another path is never returned. */
export function useApi<T>(path: string | null, everyMs?: number, version?: unknown) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string } | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!path) return;
    let live = true;
    const load = () =>
      api<T>(path).then(
        (data) => live && setState({ path, data }),
        // Keep what was loaded, but report that it could not be refreshed.
        (e) => live && setState((s) => ({ path, data: s?.path === path ? s.data : undefined, error: message(e) })),
      );
    load();
    const timer = everyMs ? setInterval(load, everyMs) : undefined;
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [path, everyMs, version, tick]);

  const current = state?.path === path ? state : null;
  return {
    data: current?.data,
    error: current?.error,
    reload: useCallback(() => setTick((t) => t + 1), []),
    set: useCallback((data: T) => path && setState({ path, data }), [path]),
  };
}

export function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    useCallback((notify) => {
      const mq = matchMedia(query);
      mq.addEventListener("change", notify);
      return () => mq.removeEventListener("change", notify);
    }, [query]),
    () => matchMedia(query).matches,
    () => false,
  );
}

// Per-browser preferences. Storage can be blocked, so the in-memory copy is what the UI reads first.
const memory = new Map<string, string>();
const listeners = new Set<() => void>();
const subscribe = (notify: () => void) => {
  listeners.add(notify);
  return () => void listeners.delete(notify);
};

export function readStored(key: string): string | null {
  const held = memory.get(key);
  if (held !== undefined) return held;
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

/** `initial` must be a stable reference. */
export function useStored<T>(key: string, initial: T): [T, (value: T) => void] {
  const raw = useSyncExternalStore(subscribe, () => readStored(key), () => null);
  const value = useMemo(() => {
    try {
      return raw === null ? initial : (JSON.parse(raw) as T);
    } catch {
      return initial;
    }
  }, [raw, initial]);
  const set = useCallback((next: T) => {
    const text = JSON.stringify(next);
    memory.set(key, text);
    try {
      localStorage.setItem(key, text);
    } catch {
      // Storage blocked: the choice lasts until the page is closed.
    }
    listeners.forEach((notify) => notify());
  }, [key]);
  return [value, set];
}
