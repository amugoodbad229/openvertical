import { useEffect, useRef, useState, type RefObject } from "react";
import { Pause, Play, SkipBack } from "@/lib/keyline";
import { num } from "@/lib/api";
import { DOCK, keeps, latest, limits, type Mark, type Signal } from "@/lib/recording";

const docks = new Map<object, number>();
/** Tells how high the bars at the bottom are, so that the helper stands above the highest. */
export function useDock(bar: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    const tell = () => dispatchEvent(new CustomEvent(DOCK, { detail: Math.max(0, ...docks.values()) }));
    const seen = new ResizeObserver(() => { docks.set(bar, bar.current?.offsetHeight ?? 0); tell(); });
    seen.observe(bar.current!);
    return () => { seen.disconnect(); docks.delete(bar); tell(); };
  }, [bar]);
}

export interface Motion { length: number; times: number[]; signals: Signal[]; ghost: boolean }
/** Read by the 3D view in every frame, written by the controls: a frame must not cost a render of the whole page. */
export interface Playing { at: number; on: boolean; speed: number; loop: boolean; ghost: boolean; follow: boolean; /** Something else moves the time on, not the 3D view. */ led?: boolean }
export const START: Playing = { at: 0, on: true, speed: 1, loop: true, ghost: true, follow: false };

/** The line of a signal, as two paths: a step to or from a value past its limit is in the second. */
export function trace(signal: Signal, times: number[], x: (t: number) => number, y: (v: number) => number) {
  let good = "", bad = "";
  signal.values.forEach((v, i) => {
    const before = signal.values[i - 1];
    if (v === null || before === null || before === undefined) return;
    const step = `M${x(times[i - 1])} ${y(before)}L${x(times[i])} ${y(v)}`;
    if (keeps(before, signal.limit) && keeps(v, signal.limit)) good += step; else bad += step;
  });
  return [good, bad];
}

const H = 30, W = 1000;
/** One signal over the whole motion. A step to or from a value past its limit is red. */
function Lane({ motion, signal }: { motion: Motion; signal: Signal }) {
  const lines = limits(signal.limit ?? "");
  const seen = [...signal.values.filter((v) => v !== null), ...lines];
  const low = Math.min(...seen), span = Math.max(...seen) - low || 1;
  const y = (v: number) => H - 5 - ((v - low) / span) * (H - 10), x = (t: number) => (t / motion.length) * W;
  const [good, bad] = trace(signal, motion.times, x, y);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-full w-full" aria-hidden fill="none" strokeWidth={1.6} strokeLinecap="round">
      {lines.map((v) => <path key={v} d={`M0 ${y(v)}H${W}`} stroke="var(--color-warn)" strokeOpacity={0.7} strokeWidth={1} strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />)}
      <path d={good} stroke="var(--color-design)" vectorEffect="non-scaling-stroke" /><path d={bad} stroke="var(--color-fail)" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Every checkpoint with its full name and how it did, so that nobody has to go through them one by one. A press goes there. */
function Checkpoints({ flags, here, score, onGo }: { flags: Mark[]; here: number; score?: Signal; onGo: (at: number) => void }) {
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => { // only this list may move, never the page
    const box = list.current!, row = box.children[here] as HTMLElement | undefined;
    if (row && (row.offsetTop < box.scrollTop || row.offsetTop + row.offsetHeight > box.scrollTop + box.clientHeight)) box.scrollTop = row.offsetTop;
  }, [here]);
  const wide = Math.min(220, Math.max(64, 22 + 7 * Math.max(...flags.map((f) => f.text.length))));
  return (
    <div className="mb-2 flex gap-3">
      {score && <p title={score.name} className="hidden w-[104px] shrink-0 py-1 text-[11px] leading-4 text-ink-4 @2xl:block"><span className="block">Checkpoint</span><span className="block truncate">{titled(score)}</span></p>}
      <ol ref={list} aria-label="Checkpoints" className={"relative grid min-w-0 flex-1 gap-y-1 overflow-y-auto " + (score ? "max-h-[128px]" : "max-h-[80px]")} style={{ gridTemplateColumns: `repeat(auto-fit,minmax(${wide}px,1fr))` }}>
        {flags.map((f, k) => {
          const v = score?.values[score.times!.findIndex((t) => Math.abs(t - f.at) < 1e-4)] ?? null;
          return <li key={k} className="min-w-0 pr-1"><button type="button" title={f.text} aria-current={k === here} onClick={() => onGo(f.at)} className={"block w-full border-t-2 px-1.5 text-left leading-4 " + (score ? "h-10 pb-1 pt-0.5 " : "h-6 pt-0.5 ") + (k === here ? "border-design bg-surface-3 text-ink" : "border-line-strong text-ink-3 hover:bg-surface-2 hover:text-ink")}>
            <span className="block truncate text-xs font-bold">{f.text}</span>
            {score && <span className={"block font-mono text-[11px] tabular-nums " + (v !== null && score.limit && keeps(v, score.limit) ? "text-pass" : "")}>{v === null ? "–" : num(v)}</span>}</button></li>;
        })}</ol>
    </div>
  );
}
/** A value and its limit, without the word that says it is about checkpoints. */
const titled = (s: Signal) => [s.name.split("/").filter((w) => !/^checkpoints?$/i.test(w)).join("/") || s.name, s.limit?.replace("<=", "≤").replace(">=", "≥")].filter(Boolean).join(" ");

