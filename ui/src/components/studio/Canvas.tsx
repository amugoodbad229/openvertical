import { useEffect, useRef, useState, type ReactNode } from "react";
import { Outcome } from "@/components/studio/Status";
import { Bot, isStage, moodOf, ORDER, STAGE } from "@/components/studio/stages";
import { back, CARD, flow, LINE, lasted, named, NODE, PLACE, seat, sized, tryWords, W, type Card, type Mark, type Wire } from "@/lib/flow";
import { num, str, tone, useNow, type Attempt, type Detail, type Result, type StageName } from "@/lib/api";
import { Bolt, Check, CircleHalf, Clock, Maximize, Minus, PackageCheck, Plus, Stop, Target, Undo, X } from "@/lib/keyline";

/** One line from the goal that starts it to its end, with a box for every stage: the bot has the upper part of it to itself. */
const Y = LINE, [WIDE, HIGH] = NODE, GATE = 56, GOAL = 46, RESULT = W - 46;
const EDGE = "color-mix(in oklab, var(--color-ink) 18%, transparent)", WIRE = "color-mix(in oklab, var(--color-ink-4) 80%, transparent)";

export const rowState = (r: Result) => (r.pass === true ? "passed" : r.pass === null ? "needs_physical_test" : "failed");
const sentTo = (a: Attempt) => Object.keys(a.sent_to ?? {}).filter(isStage);
const good = (a: Attempt) => a.rows?.filter((r) => r.pass === true).length ?? 0;
/** "safety factor 2.1, needs >= 2.5" */
const why = (r: Result) => str(r.name) + (r.limit !== undefined ? `: ${[num(r.measured), str(r.unit)].filter(Boolean).join(" ")}, needs ${str(r.limit)}` : "");

/** What the loop says about one stage. */
function state(run: Detail, stage: StageName) {
  const at = run.loop.findLastIndex((a) => a.stage === stage), last = run.loop[at] as Attempt | undefined;
  return { at, last, busy: last?.status === "running", passed: last?.status === "passed", count: run.loop.filter((a) => a.stage === stage).length,
    // An earlier stage ran again since, so this answer is about an older design.
    stale: at >= 0 && run.loop.slice(at + 1).some((a) => ORDER.indexOf(a.stage) < ORDER.indexOf(stage)) };
}

/** Where the line enters and leaves a box. */
const Handle = ({ left }: { left?: boolean }) => <span className="absolute top-1/2 size-[11px] -translate-y-1/2 rounded-full border-[1.5px] border-ink-4 bg-surface-3" style={{ [left ? "left" : "right"]: -6 }} />;

