"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef } from "react";
import { api } from "@/lib/api";
import { readStored } from "@/lib/hooks";
import {
  backoffMs, dataAsOf, mergeAlerts, mergeQuote, mergeQuotes, newestScan, pruneQuotes,
  type Conn, type Quotes,
} from "@/lib/live";
import type {
  Alert, Bar, ClientMessage, ScanPayload, ServerMessage, Status, StockRow, Watchlist,
} from "@/lib/types";

export const NOTIFY_KEY = "scanner.notify";
const QUIET_MS = 30_000;

interface State {
  conn: Conn;
  status: Status | null;
  scan: ScanPayload | null;
  quotes: Quotes;
  alerts: Alert[];
  toasts: Alert[];
  watchlists: Watchlist[] | null;
}
type Action =
  | { type: "conn"; conn: Conn }
  | { type: "status"; data: Status }
  | { type: "scan"; data: ScanPayload }
  | { type: "quotes"; data: Quotes }
  | { type: "history"; data: Alert[] }
  | { type: "alert"; data: Alert }
  | { type: "dismiss"; id: number }
  | { type: "watchlists"; data: Watchlist[] };

function reduce(s: State, a: Action): State {
  switch (a.type) {
    case "conn":
      return { ...s, conn: a.conn };
    case "status":
      return { ...s, status: a.data };
    case "scan": {
      const scan = newestScan(s.scan, a.data);
      return scan === s.scan ? s : { ...s, scan, quotes: pruneQuotes(s.quotes, scan.rows) };
    }
    case "quotes":
      return { ...s, quotes: mergeQuotes(s.quotes, a.data) };
    case "history":
      return { ...s, alerts: mergeAlerts(s.alerts, a.data) };
    case "alert":
      return { ...s, alerts: mergeAlerts(s.alerts, [a.data]), toasts: mergeAlerts(s.toasts, [a.data], 4) };
    case "dismiss":
      return { ...s, toasts: s.toasts.filter((t) => t.id !== a.id) };
    case "watchlists":
      return { ...s, watchlists: a.data };
  }
}

interface Live extends State {
  rows: Map<string, StockRow>;
  asOf: string | null;
  favorites: Set<string>;
  toggleFavorite: (symbol: string) => Promise<void>;
  reloadWatchlists: () => Promise<void>;
  dismiss: (id: number) => void;
  focus: (symbol: string | null) => void;
  onBar: (fn: (symbol: string, bar: Bar) => void) => () => void;
}
const Context = createContext<Live | null>(null);

export function useLive(): Live {
  const live = useContext(Context);
  if (!live) throw new Error("useLive must be used inside LiveProvider");
  return live;
}

const wsUrl = () =>
  process.env.NEXT_PUBLIC_WS_URL ||
  `${location.protocol === "https:" ? "wss" : "ws"}://${location.hostname}:8010/ws`;

function notify(alert: Alert) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  if (readStored(NOTIFY_KEY) !== "true") return;
  try {
    // The tag stops a second open tab from showing the same alert twice.
    const n = new Notification(`${alert.symbol}: ${alert.title}`, { body: alert.message, tag: `scanner-alert-${alert.id}` });
    n.onclick = () => {
      window.focus();
      n.close();
    };
  } catch {
    // Some mobile browsers only allow notifications from a service worker; the toast still shows.
  }
}