/** Plays the motion in a model: a time line, and in it everything that was measured along the way against its limit. */
export function Player({ motion, playing, marks, stops, flags = [], score, clock = (t) => t.toFixed(2), unit = "s", still }: { motion: Motion; playing: RefObject<Playing>;
  /** Moments that stand out on the time line, and their colour. */ marks?: { at: number; color: string }[]; /** Where the arrow keys go. */ stops?: number[]; /** Checkpoints: each holds until the next one. */ flags?: Mark[]; /** What says how each of them did. */ score?: Signal;
  clock?: (t: number) => string; unit?: string; /** There is nothing to follow. */ still?: boolean }) {
  const [, draw] = useState(0);
  const held = useRef(false);
  const now = playing.current;
  const set = (more: Partial<Playing>) => { Object.assign(playing.current, more); draw((n) => n + 1); };
  useEffect(() => {
    let frame = 0, shown = -1;
    const look = () => { if (playing.current.at !== shown) { shown = playing.current.at; draw((n) => n + 1); } frame = requestAnimationFrame(look); };
    look();
    return () => cancelAnimationFrame(frame);
  }, [playing]);
  const deck = useRef<HTMLDivElement>(null);
  useDock(deck);
  const go = (at: number) => set({ at: Math.min(motion.length, Math.max(0, at)) });
  const press = () => set(now.on ? { on: false } : { on: true, at: now.at >= motion.length ? 0 : now.at });
  const grab = (e: React.PointerEvent<HTMLDivElement>) => { const box = e.currentTarget.getBoundingClientRect(); go(((e.clientX - box.left) / box.width) * motion.length); };
  const step = (way: number) => {
    if (!stops?.length) return go(now.at + (way * motion.length) / 50);
    const here = latest(stops, now.at), on = here >= 0 && now.at - stops[here] < 1e-5;
    set({ on: false }); go(stops[Math.max(0, Math.min(stops.length - 1, way > 0 ? here + 1 : on ? here - 1 : here))]);
  };
  const i = Math.max(0, latest(motion.times, now.at));
  const chip = (on: boolean) => "rounded-md px-1.5 py-1 text-[11px] font-medium hover:bg-surface-2 " + (on ? "bg-surface-3 text-ink" : "text-ink-4");
  const bare = motion.signals.length === 0;
  const here = flags.findLastIndex((f) => now.at >= f.at - 1e-6), share = (at: number) => `${(at / motion.length) * 100}%`;
  const track = (
    <div role="slider" tabIndex={0} aria-label="Time" aria-valuemin={0} aria-valuemax={motion.length} aria-valuenow={now.at} className={"relative cursor-ew-resize touch-none " + (bare ? "h-4" : "")}
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); held.current = now.on; set({ on: false }); grab(e); }}
      onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) grab(e); }}
      onPointerUp={() => set({ on: held.current })} onPointerCancel={() => set({ on: held.current })}
      onKeyDown={(e) => { const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (way) { e.preventDefault(); step(way); } }}>
      {bare && <span className="absolute inset-x-0 top-[6.5px] h-[3px] rounded-full bg-surface-3"><span className="block h-full rounded-full bg-design" style={{ width: share(now.at) }} /></span>}
      {flags.map((f, k) => <span key={`f${k}`} className="pointer-events-none absolute top-[3px] h-2.5 w-px bg-ink-4" style={{ left: share(f.at) }} />)}
      {marks?.map((m, k) => <span key={k} className="pointer-events-none absolute top-[4px] h-2 w-[2px] rounded-full" style={{ left: share(m.at), background: m.color }} />)}
      {motion.signals.map((s) => <div key={s.name} className="h-[30px]"><Lane motion={motion} signal={s} /></div>)}
      <span className="pointer-events-none absolute inset-y-0 w-[1.5px] bg-ink" style={{ left: share(now.at) }} />
    </div>
  );
  return (
    <div ref={deck} className="@container shrink-0 border-t border-line bg-surface-0 px-3.5 py-2">
      {!!flags.length && <Checkpoints flags={flags} here={here} score={score} onGo={(at) => set({ at, on: false })} />}
      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1.5">
        <button type="button" onClick={press} aria-label={now.on ? "Pause" : "Play"} className="grid size-[30px] place-items-center rounded-full bg-ink text-ground hover:bg-ink-2">
          {now.on ? <Pause className="size-3.5" /> : <Play className="size-3.5 fill-current" />}</button>
        <button type="button" onClick={() => go(0)} aria-label="Restart" title="Restart" className="grid size-7 place-items-center rounded-lg text-ink-3 hover:bg-surface-2"><SkipBack className="size-[15px]" /></button>
        <span className="font-mono text-xs tabular-nums">{clock(now.at)} <span className="text-ink-4">/ {clock(motion.length)} {unit}</span></span>
        {bare && <div className="order-last min-w-0 basis-full @4xl:order-none @4xl:mx-3 @4xl:flex-1 @4xl:basis-0">
          {track}
        </div>}
        <span className="ml-auto flex items-center gap-1.5">
          <span role="group" aria-label="Speed">{[0.25, 0.5, 1, 2].map((speed) => <button key={speed} type="button" aria-pressed={now.speed === speed} onClick={() => set({ speed })} className={chip(now.speed === speed) + " font-mono"}>{speed}×</button>)}</span>
          {motion.ghost && <button type="button" aria-pressed={now.ghost} title="Show target motion" onClick={() => set({ ghost: !now.ghost })} className={chip(now.ghost)}>Reference</button>}
          {!still && <button type="button" aria-pressed={now.follow} title="Keep the motion centered" onClick={() => set({ follow: !now.follow })} className={chip(now.follow)}>Follow</button>}
          <button type="button" aria-pressed={now.loop} title="Repeat" onClick={() => set({ loop: !now.loop })} className={chip(now.loop)}>Loop</button>
        </span>
      </div>
      {!bare && <div className="mt-2 grid grid-cols-[148px_1fr_96px] gap-x-3">
        <div>{motion.signals.map((s) => <p key={s.name} title={s.name} className="h-[30px] truncate text-[11px] leading-[30px] text-ink-3">{s.name}</p>)}</div>
        {track}
        <div>{motion.signals.map((s) => {
          const v = s.values[i];
          return <p key={s.name} className="h-[30px] truncate font-mono text-[11px] leading-[30px] tabular-nums"><span className={v !== null && !keeps(v, s.limit) ? "text-fail" : ""}>{v === null ? "none" : num(v)}</span>
            {s.limit && <span className="ml-1.5 text-[10px] text-ink-4">{s.limit.replace("<=", "≤").replace(">=", "≥")}</span>}</p>;
        })}</div>
      </div>}
    </div>
  );
}