/** One worker in its box. The border says how it went, and a light runs around it while it works. */
function Station({ run, stage, picked, held, onPick }: { run: Detail; stage: StageName; picked: boolean; /** Its work hangs below it. */ held: boolean; onPick: (at: number) => void }) {
  const { at, last, busy, passed, count, stale } = state(run, stage), all = last?.rows?.length ?? 0, ended = !busy && !stale && (passed || last?.status === "failed");
  const note = busy ? (last!.attempt > 1 ? `Round ${last!.attempt}` : "Running") : stale ? "Reruns next" : all ? `${good(last!)} of ${all} ${stage === "audit" ? "accepted" : "pass"}`
    : last?.status === "failed" ? "Sent back" : passed ? "Done" : last?.status === "stopped" ? "Stopped" : STAGE[stage].does;
  // Some of what passed could not be tested here.
  const [color, Sign] = !passed ? ["var(--color-fail)", Undo] : all && good(last!) < all ? ["var(--color-warn)", CircleHalf] : ["var(--color-pass)", Check];
  return <button type="button" aria-pressed={picked} aria-label={`${STAGE[stage].label}: ${note}`} onClick={(e) => { e.stopPropagation(); onPick(at); }}
    className="group absolute rounded-xl" style={{ left: PLACE[stage] - WIDE / 2, top: Y - HIGH / 2, width: WIDE, height: HIGH, boxShadow: picked ? "0 0 0 7px color-mix(in oklab, var(--color-ink) 10%, transparent)" : undefined }}>
    {busy && <span className="ov-ring" style={{ ["--stage" as string]: STAGE[stage].color }} />}
    <span className="absolute inset-0 overflow-hidden rounded-xl bg-surface-2 transition-colors group-hover:bg-surface-3" style={{ border: busy ? undefined : ended ? `2px solid ${color}` : `1.5px solid ${EDGE}` }}>
      <span className="absolute inset-x-0 top-0 grid h-[78px] place-items-center"><Bot stage={stage} size={50} mood={stale ? "idle" : moodOf(last, busy, run.steps)} /></span>
      <span className="absolute inset-x-1 bottom-2.5 text-center leading-tight"><b className="block text-sm font-semibold text-ink">{STAGE[stage].label}</b><span className="mt-px block truncate text-[11.5px] text-ink-3">{note}</span></span>
    </span>
    <span className="absolute right-2 top-2 flex items-center gap-1 font-mono text-[11px] leading-none" style={{ color: ended ? color : "var(--color-ink-3)" }}>
      {count > 1 && <span title={`${count} rounds`}>{count}</span>}{ended && <span key={at} className="ov-land"><Sign size={14} className="[stroke-width:3]" /></span>}</span>
    <Handle left /><Handle />
    {held && <span className="absolute -bottom-[5px] left-1/2 size-[9px] -translate-x-1/2 rotate-45 rounded-[1px] border-[1.5px] border-ink-4 bg-surface-3" />}
  </button>;
}

/** What starts the line, round at its left and with a bolt before it, and what ends it. */
function Gate({ title, sub, x, accent, active, start, children }: { title: string; sub: string; x: number; accent: string; active: boolean; start?: boolean; children: ReactNode }) {
  return <div className="absolute flex items-center justify-center bg-surface-2" style={{ left: x - GATE / 2, top: Y - GATE / 2, width: GATE, height: GATE, borderRadius: start ? "28px 12px 12px 28px" : 12, border: active ? `2px solid ${accent}` : `1.5px solid ${EDGE}`, color: active ? accent : "var(--color-ink-2)" }}>
    {children}<Handle left={!start} />
    {start && <Bolt size={12} className="absolute -left-[17px] text-copper" />}
    <span className="pointer-events-none absolute left-1/2 top-full mt-2.5 w-[92px] -translate-x-1/2 text-center leading-tight"><b className="block text-[13.5px] font-semibold text-ink">{title}</b><span className="block truncate text-[11.5px]" style={{ color: active ? accent : "var(--color-ink-3)" }}>{sub}</span></span>
  </div>;
}

const INK: Record<Mark, string> = { passed: "var(--color-pass)", failed: "var(--color-fail)", open: "var(--color-warn)", running: "", waiting: "var(--color-ink-4)", "": "" };
const SIGN: Partial<Record<Mark, typeof Check>> = { passed: Check, failed: X, open: CircleHalf };

/** Where a wire ends on a card. */
const Port = ({ left, on, at }: { left?: boolean; on: boolean; at: number }) => <span className={"absolute size-[7px] rounded-full border " + (on ? "border-ink-2 bg-ink" : "border-line-strong bg-surface-3")} style={{ top: at - 3.5, [left ? "left" : "right"]: -4 }} />;

