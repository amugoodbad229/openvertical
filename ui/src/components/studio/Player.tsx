import { useEffect, useRef, useState, type RefObject } from "react";
import { Pause, Play, SkipBack } from "@/lib/keyline";
import { limits, num } from "@/lib/api";

export interface Signal { name: string; limit?: string; values: (number | null)[] }
export interface Motion { length: number; times: number[]; signals: Signal[]; ghost: boolean }
/** Read by the 3D view in every frame, written by the controls: a frame must not cost a render of the whole page. */
export interface Playing { at: number; on: boolean; speed: number; loop: boolean; ghost: boolean; follow: boolean }
export const START: Playing = { at: 0, on: true, speed: 1, loop: true, ghost: true, follow: false };

/** Whether a value keeps a limit such as "<= 5". Words that name no number keep nothing from passing. */
function keeps(value: number, limit = "") {
  const [a, b] = limits(limit);
  if (a === undefined) return true;
  if (b !== undefined) return value >= Math.min(a, b) && value <= Math.max(a, b);
  return /^\s*[>≥]/.test(limit) ? value >= a : value <= a;
}

const H = 30, W = 1000;
/** One signal over the whole motion. A step to or from a value past its limit is red. */
function Lane({ motion, signal }: { motion: Motion; signal: Signal }) {
  const lines = limits(signal.limit ?? "");
  const seen = [...signal.values.filter((v) => v !== null), ...lines];
  const low = Math.min(...seen), span = Math.max(...seen) - low || 1;
  const y = (v: number) => H - 5 - ((v - low) / span) * (H - 10), x = (t: number) => (t / motion.length) * W;
  let good = "", bad = "";
  signal.values.forEach((v, i) => {
    const before = signal.values[i - 1];
    if (v === null || before === null || before === undefined) return;
    const step = `M${x(motion.times[i - 1])} ${y(before)}L${x(motion.times[i])} ${y(v)}`;
    if (keeps(before, signal.limit) && keeps(v, signal.limit)) good += step; else bad += step;
  });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-full w-full" aria-hidden fill="none" strokeWidth={1.6} strokeLinecap="round">
      {lines.map((v) => <path key={v} d={`M0 ${y(v)}H${W}`} stroke="var(--color-warn)" strokeOpacity={0.7} strokeWidth={1} strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />)}
      <path d={good} stroke="var(--color-design)" vectorEffect="non-scaling-stroke" /><path d={bad} stroke="var(--color-fail)" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Plays the motion in a model: a time line, and in it everything that was measured along the way against its limit. */
export function Player({ motion, playing }: { motion: Motion; playing: RefObject<Playing> }) {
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
  const go = (at: number) => set({ at: Math.min(motion.length, Math.max(0, at)) });
  const press = () => set(now.on ? { on: false } : { on: true, at: now.at >= motion.length ? 0 : now.at });
  const grab = (e: React.PointerEvent<HTMLDivElement>) => { const box = e.currentTarget.getBoundingClientRect(); go(((e.clientX - box.left) / box.width) * motion.length); };
  let i = 0;
  while (i + 1 < motion.times.length && motion.times[i + 1] <= now.at + 1e-4) i += 1;
  const chip = (on: boolean) => "rounded-md px-1.5 py-1 text-[11px] font-medium hover:bg-surface-2 " + (on ? "bg-surface-3 text-ink" : "text-ink-4");
  const bare = motion.signals.length === 0;
  return (
    <div className="space-y-2 border-t border-line bg-surface-0 px-3.5 py-2.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <button type="button" onClick={press} aria-label={now.on ? "Pause" : "Play"} className="grid size-[30px] place-items-center rounded-full bg-ink text-ground hover:bg-ink-2">
          {now.on ? <Pause className="size-3.5" /> : <Play className="size-3.5 fill-current" />}</button>
        <button type="button" onClick={() => go(0)} aria-label="Restart" title="Restart" className="grid size-7 place-items-center rounded-lg text-ink-3 hover:bg-surface-2"><SkipBack className="size-[15px]" /></button>
        <span className="font-mono text-xs tabular-nums">{now.at.toFixed(2)} <span className="text-ink-4">/ {motion.length.toFixed(2)} s</span></span>
        <span className="flex-1" />
        <span role="group" aria-label="Speed">{[0.25, 0.5, 1, 2].map((speed) => <button key={speed} type="button" aria-pressed={now.speed === speed} onClick={() => set({ speed })} className={chip(now.speed === speed) + " font-mono"}>{speed}×</button>)}</span>
        {motion.ghost && <button type="button" aria-pressed={now.ghost} title="Show target motion" onClick={() => set({ ghost: !now.ghost })} className={chip(now.ghost)}>Reference</button>}
        <button type="button" aria-pressed={now.follow} title="Keep the motion centered" onClick={() => set({ follow: !now.follow })} className={chip(now.follow)}>Follow</button>
        <button type="button" aria-pressed={now.loop} title="Repeat" onClick={() => set({ loop: !now.loop })} className={chip(now.loop)}>Loop</button>
      </div>
      <div className="grid grid-cols-[148px_1fr_96px] gap-x-3">
        <div className={bare ? "hidden" : ""}>{motion.signals.map((s) => <p key={s.name} title={s.name} className="h-[30px] truncate text-[11px] leading-[30px] text-ink-3">{s.name}</p>)}</div>
        <div role="slider" tabIndex={0} aria-label="Time" aria-valuemin={0} aria-valuemax={motion.length} aria-valuenow={now.at} className={"relative cursor-ew-resize touch-none " + (bare ? "col-span-3 h-4" : "")}
          onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); held.current = now.on; set({ on: false }); grab(e); }}
          onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) grab(e); }}
          onPointerUp={() => set({ on: held.current })} onPointerCancel={() => set({ on: held.current })}
          onKeyDown={(e) => { const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (way) { e.preventDefault(); go(now.at + (way * motion.length) / 50); } }}>
          {bare && <span className="absolute inset-x-0 top-[6.5px] h-[3px] rounded-full bg-surface-3"><span className="block h-full rounded-full bg-design" style={{ width: `${(now.at / motion.length) * 100}%` }} /></span>}
          {motion.signals.map((s) => <div key={s.name} className="h-[30px]"><Lane motion={motion} signal={s} /></div>)}
          <span className="pointer-events-none absolute inset-y-0 w-[1.5px] bg-ink" style={{ left: `${(now.at / motion.length) * 100}%` }} />
        </div>
        <div className={bare ? "hidden" : ""}>{motion.signals.map((s) => {
          const v = s.values[i];
          return <p key={s.name} className="h-[30px] truncate font-mono text-[11px] leading-[30px] tabular-nums"><span className={v !== null && !keeps(v, s.limit) ? "text-fail" : ""}>{v === null ? "none" : num(v)}</span>
            {s.limit && <span className="ml-1.5 text-[10px] text-ink-4">{s.limit.replace("<=", "≤").replace(">=", "≥")}</span>}</p>;
        })}</div>
      </div>
    </div>
  );
}
