import { useEffect, useRef, useState, type ComponentType, type PointerEvent as DragEvent } from "react";
import { Maker } from "@/components/studio/Bench";
import type { Agent, By, Model } from "@/lib/api";
import { Bolt, Check, Search, Star, Workflow } from "@/lib/keyline";

/** Who does the next piece of work, and how hard it thinks. An empty model or effort leaves it to the agent. */
export interface Worker {
  agent: string; model: string; by: By; models: Model[]; agents: Agent[]; choose: (agent: string, model: string) => void;
  efforts: string[]; effort: string; think: (effort: string) => void;
  /** What the model offers beside the level, and what of it is on. */
  modes: string[]; on: string[]; toggle: (mode: string) => void;
  /** Kept at hand by the person, as "agent|model". */
  stars: string[]; star: (key: string) => void;
}

/** The reasoning levels, lightest first, in the words of every agent here. */
export const LEVEL: Record<string, { label: string; about: string }> = {
  minimal: { label: "Minimal", about: "Fastest. For questions." },
  low: { label: "Low", about: "Fast. For small changes." },
  medium: { label: "Medium", about: "Balanced. For most goals." },
  high: { label: "High", about: "Thorough. For demanding goals." },
  xhigh: { label: "Extra high", about: "Extensive. For conflicting limits." },
  max: { label: "Max", about: "Maximum depth. High usage." },
  ultra: { label: "Ultra", about: "Deepest available. Slow, highest usage." },
  persistent: { label: "Persistent", about: "Keeps at it until it is done." },
};

/** What an agent offers beside the level. */
const MODE: Record<string, { label: string; icon: ComponentType<{ size?: number; className?: string }>; about: (agent: string) => string }> = {
  ultracode: { label: "Ultracode", icon: Workflow, about: () => "Several agents share the work. High usage." },
  fast: { label: "Fast", icon: Bolt, about: (agent) => (agent === "claude" ? "Up to 2.5x speed. Billed to usage credits." : "Up to 2x speed. Uses more of your plan.") },
};

const KNOB = 82;
/** The levels on one track. The knob carries the name and is dragged, clicked or moved with the arrow keys. */
function Slide({ all, at, flow, onPick }: { all: string[]; at: string; flow: boolean; onPick: (level: string) => void }) {
  const i = all.indexOf(at), last = Math.max(all.length - 1, 1), spot = (n: number) => `calc(${KNOB / 2}px + (100% - ${KNOB}px) * ${n / last})`;
  const go = (n: number) => { const next = all[Math.min(Math.max(n, 0), all.length - 1)]; if (next && next !== at) onPick(next); };
  const drag = (e: DragEvent<HTMLDivElement>) => { const box = e.currentTarget.getBoundingClientRect(); go(Math.round(((e.clientX - box.left - KNOB / 2) / (box.width - KNOB)) * last)); };
  return <div role="slider" tabIndex={0} aria-label="Reasoning" aria-valuemin={0} aria-valuemax={all.length - 1} aria-valuenow={Math.max(i, 0)} aria-valuetext={i < 0 ? "Auto" : LEVEL[at].label}
    onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); drag(e); }} onPointerMove={(e) => { if (e.buttons) drag(e); }}
    onKeyDown={(e) => { const by = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key]; if (by) { e.preventDefault(); go(i + by); } }}
    className="relative h-8 cursor-pointer touch-none select-none overflow-hidden rounded-full bg-surface-2">
    {i >= 0 && <span className={"absolute inset-y-0 left-0 bg-gradient-to-r from-copper/5 to-copper/40 transition-[width] duration-300 " + (flow ? "ov-stream" : "")} style={{ width: spot(i) }} />}
    {all.map((level, n) => <span key={level} title={LEVEL[level].label} className={"absolute top-1/2 size-1 -translate-x-1/2 -translate-y-1/2 rounded-full " + (n <= i ? "bg-copper" : "bg-ink-4")} style={{ left: spot(n) }} />)}
    {i >= 0 && <span className="absolute inset-y-[3px] flex -translate-x-1/2 items-center justify-center rounded-full bg-copper text-xs font-semibold text-ground shadow-[0_2px_8px_#000a] transition-[left] duration-300 ease-[cubic-bezier(.3,1.4,.5,1)]" style={{ left: spot(i), width: KNOB - 6 }}>{LEVEL[at].label}</span>}
  </div>;
}