/** One piece of work: what it reads, what it computes with, and what came out. */
function Work({ card, wires, faded, onOver, onPick }: { card: Card; wires: Wire[]; faded: boolean; onOver: (key: string) => void; onPick: () => void }) {
  const color = STAGE[card.stage].color, busy = card.mark === "running", Sign = SIGN[card.mark];
  /** Where wires touch this side of the card. */
  const ends = (x: number) => [...new Map(wires.flatMap((w) => [["from", w] as const, ["to", w] as const]).filter(([side, w]) => w.ends[side === "from" ? 0 : 1] === card.key && w[side][0] === x).map(([side, w]) => [w[side][1] - card.y, w.state !== "idle"] as const))];
  return <button type="button" aria-label={`${card.title}: ${card.mark || "ready"}`} onClick={(e) => { e.stopPropagation(); onPick(); }} onPointerEnter={() => onOver(card.key)} onPointerLeave={() => onOver("")}
    className={"absolute rounded-lg border bg-surface-2 text-left text-[11.5px] leading-none transition-[opacity,border-color] duration-200 hover:border-ink-4 " + (card.mark === "waiting" ? "border-line " : "border-line-strong ") + (faded ? "opacity-40" : "")}
    style={{ left: card.x, top: card.y, width: CARD, height: card.h, ...(busy ? { borderColor: color, boxShadow: `0 0 0 3px color-mix(in oklab, ${color} 14%, transparent)` } : {}) }}>
    {ends(card.x).map(([y, on]) => <Port key={`in${y}`} left on={on} at={y} />)}{ends(card.x + CARD).map(([y, on]) => <Port key={`out${y}`} on={on} at={y} />)}
    <span className="flex h-[46px] flex-col justify-center gap-1.5 px-2.5">
      <span className="flex items-center gap-1.5"><b title={card.title} className={"min-w-0 flex-1 truncate py-px text-xs font-semibold " + (card.mark === "waiting" ? "text-ink-3" : "text-ink")}>{card.title}</b>
        {busy ? <span className="ov-working relative size-3 rounded-full" style={{ ["--stage" as string]: color }}><span className="absolute inset-[2px] rounded-full bg-surface-2" /></span> : Sign && <span key={card.mark} className="ov-land" style={{ color: INK[card.mark] }}><Sign size={13} className="[stroke-width:3]" /></span>}</span>
      <span className="flex justify-between gap-2 text-[11px] text-ink-4"><span className="truncate py-px" title={card.tool}>{card.tool}</span><span className="shrink-0 font-mono" style={busy ? { color } : undefined}>{card.time}</span></span>
    </span>
    {card.lines.map((l, i) => <span key={i} title={l.full} className={"flex h-[21px] items-center gap-2 px-2.5 " + (i ? "" : "shadow-[0_-1px_0_var(--color-line)]")}>
      {l.mark && <span className="size-1.5 shrink-0 rounded-full" style={{ background: INK[l.mark] }} />}
      <span className={"min-w-0 truncate py-1 " + (!l.value ? "text-ink-2" : l.key === "reads" || l.key === "needs" ? "shrink-0 text-ink-3" : "text-ink-3")}>{l.name}</span>
      {l.value && <span className={"ml-auto truncate py-1 " + (l.key === "reads" || l.key === "needs" ? "min-w-0 " : "max-w-[72%] shrink-0 ") + (/\d/.test(l.value) ? "font-mono text-[11px] tabular-nums " : "") + (l.mark === "failed" ? "text-fail" : l.changed ? "text-copper-2" : "text-ink")}>{l.value}</span>}</span>)}
    {!!card.tries.length && <span className="flex flex-wrap gap-[5px] px-2.5 pt-1.5">{card.tries.map((t) => <span key={t.id} title={t.words + (t.best ? "\nBuilt" : "")}
      className={"relative size-[15px] rounded-[4px] " + (t.best ? "outline-[1.5px] outline-offset-[1.5px] outline-ink outline" : "")} style={{ background: t.mark === "running" ? color : t.mark === "waiting" ? "var(--color-surface-3)" : INK[t.mark], opacity: t.mark === "failed" ? 0.55 : 1, animation: t.mark === "running" ? "ovBlink 1s ease-in-out infinite alternate" : undefined }} />)}</span>}
    {!!card.more && <span className="flex h-[21px] items-center px-2.5 text-[11px] text-ink-4">{card.more} more</span>}
  </button>;
}

