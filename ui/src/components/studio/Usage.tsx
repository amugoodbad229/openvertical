import { useEffect, useState, type ReactNode } from "react";
import { Logo, Maker } from "@/components/studio/Bench";
import { usePoll, type By } from "@/lib/api";
import { Loader2 } from "@/lib/keyline";
import { API_BASE } from "@/lib/studio";
import { dollars, pace, roof, tokens, when, type Plan, type Window } from "@/lib/usage";

interface Used { id: string; label: string; sessions: number; tokens: number; cost: number; token_line: number[]; cost_line: number[] }
interface Told {
  /** The logs are being read for the first time. */
  reading: boolean;
  times: string[]; agents: Used[]; models: { agent: string; by: By; tokens: number; cost: number; listed: boolean }[];
  tokens: Record<"fresh" | "cached" | "written" | "output" | "thinking", number>; types: Record<"fresh" | "cached" | "written" | "output", number>;
  cost: number; saved: number; /** Models without a public price. */ unlisted: string[];
}
type Tab = "Limits" | "Cost" | "Tokens";
/** In the order they are stacked. Neighbours stay apart for people who are colour blind, too. */
const COLOR: Record<string, string> = { claude: "#e76624", codex: "#338ced", opencode: "#00a888", pi: "#9887ef", agy: "#d28e05", dsh: "#e24d8b" };
const TONE = { ok: "bg-ink-2", short: "bg-warn", empty: "bg-fail" }, WORDS = { ok: "text-ink-3", short: "text-warn", empty: "text-fail" };
const PARTS = 48;

function Switch<T extends string>({ label, items, now, pick }: { label: string; items: (readonly [T, string])[]; now: T; pick: (item: T) => void }) {
  return <div role="group" aria-label={label} className="flex rounded-lg bg-surface-1 p-0.5">
    {items.map(([id, words]) => <button key={id} type="button" aria-pressed={id === now} onClick={() => pick(id)} className="h-7 rounded-md px-3 text-xs font-medium text-ink-3 hover:text-ink aria-pressed:bg-surface-3 aria-pressed:text-ink">{words}</button>)}
  </div>;
}

function Gauge({ of: w, now }: { of: Window; now: number }) {
  const { even, resets, words, state } = pace(w, now), lit = w.left > 0 ? Math.max(1, Math.round((w.left / 100) * PARTS)) : 0;
  return <li className="min-w-0">
    <p className="text-[13px] text-ink-3">{w.name}</p>
    <p className="mt-0.5 text-[28px] font-semibold leading-tight tracking-tight">{w.left}%<span className="ml-1.5 text-[13px] font-normal tracking-normal text-ink-3">left</span></p>
    <div className="relative mt-3 pt-2">
      <div role="meter" aria-label={`${w.name}, left`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={w.left} className="flex h-5 gap-[2px]">
        {Array.from({ length: PARTS }, (_, i) => <span key={i} className={"flex-1 rounded-[1px] " + (i < lit ? TONE[state] : "bg-surface-3")} />)}
      </div>
      {even !== undefined && <span title="What even use would leave by now" className="absolute top-0 h-7 w-0.5 -translate-x-1/2 rounded-full bg-copper" style={{ left: `${even}%` }} />}
    </div>
    <p className="mt-2 flex justify-between gap-3 text-xs"><span className={WORDS[state]}>{words}</span><span className="text-ink-3">{resets}</span></p>
  </li>;
}

function Limits() {
  const [told, offline] = usePoll<{ agents: Plan[] }>(`${API_BASE}/api/usage/limits`, 60_000);
  const [now, setNow] = useState(Date.now);
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 30_000); return () => window.clearInterval(timer); }, []);
  if (!told) return <Wait>{offline ? "Service not responding" : "Asking your agents"}</Wait>;
  if (!told.agents.length) return <p className="py-16 text-center text-[13px] text-ink-3">Sign in to Claude Code, Codex or Antigravity to see what is left of your plan.</p>;
  return <>
    <ul className="space-y-3">{told.agents.map((a) => <li key={a.id} className="rounded-2xl border border-line bg-surface-0 p-5">
      <h2 className="flex items-center gap-2.5 text-sm font-medium"><Logo id={a.id} className="size-5" />{a.label}{a.note && <span className="ml-auto text-xs font-normal text-ink-4">{a.note}</span>}</h2>
      {!!a.windows.length && <ul className="mt-4 grid gap-x-10 gap-y-6 sm:grid-cols-2">{a.windows.map((w) => <Gauge key={w.name} of={w} now={now} />)}</ul>}
    </li>)}</ul>
    <p className="mt-4 flex items-center gap-2 text-xs text-ink-4"><span className="h-3 w-0.5 rounded-full bg-copper" />What even use would leave by now</p>
  </>;
}