const keyOf = (m: Model) => m.agent + "|" + m.id;
/** Every word must be in the name, the agent or the provider. Without words: what is starred, then the short list. */
function matching(models: Model[], stars: string[], only: string, label: (agent: string) => string, words: string) {
  const all = words.toLowerCase().split(/\s+/).filter(Boolean);
  const here = models.filter((m) => !only || (only === "*" ? stars.includes(keyOf(m)) : m.agent === only));
  if (!all.length) return only === "*" ? here : [...here.filter((m) => stars.includes(keyOf(m))), ...here.filter((m) => m.top && !stars.includes(keyOf(m)))];
  return here.filter((m) => { const text = `${m.label} ${label(m.agent)} ${m.id}`.toLowerCase(); return all.every((w) => text.includes(w)); });
}

/** Every model of every agent in one place, and how hard it should think. Any of them can take the next turn. */
export function Models({ worker }: { worker: Worker }) {
  const { agent, model, by, models, agents, choose, efforts, effort, think, modes, on, toggle, stars, star } = worker;
  const [open, setOpen] = useState(0); // how tall it may be, 0: closed
  const [words, setWords] = useState("");
  const [only, setOnly] = useState("");
  const [at, setAt] = useState(0);
  const root = useRef<HTMLSpanElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const label = (id: string) => agents.find((a) => a.id === id)?.label ?? id;
  const found = open ? matching(models, stars, only, label, words).slice(0, 100) : []; // shortcut: a hundred rows, more words find the rest
  const close = () => { setOpen(0); setWords(""); setOnly(""); setAt(0); };
  const pick = (m?: Model) => { if (m) choose(m.agent, m.id); };
  const level = efforts.indexOf(effort), ultra = on.includes("ultracode"), name = ultra ? "Ultracode" : effort ? LEVEL[effort].label : "Auto";
  const step = (by: number) => { const next = efforts[Math.min(Math.max(level + by, 0), efforts.length - 1)]; if (next) think(next); };
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) close(); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  useEffect(() => { root.current?.querySelector('[data-at="true"]')?.scrollIntoView({ block: "nearest" }); }, [at]);
  const filter = (id: string, name: string, icon: React.ReactNode) => <button key={id} type="button" aria-label={name} title={name} aria-pressed={only === id}
    onClick={() => { setOnly(only === id ? "" : id); setAt(0); search.current?.focus(); }}
    className={"flex size-7 items-center justify-center rounded-lg transition-colors " + (only === id ? "bg-surface-3 ring-1 ring-line-strong" : "opacity-60 hover:bg-surface-2 hover:opacity-100")}>{icon}</button>;

  return (
    <span ref={root} className="min-w-0" onKeyDown={(e) => { if (e.key === "Escape" && open) { e.preventDefault(); close(); } }}>
      <button type="button" aria-haspopup="dialog" aria-expanded={!!open} aria-label={`Model: ${by.label}${efforts.length ? `, reasoning ${name}` : ""}${on.includes("fast") ? ", fast" : ""}`} onClick={(e) => (open ? close() : setOpen(Math.max(e.currentTarget.getBoundingClientRect().top - 64, 240)))}
        className={"flex h-8 max-w-[min(18rem,100%)] items-center gap-1.5 rounded-full px-2.5 text-xs text-ink-2 hover:bg-surface-3 hover:text-ink " + (open ? "bg-surface-3" : "")}>
        <Maker by={by} agent={agent} className="size-4" /><span className="truncate">{by.label.replace(/^Claude /, "")}</span>
        {!!efforts.length && <span className="shrink-0 text-ink-3">{name}</span>}
        {on.includes("fast") && <Bolt size={13} className="shrink-0 fill-current text-warn" />}</button>
      {!!open && <div role="dialog" aria-label="Model and reasoning" style={{ maxHeight: open }} className="ov-pop absolute flex flex-col bottom-12 -left-px z-20 w-[min(400px,80vw)] overflow-hidden rounded-2xl border border-line-strong bg-surface-1 shadow-[0_16px_40px_-12px_#000]">
        <label className="flex h-10 shrink-0 items-center gap-2 px-3 text-ink-3"><Search size={14} />
          <input ref={search} autoFocus role="combobox" aria-expanded aria-controls="ov-models" aria-label="Search models" value={words} placeholder={`Search ${models.length} models`} className="w-full bg-transparent text-[13px] text-ink placeholder:text-ink-3 focus:outline-none"
            onChange={(e) => { setWords(e.target.value); setAt(0); }}
            onKeyDown={(e) => {
              if (e.key === "Enter") { pick(found[at]); close(); }
              else if (e.key === "ArrowDown") setAt(Math.min(at + 1, found.length - 1));
              else if (e.key === "ArrowUp") setAt(Math.max(at - 1, 0));
              else if (!words && efforts.length && e.key === "ArrowRight") step(1);
              else if (!words && efforts.length && e.key === "ArrowLeft") step(-1);
              else return;
              e.preventDefault();
            }} /></label>
        <div role="group" aria-label="Show only" className="flex gap-1 border-b border-line px-2 pb-2">
          {filter("*", "Starred", <Star size={15} className={only === "*" ? "fill-copper text-copper" : ""} />)}
          {agents.filter((a) => a.state === "ready").map((a) => filter(a.id, a.label, <Maker by={{ label: a.label }} agent={a.id} className="size-4" />))}
        </div>
        <ul id="ov-models" onMouseDown={(e) => e.preventDefault()} role="listbox" aria-label="Models" className="h-[280px] min-h-16 overflow-y-auto p-1">
          {found.map((m, i) => { const mine = m.agent === agent && m.id === model, kept = stars.includes(keyOf(m)); return <li key={keyOf(m)} role="option" aria-selected={mine} data-at={i === at} onPointerMove={() => setAt(i)} onClick={() => pick(m)}
            className={"group flex h-8 cursor-pointer items-center gap-2 rounded-lg px-2 text-[13px] " + (i === at ? "bg-surface-3" : mine ? "bg-surface-2" : "")}>
            <Maker by={m} agent={m.agent} className="size-4" /><span className="truncate">{m.label}</span><span className="min-w-0 flex-1 truncate text-xs text-ink-3">{label(m.agent)}{m.from && `, ${m.from}`}</span>
            {mine && <Check size={13} className="shrink-0 text-copper" />}
            <button type="button" aria-label={(kept ? "Unstar " : "Star ") + m.label} aria-pressed={kept} onClick={(e) => { e.stopPropagation(); star(keyOf(m)); }}
              className={"flex size-6 shrink-0 items-center justify-center rounded-md focus-visible:opacity-100 " + (kept ? "text-copper" : "text-ink-4 opacity-0 hover:text-ink group-hover:opacity-100")}><Star size={13} className={kept ? "fill-copper" : ""} /></button></li>; })}
          {!found.length && <li className="px-2 py-3 text-xs text-ink-3">{only === "*" && !words ? "Starred models appear here" : "No matching model"}</li>}
        </ul>
        {!!(efforts.length || modes.length) && <div className="border-t border-line bg-surface-0 p-3">
          {!!efforts.length && <><p className="mb-2 flex items-baseline justify-between gap-2 text-xs"><span className="font-medium">Reasoning</span><span className="truncate text-ink-3">{effort ? LEVEL[effort].about : "Set by the model."}</span></p>
            <Slide all={efforts} at={effort} flow={ultra} onPick={think} /></>}
          {modes.map((id) => { const { label: title, icon: Mark, about } = MODE[id], lit = on.includes(id); return <button key={id} type="button" role="switch" aria-checked={lit} onClick={() => toggle(id)}
            className="mt-2 flex h-7 w-full items-center gap-2 rounded-lg text-xs hover:text-ink"><Mark size={14} className={"shrink-0 " + (lit ? "text-copper" : "text-ink-3")} /><span className="font-medium">{title}</span><span className="min-w-0 flex-1 truncate text-left text-ink-3">{about(agent)}</span>
            <span className={"flex h-[18px] w-8 shrink-0 items-center rounded-full p-0.5 transition-colors " + (lit ? "bg-copper" : "bg-surface-3")}><span className={"size-3.5 rounded-full transition-transform duration-200 " + (lit ? "translate-x-3.5 bg-ground" : "bg-ink-3")} /></span></button>; })}
        </div>}
      </div>}
    </span>
  );
}
