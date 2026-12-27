import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Outcome } from "@/components/studio/Status";
import { Bot, isStage, moodOf, ORDER, STAGE } from "@/components/studio/stages";
import { CARD, flow, LINE, lasted, named, PLACE, sized, tryWords, W, type Card, type Mark, type Wire } from "@/lib/flow";
import { num, str, tone, useNow, type Attempt, type Detail, type Result, type StageName } from "@/lib/api";
import { Check, CircleHalf, PackageCheck, Stop, Target, Undo, X } from "@/lib/keyline";

/** One line from the goal trigger to the finish/stop terminal. Spacious 92px bot discs keep bots free with all n8n animations. */
const Y = LINE, DISC = 92, GATE_W = 58, GATE_H = 48, GOAL = 46, RESULT = W - 46;

/** The way back over `hops` stages. A longer one goes around the shorter ones and never crosses them. */
function arch(from: StageName, to: StageName) {
  const hops = ORDER.indexOf(from) - ORDER.indexOf(to), side = 36 - 10 * hops, r = DISC / 2 + 1;
  const x1 = PLACE[from] - side, x2 = PLACE[to] + side, y = Y - Math.sqrt(r * r - side * side), high = 16 + 32 * hops;
  return { path: `M${x1},${y}C${x1},${y - high * 1.33} ${x2},${y - high * 1.33} ${x2},${y}`, x: x2, y, noteX: (x1 + x2) / 2, noteY: y - high };
}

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

/** One worker on its disc. The rim is a gauge: how much of what it measured passes. */
function Station({ run, stage, picked, onPick }: { run: Detail; stage: StageName; picked: boolean; onPick: (at: number) => void }) {
  const { at, last, busy, passed, count, stale } = state(run, stage), all = last?.rows?.length ?? 0;
  const part = all ? good(last!) / all : passed ? 1 : 0, ended = !busy && !stale && (last?.status === "passed" || last?.status === "failed");
  const bad = all ? last!.rows!.filter((r) => rowState(r) === "failed").length / all : passed ? 0 : 1; // the rest could not be tested here
  const rim: CSSProperties = busy ? { ["--stage" as string]: STAGE[stage].color } : !ended ? { background: "var(--color-line-strong)" }
    : { background: `conic-gradient(var(--color-pass) ${part * 100}%, var(--color-warn) 0 ${100 - bad * 100}%, var(--color-fail) 0)` };
  const note = busy ? (last!.attempt > 1 ? `Round ${last!.attempt}` : "Running") : stale ? "Reruns next" : all ? `${good(last!)} of ${all} ${stage === "audit" ? "accepted" : "pass"}`
    : last?.status === "failed" ? "Sent back" : passed ? "Done" : last?.status === "stopped" ? "Stopped" : STAGE[stage].does;
  const portCol = busy ? STAGE[stage].color : ended && last?.status === "passed" ? "var(--color-pass)" : ended ? "var(--color-fail)" : "color-mix(in oklab, var(--color-ink-4) 75%, transparent)";
  return <button type="button" aria-pressed={picked} aria-label={`${STAGE[stage].label}: ${note || "at work"}`} onClick={(e) => { e.stopPropagation(); onPick(at); }}
    className="group absolute rounded-full transition-transform duration-200 hover:-translate-y-0.5" style={{ left: PLACE[stage] - DISC / 2, top: Y - DISC / 2, width: DISC, height: DISC }}>
    <span className={"absolute inset-0 rounded-full " + (busy ? "ov-working" : "")} style={rim} />
    <span className={"absolute inset-[4px] flex items-center justify-center overflow-hidden rounded-full " + (picked ? "bg-surface-3" : "bg-surface-1 group-hover:bg-surface-2")}><Bot stage={stage} size={48} mood={stale ? "idle" : moodOf(last, busy, run.steps)} /></span>
    <span className="absolute -left-1 top-1/2 size-2 -translate-y-1/2 rounded-full border-[1.5px] border-ground" style={{ background: portCol }} />
    <span className="absolute -right-1 top-1/2 size-2 -translate-y-1/2 rounded-full border-[1.5px] border-ground" style={{ background: portCol }} />
    {ended && <span key={at} className={"ov-land absolute bottom-0 right-0 flex size-[22px] items-center justify-center rounded-full border-2 border-ground text-ground " + (last?.status === "passed" ? "bg-pass" : "bg-fail")}>{last?.status === "passed" ? <Check size={12} /> : <Undo size={12} />}</span>}
    {count > 1 && <span title={`${count} rounds`} className="absolute right-0 top-0.5 rounded-full border-2 border-ground bg-surface-3 px-1.5 font-mono text-[11px] leading-4 text-ink-2">{count}</span>}
    <span className="pointer-events-none absolute left-1/2 top-full mt-2 w-[130px] -translate-x-1/2 text-center leading-tight">
      <span className="block text-sm font-semibold text-ink">{STAGE[stage].label}</span><span className="mt-0.5 block h-4 truncate text-xs text-ink-3">{note}</span></span>
  </button>;
}