const Wait = ({ children }: { children: ReactNode }) => <p role="status" className="flex items-center justify-center gap-2.5 py-16 text-[13px] text-ink-3"><Loader2 size={14} className="animate-spin" />{children}</p>;

/** One row of a list: what it is, how much of the whole, and the number. */
function Share({ mark, name, note, part, color, value }: { mark?: ReactNode; name: string; note?: string; part: number; color?: string; value: string }) {
  return <li className="flex h-9 items-center gap-3 text-[13px]">{mark}<span className="w-36 shrink-0 truncate" title={name}>{name}</span>
    <span className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-surface-3"><span className="block h-full rounded-full" style={{ width: `${part * 100}%`, minWidth: part > 0 ? 3 : 0, background: color ?? "var(--color-ink-3)" }} /></span>
    {note !== undefined && <span className="w-24 shrink-0 text-right text-xs text-ink-4">{note}</span>}<span className="w-20 shrink-0 text-right font-mono text-xs">{value}</span></li>;
}
const Part = ({ name, children }: { name: string; children: ReactNode }) => <section className="mt-8"><h2 className="mb-2 text-[13px] font-medium">{name}</h2>{children}</section>;

function Chart({ told, lines, show, hourly }: { told: Told; lines: (a: Used) => number[]; show: (v: number) => string; hourly: boolean }) {
  const [over, setOver] = useState<number | null>(null);
  const order = Object.keys(COLOR), stack = [...told.agents].sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
  const sums = told.times.map((_, i) => stack.reduce((sum, a) => sum + lines(a)[i], 0)), top = roof(Math.max(...sums));
  const every = Math.ceil(told.times.length / 7);
  return <div>
    <p className="flex h-6 items-center gap-x-4 overflow-hidden whitespace-nowrap text-xs text-ink-3">
      <span className="text-ink">{over === null ? (hourly ? "By the hour" : "By the day") : `${when(told.times[over])}  ${show(sums[over])}`}</span>
      {stack.filter((a) => over === null || lines(a)[over] > 0).map((a) => <span key={a.id} className="flex items-center gap-1.5"><span className="size-2 rounded-[2px]" style={{ background: COLOR[a.id] }} />{a.label}{over !== null && ` ${show(lines(a)[over])}`}</span>)}
    </p>
    <div className="relative mt-3 h-44" onMouseLeave={() => setOver(null)}>
      {[1, 0.5, 0].map((at) => <div key={at} className="absolute inset-x-0 border-t border-line" style={{ top: `${(1 - at) * 100}%` }}>{at > 0 && <span className="absolute left-0 top-1 font-mono text-[10px] text-ink-4">{show(top * at)}</span>}</div>)}
      <div className="absolute inset-y-0 left-14 right-0 flex">{told.times.map((time, i) => <button key={time} type="button" tabIndex={-1} aria-label={`${when(time)}: ${show(sums[i])}`} onMouseEnter={() => setOver(i)} onFocus={() => setOver(i)}
        className={"flex h-full min-w-0 flex-1 cursor-default flex-col-reverse items-center gap-[2px] px-px " + (over === i ? "bg-surface-2" : "")}>
        {stack.filter((a) => lines(a)[i] > 0).map((a) => <span key={a.id} className="w-full max-w-6 shrink-0 last:rounded-t" style={{ height: `max(1px, calc(${(lines(a)[i] / top) * 100}% - 2px))`, background: COLOR[a.id] }} />)}
      </button>)}</div>
    </div>
    <div className="ml-14 mt-1.5 flex">{told.times.map((time, i) => <span key={time} className="flex min-w-0 flex-1 justify-center overflow-visible whitespace-nowrap font-mono text-[10px] text-ink-4">{i % every === Math.floor(every / 2) && when(time)}</span>)}</div>
  </div>;
}

const TYPES = [["cached", "Read from cache"], ["fresh", "New input"], ["written", "Written to cache"], ["output", "Output"]] as const;