/** The wires between the cards. Work that is going on runs along them, and the card under the pointer shows its own. */
function Wires({ wires, over }: { wires: Wire[]; over: string }) {
  return <g fill="none">{wires.map(({ from: [x1, y1], to: [x2, y2], state, ends, stage }, i) => {
    const [a, b] = x1 === x2 ? [x1 - 10, x1 - 10] : [(x1 + x2) / 2, (x1 + x2) / 2], mine = !!over && ends.includes(over), color = state === "live" || mine ? STAGE[stage].color : state === "done" ? "#5d5d66" : "var(--color-line)";
    return <path key={i} d={`M${x1},${y1}C${a},${y1} ${b},${y2} ${x2},${y2}`} stroke={color} strokeWidth={mine ? 1.75 : 1.25} opacity={over && !mine ? 0.25 : 1} className={state === "live" ? "ov-flow" : "transition-[opacity] duration-200"} />;
  })}</g>;
}

function Track({ run, height, cards, wires }: { run: Detail; height: number; cards: Card[]; wires: ReactNode }) {
  const { loop } = run, at = ORDER.map((s) => state(run, s)), current = loop.at(-1), done = run.status === "verified" || run.status === "partial";
  // What a correction started does not come along the line.
  const cameBack = sentTo(loop.at(-2) ?? ({} as Attempt)).length > 0;
  const notes: ReactNode[] = [], lines: ReactNode[] = [];
  let top = Y - HIGH / 2;
  for (const from of ORDER) for (const to of ORDER.slice(0, ORDER.indexOf(from) + 1)) {
    const key = `${from}>${to}`, taken = (a: Attempt) => a.stage === from && sentTo(a).includes(to), count = loop.filter(taken).length;
    if (!count) continue;
    const latest = loop.findLastIndex(taken), live = current?.status === "running" && current.stage === to && latest === loop.length - 2;
    const fixed = at[ORDER.indexOf(from)].passed && at[ORDER.indexOf(from)].at > latest;
    const color = `var(--color-${live ? "warn" : fixed ? "pass" : "fail"})`, way = from === to ? null : back(from, to);
    if (way) {
      const { x1, x2, y, top: end } = way, r = 14;
      top = Math.min(top, y);
      lines.push(<g key={key}><path d={`M${x1},${end}V${y + r}A${r},${r} 0 0 0 ${x1 - r},${y}H${x2 + r}A${r},${r} 0 0 0 ${x2},${y + r}V${end - 6}`} stroke={color} strokeWidth={2} className={live ? "ov-flow" : ""} />
        <path d={`M${x2},${end - 1}l-5,-8h10z`} fill={color} /></g>);
    }
    // Fixing its own work: the note alone, below its box.
    notes.push(<span key={key} title={why(loop[latest].sent_to![to]![0])} className="absolute flex -translate-x-1/2 -translate-y-1/2 items-center gap-1 rounded-md border bg-ground px-2 py-0.5 text-xs font-medium"
      style={{ left: way ? (way.x1 + way.x2) / 2 : PLACE[from], top: way?.y ?? Y + HIGH / 2 + 19, maxWidth: way ? Math.min(196, way.x1 - way.x2 - 36) : 196, color, borderColor: color }}>{fixed ? <Check size={11} className="shrink-0" /> : <Undo size={11} className="shrink-0" />}
      <span className="truncate">{str(loop[latest].sent_to![to]![0].name) || "Sent back"}</span>{count > 1 && <span className="shrink-0 font-mono text-[11px]">×{count}</span>}</span>);
  }
  const stops = [GOAL + GATE / 2, ...ORDER.flatMap((s) => [PLACE[s] - WIDE / 2, PLACE[s] + WIDE / 2]), RESULT - GATE / 2];
  return { notes, top: top - 20, svg: <svg aria-hidden width={W} height={height} fill="none" className="absolute inset-0">
    <defs>{ORDER.map((s, n) => <linearGradient key={s} id={`ov-to-${s}`} gradientUnits="userSpaceOnUse" x1={stops[2 * n]} x2={stops[2 * n + 1]} y1="0" y2="0"><stop stopColor={n ? STAGE[ORDER[n - 1]].color : "var(--color-ink-3)"} /><stop offset="1" stopColor={STAGE[s].color} /></linearGradient>)}</defs>
    {ORDER.concat("audit").map((s, n) => {
      const x1 = stops[2 * n], x2 = stops[2 * n + 1], line = `M${x1},${Y}H${x2}`;
      const live = n < 4 && at[n].busy && !cameBack, on = n === 0 ? loop.length > 0 : n === 4 ? done : at[n - 1].passed && at[n].at > at[n - 1].at && !at[n].stale;
      return <g key={n} strokeWidth={2}><path d={line} stroke={live ? `url(#ov-to-${s})` : WIRE} />
        {live ? [0, 1, 2].map((k) => <circle key={k} r={3.5} cy={Y} fill={STAGE[s].color} className="ov-packet" style={{ ["--from" as string]: `${x1 + 5}px`, ["--to" as string]: `${x2 - 5}px`, animationDelay: `${k * -0.5}s` }} />)
          : on && <path d={line} stroke="var(--color-pass)" className="ov-draw" />}</g>;
    })}
    {/* What a stage works with hangs on it. The cards cover the line where they stand. */}
    {ORDER.map((s) => { const last = cards.findLast((c) => c.stage === s); return last && <path key={s} d={`M${PLACE[s]},${Y + HIGH / 2 + 6}V${last.y}`} stroke={WIRE} strokeWidth={1.5} strokeDasharray="5 5" />; })}
    {lines}{wires}</svg> };
}