/** Sculptural n8n-style Start (Goal) and Finish/Stop terminal nodes at either end of the workflow line. */
function Gate({ title, sub, x, accent, active, start, children }: { title: string; sub: string; x: number; accent: string; active: boolean; start: boolean; children: ReactNode }) {
  const radius = start ? "24px 12px 12px 24px" : "12px 24px 24px 12px";
  return <div className="absolute flex items-center justify-center border-[1.5px] bg-surface-2"
    style={{ left: x - GATE_W / 2, top: Y - GATE_H / 2, width: GATE_W, height: GATE_H, borderRadius: radius, borderColor: active ? `color-mix(in oklab, ${accent} 78%, transparent)` : "color-mix(in oklab, var(--color-ink-4) 62%, transparent)" }}>
    <span className="flex size-[30px] items-center justify-center rounded-full" style={{ background: active ? `color-mix(in oklab, ${accent} 22%, transparent)` : "var(--color-surface-3)", color: active ? accent : "var(--color-ink-2)" }}>{children}</span>
    <span className="absolute size-2 rounded-full border-[1.5px] border-ground" style={{ [start ? "right" : "left"]: -4, top: GATE_H / 2 - 4, background: active ? accent : "var(--color-ink-4)" }} />
    <span className="pointer-events-none absolute left-1/2 w-[92px] -translate-x-1/2 text-center leading-tight" style={{ top: GATE_H / 2 + DISC / 2 + 7 }}>
      <span className="block text-[13.5px] font-semibold text-ink">{title}</span>
      <span className="mt-0.5 block truncate text-[11.5px]" style={{ color: active ? accent : "var(--color-ink-3)" }}>{sub}</span>
    </span>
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
    className={"absolute rounded-[10px] border bg-surface-1 text-left text-[11.5px] leading-none transition-[opacity,border-color] duration-200 hover:border-ink-4 " + (card.mark === "waiting" ? "border-line " : "border-line-strong ") + (faded ? "opacity-40" : "")}
    style={{ left: card.x, top: card.y, width: CARD, height: card.h, ...(busy ? { borderColor: color, boxShadow: `0 0 0 3px color-mix(in oklab, ${color} 14%, transparent)` } : {}) }}>
    {ends(card.x).map(([y, on]) => <Port key={`in${y}`} left on={on} at={y} />)}{ends(card.x + CARD).map(([y, on]) => <Port key={`out${y}`} on={on} at={y} />)}
    <span className="flex h-[46px] flex-col justify-center gap-1.5 px-2.5">
      <span className="flex items-center gap-1.5"><b title={card.title} className={"min-w-0 flex-1 truncate py-px text-xs font-semibold " + (card.mark === "waiting" ? "text-ink-3" : "text-ink")}>{card.title}</b>
        {busy ? <span className="ov-working relative size-3 rounded-full" style={{ ["--stage" as string]: color }}><span className="absolute inset-[2px] rounded-full bg-surface-1" /></span> : Sign && <span key={card.mark} className="ov-land" style={{ color: INK[card.mark] }}><Sign size={13} className="[stroke-width:3]" /></span>}</span>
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

function Track({ run, height, wires }: { run: Detail; height: number; wires: ReactNode }) {
  const { loop } = run, at = ORDER.map((s) => state(run, s)), current = loop.at(-1), done = run.status === "verified" || run.status === "partial";
  // What a correction started does not come along the line.
  const cameBack = sentTo(loop.at(-2) ?? ({} as Attempt)).length > 0;
  const notes: ReactNode[] = [], lines: ReactNode[] = [];
  for (const from of ORDER) for (const to of ORDER.slice(0, ORDER.indexOf(from) + 1)) {
    const key = `${from}>${to}`, taken = (a: Attempt) => a.stage === from && sentTo(a).includes(to), count = loop.filter(taken).length;
    if (!count && (to !== "design" || from === "design")) continue;
    const latest = loop.findLastIndex(taken), live = !!count && current?.status === "running" && current.stage === to && latest === loop.length - 2;
    const fixed = !!count && at[ORDER.indexOf(from)].passed && at[ORDER.indexOf(from)].at > latest;
    const color = `var(--color-${live ? "warn" : fixed ? "pass" : count ? "fail" : "line-strong"})`, way = from === to ? null : arch(from, to);
    if (way) lines.push(<g key={key} stroke={color} strokeWidth={count ? 2 : 1.25} strokeLinecap="round">
      <path d={way.path} className={live ? "ov-flow" : ""} strokeDasharray={count ? undefined : "1 6"} />
      {!!count && <path d="M-5,-5.5L0,0L5,-5.5" transform={`translate(${way.x},${way.y})`} />}</g>);
    // Fixing its own work: the note alone, on top of its disc.
    if (count) notes.push(<span key={key} title={why(loop[latest].sent_to![to]![0])} className="absolute flex max-w-[208px] -translate-x-1/2 -translate-y-1/2 items-center gap-1 rounded-full border bg-ground px-2.5 py-0.5 text-xs font-medium"
      style={{ left: way?.noteX ?? PLACE[from], top: way?.noteY ?? Y - DISC / 2 - 4, color, borderColor: color }}>{fixed ? <Check size={11} className="shrink-0" /> : <Undo size={11} className="shrink-0" />}
      <span className="truncate">{str(loop[latest].sent_to![to]![0].name) || "Sent back"}</span>{count > 1 && <span className="shrink-0 font-mono text-[11px]">×{count}</span>}</span>);
  }
  const stops = [GOAL + GATE_W / 2, ...ORDER.flatMap((s) => [PLACE[s] - DISC / 2, PLACE[s] + DISC / 2]), RESULT - GATE_W / 2];
  return { notes, svg: <svg aria-hidden width={W} height={height} fill="none" className="absolute inset-0">
    <defs>{ORDER.map((s, n) => <linearGradient key={s} id={`ov-to-${s}`} x1="0" x2="1" y1="0" y2="0"><stop stopColor={n ? STAGE[ORDER[n - 1]].color : "var(--color-ink-3)"} /><stop offset="1" stopColor={STAGE[s].color} /></linearGradient>)}</defs>
    {ORDER.concat("audit").map((s, n) => {
      const x1 = stops[2 * n], x2 = stops[2 * n + 1], wide = x2 - x1;
      const live = n < 4 && at[n].busy && !cameBack, on = n === 0 ? loop.length > 0 : n === 4 ? done : at[n - 1].passed && at[n].at > at[n - 1].at && !at[n].stale;
      return <g key={n}><rect x={x1} y={Y - 3.5} width={wide} height={7} rx={3.5} fill="var(--color-surface-2)" />
        {live ? <><rect x={x1} y={Y - 3.5} width={wide} height={7} rx={3.5} fill={`url(#ov-to-${s})`} opacity={0.42} />{[0, 1, 2].map((k) => <circle key={k} r={3} cy={Y} fill={STAGE[s].color} className="ov-packet" style={{ ["--from" as string]: `${x1 + 5}px`, ["--to" as string]: `${x2 - 5}px`, animationDelay: `${k * -0.5}s` }} />)}</>
          : on && <rect x={x1} y={Y - 2} width={wide} height={4} rx={2} fill="var(--color-pass)" className="ov-draw" />}</g>;
    })}{lines}{wires}</svg> };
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
  const pane = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState([W, 600]);
  useEffect(() => {
    const watch = new ResizeObserver(([{ contentRect: { width, height } }]) => setRoom([Math.max(width, 260), height]));
    if (pane.current) watch.observe(pane.current);
    return () => watch.disconnect();
  }, []);
  const [over, setOver] = useState("");
  const { cards, wires, height } = flow(run, useNow(run.status === "running")), near = new Set(wires.flatMap((w) => (w.ends.includes(over) ? w.ends : [])));
  // As large as the pane is wide. A long column may be scrolled rather than shrink everything to nothing.
  const scale = Math.min(1.3, room[0] / W, Math.max(room[1] / height, 0.85 * room[0] / W));
  const { svg, notes } = Track({ run, height, wires: <Wires wires={wires} over={over} /> });
  const shown = run.loop.map((item, i) => ({ item, i })).filter(({ item }) => !stage || item.stage === stage);
  return (
    <div className="flex h-full flex-col">
      <div ref={pane} role="group" aria-label="The loop" onClick={() => { setStage(null); setOpen(null); }} className="ov-dots flex min-h-0 flex-1 overflow-y-auto overflow-x-hidden p-2">
        <div className="relative m-auto shrink-0" style={{ width: W * scale, height: height * scale }}><div className="absolute left-0 top-0 origin-top-left" style={{ width: W, height, transform: `scale(${scale})` }}>
          {svg}
          <Gate title="Goal" sub="Start" x={GOAL} accent="var(--color-design)" active={run.loop.length > 0 || run.status === "running"} start><Target size={16} /></Gate>
          {(() => {
            const end = run.status === "verified" ? { title: "Verified", sub: "Delivered", accent: "var(--color-pass)", active: true, icon: <Check size={16} /> }
              : run.status === "partial" ? { title: "Partly ok", sub: "Review", accent: "var(--color-warn)", active: true, icon: <CircleHalf size={16} /> }
              : run.status === "stopped" ? { title: "Stopped", sub: "Halted", accent: "var(--color-fail)", active: true, icon: <Stop size={16} /> }
              : run.status === "failed" || run.status === "error" ? { title: "Not met", sub: "Stopped", accent: "var(--color-fail)", active: true, icon: <Stop size={16} /> }
              : { title: "Finish", sub: "Stop", accent: "var(--color-ink-3)", active: false, icon: <PackageCheck size={16} /> };
            return <Gate title={end.title} sub={end.sub} x={RESULT} accent={end.accent} active={end.active} start={false}>{end.icon}</Gate>;
          })()}
          {ORDER.map((s) => <Station key={s} run={run} stage={s} picked={stage === s} onPick={(at) => { setStage(s); setOpen(at < 0 ? null : at); }} />)}
          {cards.map((c) => <Work key={c.key} card={c} wires={wires} faded={!!over && over !== c.key && !near.has(c.key)} onOver={setOver} onPick={() => { const at = run.loop.findLastIndex((a) => a.stage === c.stage); setStage(c.stage); setOpen(at < 0 ? null : at); }} />)}{notes}
        </div></div>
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