export function LiveProvider({ children }: { children: React.ReactNode }) {
  const [state, dispatch] = useReducer(reduce, {
    conn: "connecting", status: null, scan: null, quotes: {}, alerts: [], toasts: [], watchlists: null,
  });
  const socket = useRef<WebSocket | null>(null);
  const focused = useRef<string | null>(null);
  const barListeners = useRef(new Set<(symbol: string, bar: Bar) => void>());

  const reloadWatchlists = useCallback(
    async () => dispatch({ type: "watchlists", data: await api<Watchlist[]>("/watchlists") }),
    [],
  );

  const sendFocus = useCallback(() => {
    const msg: ClientMessage = { action: "focus", symbol: focused.current };
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(msg));
  }, []);

  useEffect(() => {
    let stopped = false;
    let attempt = 0;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let lastMessage = Date.now();
    const seen = new Set<number>();

    const status = () => api<Status>("/status").then((data) => {
      if (!stopped) dispatch({ type: "status", data });
    });
    const refresh = () => {
      // Each part is optional here: the connection state already tells the user what is wrong.
      const quiet = () => {};
      status().catch(quiet);
      api<ScanPayload>("/scan").then((data) => !stopped && dispatch({ type: "scan", data })).catch(quiet);
      api<Alert[]>("/alerts?limit=100").then((data) => {
        data.forEach((a) => seen.add(a.id));
        if (!stopped) dispatch({ type: "history", data });
      }).catch(quiet);
      reloadWatchlists().catch(quiet);
    };

    const receive = (text: string) => {
      let msg: ServerMessage;
      try {
        msg = JSON.parse(text);
      } catch {
        return;
      }
      if (msg.type === "bar") {
        const { symbol, data } = msg;
        barListeners.current.forEach((fn) => fn(symbol, data));
      } else if (msg.type === "alert") {
        if (seen.has(msg.data.id)) return;
        seen.add(msg.data.id);
        dispatch(msg);
        notify(msg.data);
      } else if (msg.type === "status" || msg.type === "scan" || msg.type === "quotes") {
        dispatch(msg);
      }
    };

    const connect = () => {
      refresh(); // first load, then catching up on whatever was missed while disconnected
      const ws = new WebSocket(wsUrl());
      socket.current = ws;
      ws.onopen = () => {
        attempt = 0;
        lastMessage = Date.now();
        dispatch({ type: "conn", conn: "live" });
        sendFocus();
      };
      ws.onmessage = (e) => {
        lastMessage = Date.now();
        receive(e.data);
      };
      ws.onclose = () => {
        if (stopped || socket.current !== ws) return;
        dispatch({ type: "conn", conn: "lost" });
        retry = setTimeout(connect, backoffMs(attempt++));
      };
    };

    // A dead connection can look open for minutes. After a quiet spell, check that the backend answers.
    const heartbeat = setInterval(() => {
      const ws = socket.current;
      if (ws?.readyState !== WebSocket.OPEN || Date.now() - lastMessage < QUIET_MS) return;
      status().then(() => (lastMessage = Date.now()), () => ws.close());
    }, QUIET_MS / 2);

    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearInterval(heartbeat);
      socket.current?.close();
    };
  }, [reloadWatchlists, sendFocus]);

  const { scan: rawScan, quotes, watchlists } = state;
  const scan = useMemo(
    () => rawScan && { ...rawScan, rows: rawScan.rows.map((r) => mergeQuote(r, quotes[r.symbol])) },
    [rawScan, quotes],
  );
  const rows = useMemo(() => new Map(scan?.rows.map((r) => [r.symbol, r])), [scan]);
  const asOf = useMemo(() => dataAsOf(rawScan, quotes), [rawScan, quotes]);
  const favoriteList = useMemo(() => watchlists?.find((w) => w.is_favorites), [watchlists]);
  const favorites = useMemo(() => new Set(favoriteList?.symbols), [favoriteList]);

  const toggleFavorite = useCallback(async (symbol: string) => {
    if (!favoriteList) return;
    const method = favoriteList.symbols.includes(symbol) ? "DELETE" : "PUT";
    await api(`/watchlists/${favoriteList.id}/symbols/${encodeURIComponent(symbol)}`, method);
    await reloadWatchlists();
  }, [favoriteList, reloadWatchlists]);

  const dismiss = useCallback((id: number) => dispatch({ type: "dismiss", id }), []);
  const focus = useCallback((symbol: string | null) => {
    focused.current = symbol;
    sendFocus();
  }, [sendFocus]);
  const onBar = useCallback((fn: (symbol: string, bar: Bar) => void) => {
    const set = barListeners.current;
    set.add(fn);
    return () => void set.delete(fn);
  }, []);

  const value = useMemo(
    () => ({ ...state, scan, rows, asOf, favorites, toggleFavorite, reloadWatchlists, dismiss, focus, onBar }),
    [state, scan, rows, asOf, favorites, toggleFavorite, reloadWatchlists, dismiss, focus, onBar],
  );
  return <Context value={value}>{children}</Context>;
}