const together = (parts: NonNullable<Attempt["parts"]>) => {
  const now = parts.filter((p) => p.status === "running").map((p) => p.title);
  return `${parts.filter((p) => p.ended).length} of ${parts.length} done${now.length ? `, now ${now.join(", ")}` : ""}`;
};

function headline(item: Attempt) {
  const failed = Object.values(item.sent_to ?? {}).flat(), changed = Object.entries(item.changed ?? {});
  return item.status === "running" && item.phase === "search" ? "Trying sizes" : failed.length ? why(failed[0]) + (failed.length > 1 ? ` (+${failed.length - 1} more)` : "")
    : changed.length ? changed.slice(0, 2).map(([k, [a, b]]) => `${named(k).name} ${num(a) || "none"} → ${sized(k, b) || "none"}`).join(", ") + (changed.length > 2 ? ` (+${changed.length - 2} more)` : "")
    : item.rows?.length ? `${good(item)} of ${item.rows.length} ${item.stage === "audit" ? "requirements accepted" : "checks pass"}`
    : item.status === "running" ? (item.phase === "service" ? (item.parts ? together(item.parts) : "Running") : "Agent at work") : item.worked ? "First version" : "";
}

const spent = (a: { at?: string; ended?: string }) => lasted(a.at, a.ended);

function AttemptCard({ item, open, onOpen }: { item: Attempt; open: boolean; onOpen: () => void }) {
  const back = sentTo(item);
  return (
    <button type="button" aria-pressed={open} onClick={onOpen}
      className={"flex h-full w-52 shrink-0 flex-col rounded-xl border p-2.5 text-left text-xs " + (open ? "border-ink-3 bg-surface-2" : "border-line bg-surface-1 hover:border-line-strong")}>
      <span className="flex items-center gap-1.5">
        <Bot stage={item.stage} size={18} mood={item.status === "running" ? "work" : "idle"} />
        <b className="font-medium">{STAGE[item.stage].label}</b><span className="text-ink-4">{item.attempt}</span>
        <span className="ml-auto"><Outcome status={item.status} stage={item.stage} /></span>
      </span>
      <span className="mt-1.5 line-clamp-2 leading-snug text-ink-2">
        {headline(item)}
      </span>
      <span className="mt-auto flex items-center justify-between pt-1.5 text-ink-4">
        {back.length ? <span className="flex items-center gap-1 text-fail"><Undo size={11} />to {back.map((s) => STAGE[s].label).join(" and ")}</span>
          : <span>{item.stage !== "design" && item.stage !== "audit" && item.status !== "running" && !item.worked ? "Rerun" : ""}</span>}
        <span>{spent(item)}</span>
      </span>
    </button>
  );
}

