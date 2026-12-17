"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense } from "react";
import { feedBadge } from "@/lib/live";
import { stampET } from "@/lib/format";
import { useLive } from "./live-provider";
import { SymbolSearch } from "./symbol-search";
import { TickerTape } from "./ticker-tape";
import { Toasts } from "./toasts";
import { Badge, Icon, Notice, type IconName } from "./ui";

const NAV: [string, string, IconName][] = [
  ["/", "Dashboard", "dashboard"],
  ["/scanners", "Scanners", "momentum"],
  ["/swing", "Swing", "breakout"],
  ["/backtest", "Backtest", "backtest"],
  ["/risk", "Position size", "risk"],
  ["/settings", "Settings", "settings"],
];
const CRYPTO_URL = process.env.NEXT_PUBLIC_CRYPTO_DASHBOARD_URL ?? "http://127.0.0.1:8000";

function NavLinks({ path, stacked = false, items = NAV }: { path: string; stacked?: boolean; items?: typeof NAV }) {
  return items.map(([href, label, icon]) => {
    const active = path === href;
    return (
      <Link key={href} href={href} aria-current={active ? "page" : undefined}
        className={`flex items-center hover:text-ink ${
          stacked ? "min-h-13 flex-1 flex-col justify-center gap-0.5 border-t-2 text-[12px]" : "min-h-9 gap-2.5 border-l-2 px-3"
        } ${active ? "border-acc bg-raised text-ink" : "border-transparent text-mute"}`}>
        <Icon name={icon} />
        {label}
      </Link>
    );
  });
}

const CryptoLink = () => (
  <a href={CRYPTO_URL} className="flex min-h-9 items-center gap-2.5 border-l-2 border-transparent px-3 text-mute hover:text-ink">
    <Icon name="external" />
    Crypto dashboard
  </a>
);

function Navigation({ path }: { path: string }) {
  return (
    <>
      <nav aria-label="Main" className="sticky top-(--ban) hidden h-[calc(100dvh-var(--ban))] w-40 shrink-0 flex-col border-r border-line bg-panel md:flex">
        <Link href="/" className="flex h-12 items-center border-b border-line px-3.5 text-[16px] font-medium">
          AlgoTrader <span className="ml-1.5 font-normal text-mute">Stocks</span>
        </Link>
        <div className="flex-1 overflow-y-auto py-2"><NavLinks path={path} /></div>
        <div className="border-t border-line py-2"><CryptoLink /></div>
      </nav>

      <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 flex border-t border-line bg-panel pb-[env(safe-area-inset-bottom)] md:hidden">
        <NavLinks path={path} stacked items={NAV.slice(0, 3)} />
        <button type="button" popoverTarget="more-nav" className="flex min-h-13 flex-1 flex-col items-center justify-center gap-0.5 border-t-2 border-transparent text-[12px] text-mute">
          <Icon name="more" />
          More
        </button>
      </nav>
      <div id="more-nav" popover="auto" onClick={(e) => e.currentTarget.hidePopover()}
        className="inset-x-0 top-auto bottom-0 m-0 w-full max-w-none border-t border-edge bg-panel py-2 pb-16 text-ink backdrop:bg-bg/70">
        <NavLinks path={path} items={NAV.slice(3)} />
        <CryptoLink />
      </div>
    </>
  );
}
function CurrentNavigation() {
  return <Navigation path={usePathname()} />;
}

function Header() {
  const { status, conn, asOf } = useLive();
  const router = useRouter();
  const feed = feedBadge(status, conn);
  return (
    <header className="sticky top-(--ban) z-30 border-b border-line bg-panel">
      <div className="flex flex-col gap-x-4 gap-y-2 px-3 py-2 sm:flex-row sm:items-center md:h-12 md:px-4">
        <div className="sm:w-64 sm:shrink-0">
          <SymbolSearch hotkey label="Search symbols and companies" placeholder="Search"
            onPick={(s) => router.push(`/stock/${encodeURIComponent(s)}`)} />
        </div>
        <TickerTape />
        <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 sm:ml-auto">
          {status && (
            <span className="inline-flex items-center gap-2" title={conn === "live" ? "Connected to the scanner" : "Not connected to the scanner"}>
              <span aria-hidden="true" className={`size-2 rounded-full ${conn === "live" ? "bg-up" : "bg-edge"}`} />
              {status.phase_label}
            </span>
          )}
          <span className="text-mute">{asOf ? `Data as of ${stampET(asOf)}` : "No data yet"}</span>
          <Badge tone={feed.tone} title={feed.title}>{feed.text}</Badge>
        </div>
      </div>
      {conn === "lost" && (
        <div role="alert" className="bg-bad px-4 py-1 font-medium text-white">
          {asOf ? `Disconnected - data as of ${stampET(asOf)}` : "Disconnected - no data received yet"}
          <span className="font-normal">. Nothing here is live. Trying to reconnect to the scanner backend.</span>
        </div>
      )}
    </header>
  );
}

function SystemNotices() {
  const { status } = useLive();
  if (!status) return null;
  const { rest, universe, last_error } = status;
  if (rest.state === "unconfigured") {
    return (
      <section className="panel mb-4 max-w-2xl border-warn! p-4">
        <h2 className="text-[16px]">Connect Alpaca market data</h2>
        <p className="mt-1">The scanner has no API credentials, so there is no market data to show.</p>
        <ol className="mt-3 list-decimal space-y-2 pl-5">
          <li>Create API keys in your Alpaca account. Paper-trading keys work.</li>
          <li>
            Add them to the <code>.env</code> file in the project folder:
            <pre className="mt-1 overflow-x-auto border border-line bg-bg p-2">{"APCA_API_KEY_ID=your key id\nAPCA_API_SECRET_KEY=your secret key"}</pre>
          </li>
          <li>Restart the scanner backend.</li>
        </ol>
      </section>
    );
  }
  return (
    <div className="mb-4 space-y-2 empty:hidden">
      {rest.state !== "ok" && (
        <Notice tone={rest.state === "error" ? "bad" : "warn"}>
          Market data requests are {rest.state === "error" ? "failing" : "degraded"}. {rest.last_error} Last success: {stampET(rest.last_ok)}.
        </Notice>
      )}
      {universe.state === "error" && <Notice tone="bad">The stock universe could not be built. {universe.progress}</Notice>}
      {(universe.state === "loading" || universe.state === "empty") && (
        <Notice tone="info">Building the stock universe. {universe.progress ?? "Results appear after the first scan."}</Notice>
      )}
      {last_error && last_error !== rest.last_error && <Notice tone="warn">Last scanner error: {last_error}</Notice>}
    </div>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const { conn, status } = useLive();
  const simulated = status?.source.kind === "simulated";
  return (
    <div data-conn={conn} style={{ "--ban": simulated ? "28px" : "0px" } as React.CSSProperties}>
      <a href="#main" className="sr-only z-50 bg-acc px-3 py-2 text-bg focus:not-sr-only focus:fixed focus:top-2 focus:left-2">Skip to content</a>
      {simulated && (
        <div role="alert" className="sticky top-0 z-50 flex h-7 items-center justify-center bg-bad text-[12px] font-semibold text-white sm:text-[13px]">
          SIMULATED DATA - not real market prices
        </div>
      )}
      <div className="flex">
        <Suspense fallback={<Navigation path="" />}><CurrentNavigation /></Suspense>
        <div className="min-w-0 flex-1">
          <Header />
          <main id="main" className="px-3 pt-4 pb-24 md:px-4 md:pb-8">
            <SystemNotices />
            {children}
          </main>
        </div>
      </div>
      <Toasts />
    </div>
  );
}
