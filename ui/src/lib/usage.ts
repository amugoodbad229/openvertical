/** The numbers of the usage page. The desktop app has the same rules in desktop/src/usage.rs. */
export interface Window { name: string; /** Percent of it that is left. */ left: number; resets: string | null; minutes: number }
export interface Plan { id: string; label: string; windows: Window[]; note: string }

/** "2h 24m", "3d 4h", "5m". */
export function span(minutes: number) {
  const m = Math.max(1, Math.round(minutes)), d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60);
  return d ? `${d}d${h ? ` ${h}h` : ""}` : h ? `${h}h${m % 60 ? ` ${m % 60}m` : ""}` : `${m}m`;
}

/** How a limit is going: what would be left if it were used evenly, and when it is gone at the pace so far. */
export function pace(w: Window, now: number): { even?: number; resets: string; words: string; state: "ok" | "short" | "empty" } {
  const rest = w.resets ? (Date.parse(w.resets) - now) / 60_000 : NaN;
  const resets = Number.isNaN(rest) ? "" : rest <= 0 ? "Resets now" : `Resets in ${span(rest)}`;
  if (w.left <= 0) return { resets, words: "Used up", state: "empty" };
  const gone = w.minutes - rest, used = 100 - w.left;
  if (!(rest > 0) || !w.minutes || gone < 0) return { resets, words: "", state: "ok" };
  const even = (100 * rest) / w.minutes;
  // The first minutes say nothing about the rest.
  if (!used || gone < w.minutes * 0.05) return { even, resets, words: "", state: "ok" };
  const lasts = (w.left * gone) / used;
  return lasts < rest ? { even, resets, words: `Gone in ${span(lasts)} at this pace`, state: "short" } : { even, resets, words: "On pace", state: "ok" };
}

export function dollars(v: number) {
  return v > 0 && v < 0.01 ? "<$0.01" : "$" + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
export function tokens(v: number) {
  for (const [size, unit] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]] as const) if (v >= size * 0.9995) return (v / size).toFixed(v / size < 10 ? 2 : v / size < 99.95 ? 1 : 0) + unit;
  return String(Math.round(v));
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "2026-12-25" is "25 Dec", "2026-12-25T14" is "14:00". */
export const when = (time: string) => (time.length > 10 ? `${time.slice(11)}:00` : `${Number(time.slice(8))} ${MONTHS[Number(time.slice(5, 7)) - 1]}`);

/** A round number at or a little above `v`, for the top of the chart. */
export function roof(v: number) {
  if (!(v > 0)) return 1;
  const unit = 10 ** Math.floor(Math.log10(v));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map((m) => m * unit).find((m) => m >= v * 0.9999) ?? v;
}