function AttemptDetail({ item, onClose }: { item: Attempt; onClose: () => void }) {
  const failed = Object.entries(item.sent_to ?? {});
  const changed = Object.entries(item.changed ?? {});
  return (
    <aside aria-label={`${STAGE[item.stage].label} attempt ${item.attempt}`}
      className="ov-fade-in flex h-56 shrink-0 flex-col border-t border-line bg-surface-1 text-xs">
      <div className="flex shrink-0 items-center gap-2 px-3 py-2">
        <Bot stage={item.stage} size={22} /><p className="text-sm font-semibold">{STAGE[item.stage].label} {item.attempt}</p>
        <Outcome status={item.status} stage={item.stage} />
        <button type="button" aria-label="Close" onClick={onClose} className="ml-auto text-ink-3 hover:text-ink"><X size={14} /></button>
      </div>
      <div className="min-h-0 flex-1 gap-6 overflow-y-auto px-3 pb-3 [&>section]:mb-4 [&>section]:break-inside-avoid [columns:20rem]">
        {failed.map(([to, rows]) => <section key={to}>
          <h3 className="mb-1.5 flex items-center gap-1.5 font-medium text-fail"><Undo size={12} />Sent back to {isStage(to) ? STAGE[to].label : to}</h3>
          <ul className="space-y-1.5">{rows?.map((r, i) => <li key={i} className="rounded-lg bg-surface-2 p-2 text-ink-2">{why(r)}
            {!!r.reason && <span className="mt-1 block whitespace-pre-wrap break-words text-ink-3">{str(r.reason)}</span>}</li>)}</ul>
        </section>)}
        {!!changed.length && <section><h3 className="mb-1.5 font-medium">Changed</h3>
          <ul className="space-y-1 font-mono text-[11px]">{changed.map(([k, [a, b]]) => <li key={k} title={k} className="break-words text-ink-3">{named(k).name}: {num(a) || "none"} → <span className="text-ink">{sized(k, b) || "none"}</span></li>)}</ul></section>}
        {!!item.moved?.length && <section><h3 className="mb-1.5 font-medium text-warn">Changed limits</h3>
          <ul className="ml-4 list-disc space-y-1 text-ink-3">{item.moved.map((m) => <li key={m}>{m}</li>)}</ul></section>}
        {item.search && <section><h3 className="mb-1.5 font-medium">{item.search.designs.length} sizes tried at once</h3>
          <ul className="space-y-1">{item.search.designs.map((d) => <li key={d.id} title={tryWords(d)} className="flex justify-between gap-2 border-b border-line pb-1 text-ink-3">
            <span className="min-w-0 truncate">{tryWords(d).split("\n")[0]}{item.search!.best === d.id && <b className="ml-2 text-ink">Built</b>}</span><Outcome status={d.status === "error" ? "failed" : d.status} /></li>)}</ul></section>}
        {!!item.parts?.length && <section><h3 className="mb-1.5 font-medium">Parallel simulations</h3>
          <ul className="space-y-1">{item.parts.map((p) => <li key={p.step} className="flex justify-between gap-2 border-b border-line pb-1">
            <span className="text-ink-2">{p.title}</span><Outcome status={p.status} time={spent(p)} /></li>)}</ul></section>}
        {!!item.rows?.length && <section><h3 className="mb-1.5 font-medium">{item.stage === "audit" ? "Audit findings" : "Measurements"}</h3>
          <ul className="space-y-1">{item.rows.map((r, i) => <li key={i} className="flex justify-between gap-2 border-b border-line pb-1">
            <span className="text-ink-3">{str(r.name)}{item.stage === "audit" && !!r.reason && <span className="mt-0.5 block text-ink-4">{str(r.reason)}</span>}</span>
            <span className={"shrink-0 text-right font-mono text-[11px] " + tone(rowState(r))}>{item.stage === "audit" ? { passed: "Verified", failed: "Failed", needs_physical_test: "Not verified" }[rowState(r)] : <>{num(r.measured)} {str(r.unit)}</>}<br /><span className="text-ink-4">{str(r.limit)}</span></span></li>)}</ul></section>}
        {!failed.length && !changed.length && !item.rows?.length && !item.parts?.length && <p className="text-ink-3">No measurements.</p>}
      </div>
    </aside>
  );
}

