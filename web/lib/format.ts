/** Display formatting. Missing values always become "n/a", never 0. */
export const NA = "n/a";
type Maybe = number | null | undefined;

const missing = (n: Maybe): n is null | undefined => n == null || !Number.isFinite(n);

export function num(n: Maybe, digits = 2): string {
  if (missing(n)) return NA;
  return n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export const int = (n: Maybe) => num(n, 0);

/** Prices below a dollar keep four decimals, as US markets quote them. */
export const price = (n: Maybe) => (missing(n) ? NA : num(n, Math.abs(n) < 1 ? 4 : 2));

export const usd = (n: Maybe, digits = 2) =>
  missing(n) ? NA : `${n < 0 ? "-" : ""}$${num(Math.abs(n), digits)}`;

const signed = (n: number, digits = 2) =>
  n.toLocaleString("en-US", { signDisplay: "exceptZero", minimumFractionDigits: digits, maximumFractionDigits: digits });

export const signedPct = (n: Maybe) => (missing(n) ? NA : `${signed(n)}%`);
export const pct = (n: Maybe, digits = 2) => (missing(n) ? NA : `${num(n, digits)}%`);
export const times = (n: Maybe) => (missing(n) ? NA : `${num(n, n >= 100 ? 0 : 2)}x`);
export const rMultiple = (n: Maybe, digits = 2) => (missing(n) ? NA : `${signed(n, digits)}R`);

const compactFmt = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
export const compact = (n: Maybe) => (missing(n) ? NA : compactFmt.format(n));
export const usdCompact = (n: Maybe) => (missing(n) ? NA : `$${compactFmt.format(n)}`);

export const range = (r: [number, number] | null | undefined, f: (n: number) => string) =>
  r ? `${f(r[0])} to ${f(r[1])}` : NA;

// --- time, always shown in US Eastern ---
const ET = "America/New_York";
const timeFmt = new Intl.DateTimeFormat("en-US", {
  timeZone: ET, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const hmFmt = new Intl.DateTimeFormat("en-US", {
  timeZone: ET, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const dayFmt = new Intl.DateTimeFormat("en-US", { timeZone: ET, month: "short", day: "numeric" });

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

export const hmET = (iso: string | null | undefined) => {
  const d = parse(iso);
  return d ? hmFmt.format(d) : NA;
};

export const dayET = (iso: string | null | undefined) => {
  const d = parse(iso);
  return d ? dayFmt.format(d) : NA;
};

/** HH:MM:SS ET, with the date in front when it is not today's. */
export function stampET(iso: string | null | undefined, now?: Date): string {
  const d = parse(iso);
  if (!d) return NA;
  const day = dayFmt.format(d);
  const time = `${timeFmt.format(d)} ET`;
  return day === dayFmt.format(now ?? new Date()) ? time : `${day}, ${time}`;
}

/** A plain YYYY-MM-DD has no time zone; show it as written. */
export function isoDay(day: string | null | undefined): string {
  if (!day) return NA;
  const d = new Date(`${day.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(d.getTime())) return day;
  return d.toLocaleDateString("en-US", { timeZone: "UTC", month: "short", day: "numeric", year: "numeric" });
}

/** "1, 2.5 5" -> [1, 2.5, 5]; null when anything is not a number. */
export function parseNumberList(text: string): number[] | null {
  const parts = text.split(/[\s,]+/).filter(Boolean);
  const values = parts.map(Number);
  return values.every(Number.isFinite) ? values : null;
}