function Spent({ tab, days }: { tab: "Cost" | "Tokens"; days: number }) {
  const [wait, setWait] = useState(1500), [told, offline] = usePoll<Told>(`${API_BASE}/api/usage?days=${days}`, wait);
  const [all, setAll] = useState(false);
  const next = !told || told.reading ? 1500 : 30_000;
  useEffect(() => setWait(next), [next]);
  if (!told || (told.reading && !told.agents.length)) return <Wait>{offline ? "Service not responding" : "Reading your agents' logs"}</Wait>;
  if (!told.agents.length) return <p className="py-16 text-center text-[13px] text-ink-3">Nothing used in this time.</p>;
  const money = tab === "Cost", show = money ? dollars : tokens, of = (x: { cost: number; tokens: number }) => (money ? x.cost : x.tokens);
  const whole = told.agents.reduce((sum, a) => sum + of(a), 0) || 1, sessions = told.agents.reduce((sum, a) => sum + a.sessions, 0);
  const agents = [...told.agents].sort((a, b) => of(b) - of(a)), models = told.models.filter((m) => of(m) > 0).sort((a, b) => of(b) - of(a)), shown = all ? models : models.slice(0, 8);
  const types = money ? told.types : told.tokens, sum = TYPES.reduce((s, [id]) => s + types[id], 0) || 1;
  return <>
    <p className="text-[40px] font-semibold leading-none tracking-tight">{show(of({ cost: told.cost, tokens: whole }))}</p>
    <p className="mt-2 flex items-center gap-2 text-[13px] text-ink-3">{sessions.toLocaleString("en-US")} session{sessions === 1 ? "" : "s"}{money && ", what this would cost at API prices"}{told.reading && <Loader2 size={13} className="animate-spin" />}</p>
    <div className="mt-7"><Chart told={told} lines={(a) => (money ? a.cost_line : a.token_line)} show={show} hourly={days === 1} /></div>
    <Part name="Agents"><ul>{agents.map((a) => <Share key={a.id} mark={<Logo id={a.id} className="size-4" />} name={a.label} note={`${a.sessions} session${a.sessions === 1 ? "" : "s"}`} part={of(a) / whole} color={COLOR[a.id]} value={show(of(a))} />)}</ul></Part>
    <Part name="Models"><ul>{shown.map((m) => <Share key={m.agent + m.by.label} mark={<Maker by={m.by} agent={m.agent} className="size-4" />} name={m.by.label} note={told.agents.find((a) => a.id === m.agent)?.label ?? ""} part={of(m) / whole} color={COLOR[m.agent]} value={show(of(m))} />)}</ul>
      {models.length > 8 && <button type="button" onClick={() => setAll(!all)} className="mt-1 h-7 rounded-lg px-2 text-xs text-ink-3 hover:bg-surface-2 hover:text-ink">{all ? "Show fewer" : `Show all ${models.length}`}</button>}</Part>
    <Part name="Kind"><ul>{TYPES.map(([id, name]) => <Share key={id} name={name} part={types[id] / sum} value={show(types[id])} />)}</ul></Part>
    <p className="mt-6 text-xs leading-relaxed text-ink-4">
      {money ? <>{told.saved >= 0.01 && `The cache saved ${dollars(told.saved)}. `}{!!told.unlisted.length && `No public price, so not in the cost: ${told.unlisted.join(", ")}.`}</> : told.tokens.thinking > 0 && `${tokens(told.tokens.thinking)} of the output was thinking.`}
    </p>
  </>;
}

/** What is left of the plans, and what was used. */
export function UsagePage() {
  const [tab, setTab] = useState<Tab>("Limits"), [days, setDays] = useState("30");
  return <main className="min-h-0 min-w-0 flex-1 overflow-y-auto p-6">
    <div className="mx-auto w-full max-w-[760px] pb-10">
      <div className="mb-7 mt-4 flex flex-wrap items-center gap-3"><h1 className="mr-auto text-2xl font-semibold tracking-tight">Usage</h1>
        {tab !== "Limits" && <Switch label="Time" items={[["1", "24 h"], ["7", "7 days"], ["30", "30 days"], ["90", "90 days"]]} now={days} pick={setDays} />}
        <Switch label="Show" items={[["Limits", "Limits"], ["Cost", "Cost"], ["Tokens", "Tokens"]]} now={tab} pick={setTab} /></div>
      {tab === "Limits" ? <Limits /> : <Spent tab={tab} days={Number(days)} />}
    </div>
  </main>;
}