/** `brief`: without the history of the loop, where the workflow is one pane of several. */
export function Canvas({ run, brief = false }: { run: Detail; brief?: boolean }) {
  const [stage, setStage] = useState<StageName | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const pane = useRef<HTMLDivElement>(null), held = useRef<number[] | null>(null);
  const [room, setRoom] = useState([W, 600]);
  useEffect(() => {
    const watch = new ResizeObserver(([{ contentRect: { width, height } }]) => setRoom([Math.max(width, 260), height]));
    if (pane.current) watch.observe(pane.current);
    return () => watch.disconnect();
  }, []);
  const [over, setOver] = useState(""), [view, setView] = useState<{ k: number; x: number; y: number } | null>(null);
  const { cards, wires, height } = flow(run, useNow(run.status === "running")), near = new Set(wires.flatMap((w) => (w.ends.includes(over) ? w.ends : [])));
  const { svg, notes, top } = Track({ run, height, cards, wires: <Wires wires={wires} over={over} /> }), size = [W, height - top];
  // As large as the pane is wide. A long column may be moved up rather than shrink everything to nothing.
  const wide = (room[0] - 16) / W, fit = Math.min(1.3, wide, Math.max((room[1] - 16) / size[1], 0.7 * wide)), at = seat(view ? { ...view, k: Math.max(view.k, fit) } : { k: fit, x: 8, y: 8 }, room, size);
  const zoom = (by: number, [x, y] = [room[0] / 2, room[1] / 2]) => { const k = Math.min(2, Math.max(fit, at.k * by)); setView(k === fit ? null : { k, x: x - ((x - at.x) * k) / at.k, y: y - ((y - at.y) * k) / at.k }); };
  // The wheel moves the drawing, and with Ctrl it zooms where the pointer is. What it takes must not scroll the page as well.
  useEffect(() => {
    const el = pane.current, turn = (e: WheelEvent) => {
      if (e.ctrlKey || e.metaKey) { const box = el!.getBoundingClientRect(); e.preventDefault(); return zoom(Math.exp(-e.deltaY * 0.0015), [e.clientX - box.left, e.clientY - box.top]); }
      const next = seat({ k: at.k, x: at.x - e.deltaX, y: at.y - e.deltaY }, room, size);
      if (next.x !== at.x || next.y !== at.y) { e.preventDefault(); setView(next); }
    };
    el?.addEventListener("wheel", turn, { passive: false });
    return () => el?.removeEventListener("wheel", turn);
  });
  const shown = run.loop.map((item, i) => ({ item, i })).filter(({ item }) => !stage || item.stage === stage);
  return (
    <div className="flex h-full flex-col">
      <div ref={pane} role="group" aria-label="The loop" onClick={() => { setStage(null); setOpen(null); }} className="ov-dots relative min-h-0 flex-1 touch-none select-none overflow-hidden"
        onPointerDown={(e) => { if (!(e.target as Element).closest("button")) { e.currentTarget.setPointerCapture(e.pointerId); held.current = [e.clientX - at.x, e.clientY - at.y]; } }}
        onPointerMove={(e) => { if (held.current) setView(seat({ k: at.k, x: e.clientX - held.current[0], y: e.clientY - held.current[1] }, room, size)); }}
        onPointerUp={() => { held.current = null; }} onPointerCancel={() => { held.current = null; }}>
        <div className="absolute left-0 top-0 origin-top-left" style={{ width: W, height, transform: `translate(${at.x}px,${at.y - top * at.k}px) scale(${at.k})` }}>
          {svg}
          <Gate title="Goal" sub="Start" x={GOAL} accent="var(--color-design)" active={run.loop.length > 0 || run.status === "running"} start><Target size={22} /></Gate>
          {(() => {
            const end = run.status === "verified" ? { title: "Verified", sub: "Delivered", accent: "var(--color-pass)", active: true, icon: <Check size={22} /> }
              : run.status === "partial" ? { title: "Partly ok", sub: "Review", accent: "var(--color-warn)", active: true, icon: <CircleHalf size={22} /> }
              : run.status === "stopped" ? { title: "Stopped", sub: "Halted", accent: "var(--color-fail)", active: true, icon: <Stop size={22} /> }
              : run.resumes_at ? { title: "Paused", sub: "Goes on", accent: "var(--color-warn)", active: true, icon: <Clock size={22} /> }
              : run.status === "failed" || run.status === "error" ? { title: "Not met", sub: "Stopped", accent: "var(--color-fail)", active: true, icon: <Stop size={22} /> }
              : { title: "Finish", sub: "Stop", accent: "var(--color-ink-3)", active: false, icon: <PackageCheck size={22} /> };
            return <Gate title={end.title} sub={end.sub} x={RESULT} accent={end.accent} active={end.active}>{end.icon}</Gate>;
          })()}
          {ORDER.map((s) => <Station key={s} run={run} stage={s} picked={stage === s} held={cards.some((c) => c.stage === s)} onPick={(at) => { setStage(s); setOpen(at < 0 ? null : at); }} />)}
          {cards.map((c) => <Work key={c.key} card={c} wires={wires} faded={!!over && over !== c.key && !near.has(c.key)} onOver={setOver} onPick={() => { const at = run.loop.findLastIndex((a) => a.stage === c.stage); setStage(c.stage); setOpen(at < 0 ? null : at); }} />)}{notes}
        </div>
        <div role="group" aria-label="Zoom" onClick={(e) => e.stopPropagation()} className="absolute bottom-3 left-3 flex gap-1.5">
          {([["Fit to view", Maximize, () => setView(null)], ["Zoom in", Plus, () => zoom(1.25)], ["Zoom out", Minus, () => zoom(0.8)]] as const).map(([name, Icon, go]) =>
            <button key={name} type="button" aria-label={name} title={name} onClick={go} className="grid size-7 place-items-center rounded-md border border-line-strong bg-surface-1 text-ink-3 hover:bg-surface-3 hover:text-ink"><Icon size={14} /></button>)}
        </div>
      </div>
      {open !== null && run.loop[open] && <AttemptDetail item={run.loop[open]} onClose={() => setOpen(null)} />}
      {brief ? null : run.loop.length ? <section aria-label="Loop history" className="shrink-0 border-t border-line bg-surface-0">
        <p className="flex items-center gap-2 px-3 pt-2 text-xs"><b className="font-medium">Loop</b>
          <span className="text-ink-3">{run.fixes ? `${run.fixes} fix${run.fixes > 1 ? "es" : ""}` : "No fixes yet"}</span>
          {stage && <button type="button" onClick={() => setStage(null)} className="ml-auto text-ink-3 hover:text-ink">All stages</button>}</p>
        <div className="flex h-32 gap-2 overflow-x-auto p-3 pt-2">
          {shown.map(({ item, i }) => <AttemptCard key={i} item={item} open={open === i} onOpen={() => setOpen(open === i ? null : i)} />)}
        </div>
      </section> : (!run.answer && run.status !== "waiting" && run.status !== "queued" && run.status !== "running") &&
        <p className="shrink-0 border-t border-line px-3 py-2 text-xs text-ink-3">Older run: only its plan was recorded.</p>}
    </div>
  );
}
