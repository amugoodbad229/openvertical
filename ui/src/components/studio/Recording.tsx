import { memo, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { useGLTF } from "@react-three/drei";
import { scaleLinear } from "d3-scale";
import { Live, useCameras, type Place } from "@/components/studio/Cameras";
import { Model3D, type Pose } from "@/components/studio/Model3D";
import { Facts, LISTED, PartsPanel, useLit, useMoment } from "@/components/studio/Parts";
import { Player, START, trace, type Playing } from "@/components/studio/Player";
import { num, useKept } from "@/lib/api";
import { Eye, EyeOff, Maximize2, Minimize2, X } from "@/lib/keyline";
import { checkpoints, keeps, last, latest, limits, plots, scored, short, summary, told, topics, type Log, type Shots, type Signal, type Told } from "@/lib/recording";

const line = (i: number) => `var(--line-${i + 1})`;
const loud = (level: string) => (/ERR|CRIT|FATAL/.test(level) ? "var(--color-fail)" : /WARN/.test(level) ? "var(--color-warn)" : "");

/** One view under its name. */
function Pane({ title, view, unit, children }: { title: string; view?: string; unit?: string; children: ReactNode }) {
  return (
    <section aria-label={title} data-view={view} className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border border-line bg-surface-1">
      <header className="flex h-8 shrink-0 items-center gap-2 border-b border-line/50 pl-3 pr-1.5 text-[11.5px]">
        <span title={title} className="min-w-0 truncate font-medium text-ink-2">{title}</span>{unit && <span className="shrink-0 text-ink-4">{unit}</span>}
      </header>
      <div className="relative min-h-0 flex-1">{children}</div>
    </section>
  );
}

const W = 1000, H = 1000;
/** The lines themselves are drawn once; only the moment moves over them. */
const Lines = memo(function Lines({ signals, all, length, y, picked }: { signals: Signal[]; all: Signal[]; length: number; y: (v: number) => number; picked: string }) {
  const paths = useMemo(() => signals.map((s) => trace(s, s.times!, (t) => (t / length) * W, y)), [signals, length, y]);
  const marked = signals.some((s) => s.name === picked);
  return <>{signals.map((s, i) => <g key={s.name} opacity={marked && s.name !== picked ? 0.35 : 1} strokeWidth={s.name === picked ? 3 : 2}>
    <path d={paths[i][0]} stroke={line(all.indexOf(s))} vectorEffect="non-scaling-stroke" /><path d={paths[i][1]} stroke="var(--color-fail)" vectorEffect="non-scaling-stroke" />
  </g>)}</>;
});

function Plot({ all, hidden, told, playing, picked, onPick, seek, clock }: {
  all: Signal[]; hidden: Set<string>; told: Told; playing: RefObject<Playing>; picked: string; onPick: (path: string) => void; seek: (at: number) => void; clock: (t: number) => string;
}) {
  const now = useMoment(playing), [over, setOver] = useState<number | null>(null), at = over ?? now;
  const signals = useMemo(() => all.filter((s) => !hidden.has(s.name)), [all, hidden]);
  const bounds = useMemo(() => [...new Set(signals.flatMap((s) => limits(s.limit ?? "")))], [signals]);
  const scale = useMemo(() => {
    let low = Math.min(...bounds), high = Math.max(...bounds);
    for (const s of signals) for (const v of s.values) if (v !== null) { if (v < low) low = v; if (v > high) high = v; }
    if (!Number.isFinite(low)) { low = 0; high = 1; }
    const gap = (high - low || Math.abs(high) || 1) * 0.08;
    return scaleLinear().domain([low - gap, high + gap]).range([H, 0]);
  }, [signals, bounds]);
  const y = useMemo(() => (v: number) => scale(v), [scale]);
  const ticks = scale.ticks(4), x = (t: number) => `${(t / told.length) * 100}%`;
  const to = (e: React.PointerEvent<HTMLDivElement>) => { const box = e.currentTarget.getBoundingClientRect(); return Math.min(told.length, Math.max(0, ((e.clientX - box.left) / box.width) * told.length)); };
  return (
    <div className="absolute inset-0 flex flex-col">
      <ul className="flex max-h-[45%] shrink-0 flex-wrap gap-x-4 gap-y-0.5 overflow-y-auto px-3 pt-1.5 text-[11px]">
        {signals.map((s) => {
          const i = latest(s.times!, at), v = i < 0 ? null : s.values[i], bad = v !== null && !keeps(v, s.limit);
          return <li key={s.name}><button type="button" aria-pressed={picked === s.name} onClick={() => onPick(s.name)} title={s.name} className="flex items-center gap-1.5 text-ink-3 hover:text-ink aria-pressed:font-semibold aria-pressed:text-ink">
            {all.length > 1 && <span className="h-0.5 w-3 rounded-full" style={{ background: line(all.indexOf(s)) }} />}
            {all.length > 1 && <span className="max-w-40 truncate">{short(s, all)}</span>}
            <span className={"font-mono tabular-nums " + (bad ? "text-fail" : "text-ink")}>{v === null ? "none" : num(v)}</span>
            {all.length === 1 && s.limit && <span className="font-mono text-[10px] text-ink-4">{s.limit.replace("<=", "≤").replace(">=", "≥")}</span>}</button></li>;
        })}
      </ul>
      <div className="relative mb-5 ml-12 mr-3 mt-2 min-h-0 flex-1 cursor-ew-resize touch-none"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); seek(to(e)); }}
        onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) seek(to(e)); setOver(to(e)); }} onPointerLeave={() => setOver(null)}>
        {ticks.map((t) => <span key={t} className="pointer-events-none absolute inset-x-0 border-t border-line" style={{ top: `${(scale(t) / H) * 100}%` }}>
          <span className="absolute -left-12 -top-[7px] w-10 text-right font-mono text-[9.5px] leading-[14px] text-ink-4">{scale.tickFormat(4)(t)}</span></span>)}
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden fill="none" strokeLinecap="round" strokeLinejoin="round">
          {bounds.map((v) => <path key={v} d={`M0 ${y(v)}H${W}`} stroke="var(--color-warn)" strokeOpacity={0.7} strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />)}
          <Lines signals={signals} all={all} length={told.length} y={y} picked={picked} />
        </svg>
        <span className="pointer-events-none absolute inset-y-0 w-[1.5px] bg-ink" style={{ left: x(now) }} />
        {over !== null && <span className="pointer-events-none absolute inset-y-0 w-px bg-ink-3" style={{ left: x(over) }}><span className="absolute -bottom-[18px] left-0 -translate-x-1/2 whitespace-nowrap rounded bg-surface-3 px-1 font-mono text-[9.5px] text-ink">{clock(over)}</span></span>}
        {over === null && <div className="@container pointer-events-none absolute inset-x-0 -bottom-4 h-3.5">{scaleLinear().domain([0, told.length]).ticks(5).map((t) =>
          <span key={t} className="absolute -translate-x-1/2 font-mono text-[9.5px] leading-[14px] text-ink-4 @max-xs:even:hidden" style={{ left: x(t) }}>{clock(t)}</span>)}</div>}
      </div>
    </div>
  );
}

function Frames({ shots, playing, file }: { shots: Shots; playing: RefObject<Playing>; file: (name: string) => string }) {
  const i = latest(shots.times, useMoment(playing));
  const kept = useRef(new Map<string, HTMLImageElement>()), [, ready] = useState(0), shown = useRef("");
  const name = i < 0 ? "" : shots.files[i];
  // The next ones are fetched ahead, so that playing does not blink.
  useEffect(() => {
    for (const f of shots.files.slice(Math.max(0, i), i + 12)) if (!kept.current.has(f)) {
      const image = new Image();
      image.onload = () => ready((n) => n + 1);
      image.src = file(f); kept.current.set(f, image);
    }
    if (kept.current.size > 120) for (const f of [...kept.current.keys()].slice(0, 60)) if (f !== shown.current) kept.current.delete(f);
  }, [shots, i, file]);
  if (!name) shown.current = ""; else if (kept.current.get(name)?.complete || !shown.current) shown.current = name;
  return shown.current ? <img src={file(shown.current)} alt={`${shots.name}, picture ${i + 1} of ${shots.files.length}`} className="absolute inset-0 h-full w-full object-contain" /> : <p className="p-3 text-xs text-ink-4">Nothing yet at this moment</p>;
}

const SHOWN = 400;
function Words({ logs, playing, seek, clock, onPick }: { logs: Log[]; playing: RefObject<Playing>; seek: (at: number) => void; clock: (t: number) => string; onPick: (path: string) => void }) {
  const rows = useMemo(() => logs.flatMap((l) => l.times.map((at, i) => ({ at, level: l.levels[i], text: l.texts[i], name: l.name }))).sort((a, b) => a.at - b.at), [logs]);
  const times = useMemo(() => rows.map((r) => r.at), [rows]), now = latest(times, useMoment(playing)), list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    const row = list.current?.querySelector<HTMLElement>("[aria-current=true]"), box = list.current;
    if (row && box) box.scrollTop = row.offsetTop - box.clientHeight / 2;
  }, [now]);
  const from = Math.max(0, Math.min(now - SHOWN / 2, rows.length - SHOWN)); // shortcut: only the lines around this moment are listed; list them all once someone has to search a long log.
  return (
    <ul ref={list} className="absolute inset-0 overflow-y-auto py-1 text-[11.5px] leading-snug">
      {rows.slice(from, from + SHOWN).map((r, k) => <li key={from + k} aria-current={from + k === now}><button type="button" onClick={() => { seek(r.at); onPick(r.name); }}
        className={"flex w-full gap-2.5 px-3 py-1 text-left hover:bg-surface-2 " + (from + k === now ? "bg-surface-3 text-ink" : from + k > now ? "text-ink-4" : "text-ink-2")}>
        <span className="shrink-0 font-mono tabular-nums text-ink-4">{clock(r.at)}</span>
        {loud(r.level) && <b className="shrink-0 font-semibold" style={{ color: loud(r.level) }}>{/WARN/.test(r.level) ? "Warning" : "Error"}</b>}
        <span className="min-w-0 whitespace-pre-wrap break-words">{r.text}</span>
        {logs.length > 1 && <span className="ml-auto shrink-0 text-ink-4">{last(r.name)}</span>}</button></li>)}
    </ul>
  );
}

const often = (times: number[], t: Told) => (times.length > 2 && !t.steps && times.at(-1)! > times[0] ? `${num((times.length - 1) / (times.at(-1)! - times[0]))} per second` : "");

/** One value in numbers, with a way to the moments that matter. */
function Numbers({ signal, told: t, playing, seek, clock, unit }: { signal: Signal; told: Told; playing: RefObject<Playing>; seek: (at: number) => void; clock: (t: number) => string; unit: string }) {
  const stats = useMemo(() => summary(signal), [signal]), i = latest(signal.times!, useMoment(playing)), now = i < 0 ? null : signal.values[i], rate = often(signal.times!, t);
  const jump = (to: number, words: ReactNode) => <button type="button" title="Go there" onClick={() => seek(to)} className="underline decoration-line-strong underline-offset-2 hover:text-ink">{words}</button>;
  return <Facts rows={[["Now", <span key="now" className={now !== null && !keeps(now, signal.limit) ? "text-fail" : "text-ink"}>{now === null ? "none" : num(now)} {signal.unit}</span>], signal.limit && ["Limit", signal.limit.replace("<=", "≤").replace(">=", "≥")],
    ["Lowest", jump(stats.lowAt, num(stats.low))], ["Highest", jump(stats.highAt, num(stats.high))], ["Mean", num(stats.mean)], ["Samples", stats.count], rate && ["Rate", rate],
    !!limits(signal.limit ?? "").length && ["Outside", stats.first === null ? "never" : jump(stats.first, <span className="text-fail">{num((100 * stats.out) / stats.count)} %, first at {clock(stats.first)} {unit}</span>)]]} />;
}

/** Where somebody was in a recording, so that the Viewer and Data show the same moment. */
const CLOCKS = new Map<string, { playing: { current: Playing }; /** Somebody chose the moment, so the newest no longer does. */ touched: { current: boolean } }>();
interface Film { url: string; /** It is still being recorded. */ live: boolean; file: (name: string) => string }

/** A recording that is read again whenever it has grown, and the clock that everything on the page follows. */
function useFilm({ url, live }: Film) {
  const [now, setNow] = useState<{ told: Told; scene: string } | null>(null), [bad, setBad] = useState(false);
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches, place = url.split("?")[0];
  if (!CLOCKS.has(place)) CLOCKS.set(place, { playing: { current: { ...START, on: !calm, led: true } }, touched: { current: false } });
  const { playing, touched } = CLOCKS.get(place)!, old = useRef("");
  const [away, setAway] = useState<Set<string>>(new Set()), [picked, setPicked] = useState("");
  useEffect(() => {
    const stop = new AbortController();
    fetch(url, { signal: stop.signal }).then((r) => { if (!r.ok) throw new Error(); return r.arrayBuffer(); }).then((bytes) => {
      const next = told(bytes), scene = URL.createObjectURL(new Blob([bytes]));
      if (!old.current) setAway(new Set(next.hidden));
      const gone = old.current;
      if (gone) setTimeout(() => { useGLTF.clear(gone); URL.revokeObjectURL(gone); }, 3000);
      // While it is recorded the newest is shown, and what comes in is played, until somebody looks at another moment.
      if (live && !touched.current) Object.assign(playing.current, { on: !calm && !!gone, at: calm || !gone ? next.length : Math.max(playing.current.at, now?.told.length ?? 0) });
      old.current = scene;
      setNow({ told: next, scene }); setBad(false);
    }).catch(() => { if (!stop.signal.aborted) setBad(true); });
    return () => stop.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);
  useEffect(() => () => { if (old.current) { useGLTF.clear(old.current); URL.revokeObjectURL(old.current); } }, []);
  const t = now?.told;
  useEffect(() => {
    if (!t) return;
    let frame = 0, before = performance.now();
    const beat = (time: number) => {
      const p = playing.current, passed = Math.min(0.25, (time - before) / 1000);
      before = time;
      if (p.on) {
        p.at += passed * p.speed;
        if (p.at >= t.length) { const again = p.loop && !(live && !touched.current); p.on = again; p.at = again ? p.at % t.length : t.length; }
      }
      frame = requestAnimationFrame(beat);
    };
    frame = requestAnimationFrame(beat);
    return () => cancelAnimationFrame(frame);
  }, [t, live, playing, touched]);
  const stops = useMemo(() => {
    if (!t) return [];
    const own = [...t.signals, ...t.images, ...t.logs].filter((s) => !picked || s.name === picked).flatMap((s) => s.times!);
    return [...new Set(own.length ? own : t.times)].sort((a, b) => a - b);
  }, [t, picked]);
  const marks = useMemo(() => t?.logs.flatMap((l) => l.times.flatMap((at, i) => (loud(l.levels[i]) ? [{ at, color: loud(l.levels[i]) }] : []))).slice(0, 500), [t]);
  const flags = useMemo(() => checkpoints(t?.logs ?? []), [t]), score = useMemo(() => scored(flags, t?.signals ?? []), [flags, t]);
  const motion = useMemo(() => t && { length: t.length, times: t.times, signals: [], ghost: t.ghost }, [t]);
  if (!now || !t || !motion) return { wait: <div className="p-4 text-xs text-ink-3">{bad ? "This recording could not be read." : "Loading"}</div> };
  const clock = (at: number) => (t.steps ? String(Math.round(at * t.steps.rate) + t.steps.first) : at.toFixed(t.length < 1 ? 3 : 2)), unit = t.steps ? "steps" : "s";
  return {
    t, scene: now.scene, playing, away, picked, clock, unit,
    seek: (at: number) => { touched.current = true; Object.assign(playing.current, { at, on: false }); },
    pick: (path: string) => setPicked((was) => (was === path ? "" : path)),
    hide: (paths: string[], gone: boolean) => setAway((was) => { const next = new Set(was); for (const p of paths) if (gone) next.add(p); else next.delete(p); return next; }),
    dock: (still: boolean) => <Player motion={motion} playing={playing} marks={marks} flags={flags} score={score} stops={stops} clock={clock} unit={unit} still={still} />,
    /** For the whole page: whoever touches it takes over from the newest, and the space bar plays. */
    page: {
      tabIndex: -1, onPointerDownCapture: () => { touched.current = true; }, onKeyDown: (e: React.KeyboardEvent) => {
        if (e.key !== " " || /^(INPUT|BUTTON)$/.test((e.target as HTMLElement).tagName)) return;
        e.preventDefault(); playing.current.on = !playing.current.on;
      },
    },
  };
}

/** What a machine did: its 3D view fills the page, what its cameras saw stands on it, and all its checkpoints are above the time line. */
export function Recording({ title, onData, ...film }: Film & { title: string; onData?: () => void }) {
  const now = useFilm(film), [real, setReal] = useState(false), [cameras] = useCameras(real), probe = useRef<((name: string) => Pose | null) | null>(null), box = useRef<HTMLDivElement>(null);
  const [chosen, setListed] = useState<boolean | null>(null), [xray, setXray] = useState(true), [large, setLarge] = useState(""), [[width, height], setSize] = useState([0, 0]);
  const ready = !now.wait;
  useEffect(() => {
    if (!ready) return;
    const seen = new ResizeObserver(([e]) => setSize([e.contentRect.width, e.contentRect.height]));
    seen.observe(box.current!);
    return () => seen.disconnect();
  }, [ready]);
  const own = useLit(), { lit, pick, clear } = own;
  const hidden = useMemo(() => new Set([...now.away ?? []].filter((p) => !lit.has(p))), [now.away, lit]); // a part that is lit is always there to see
  if (now.wait) return now.wait;
  // What the cameras saw, or the real ones, live in the same places.
  const rig = (cameras?.places ?? []).filter((p) => p.device), at = (name: string) => rig.find((p) => p.id === last(name));
  const views: { name: string; shots?: Shots; place?: Place }[] = now.t.images.map((s) => ({ name: s.name, shots: s, place: real ? at(s.name) : undefined }));
  if (real) for (const p of rig) if (!views.some((v) => v.place === p)) views.push({ name: p.id, place: p });
  const seen = (v: (typeof views)[number]) => (v.place ? <Live place={v.place} /> : <Frames shots={v.shots!} playing={playing} file={film.file} />);
  const { playing } = now, solid = now.t.parts.length > 0, one = views.find((v) => v.name === large);
  const beside = solid && views.length > 0, wide = beside ? Math.round(Math.min(300, Math.max(120, width * 0.2))) : 0;
  // One camera can be looked at larger. It still floats, so that the 3D view beside it can be turned at any time.
  const fits = (height - 136 - (views.length - 1) * (wide * 0.75 + 8)) / 0.75; // the others stay in sight below it, above the bot that teaches
  const big = Math.round(Math.max(wide, Math.min(wide * 1.6, (height - 60) / 0.75), Math.min(fits, width * 0.42, 640))), grow = "absolute right-2 top-2 text-ink-2 opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100";
  const many = solid && now.t.parts.length > 1, listed = many && (chosen ?? width >= 700), left = listed ? LISTED : 0;
  return (
    <div {...now.page} className="flex h-full min-h-0 flex-col outline-none">
      <div ref={box} className="relative min-h-0 flex-1 overflow-hidden">
        {solid ? <Model3D url={now.scene} title={title} clock={playing} view={{ hidden, lit, xray, room: wide ? wide + 24 : 0, left, onSelect: (name) => (name === null ? clear() : pick(name, [name])), probe }} />
          : views.length === 3 ? <div className="grid h-full grid-cols-[minmax(0,2fr)_minmax(0,1fr)] grid-rows-2 gap-2 p-2">{[...views].sort((a, b) => Number(last(b.name) === "overhead") - Number(last(a.name) === "overhead")).map((v, i) => <div key={v.name} className={"grid min-h-0 min-w-0 " + (i ? "" : "row-span-2")}><Pane title={last(v.name)}>{seen(v)}</Pane></div>)}</div>
          : views.length ? <div className="grid h-full auto-rows-fr gap-2 p-2" style={{ gridTemplateColumns: `repeat(${Math.ceil(Math.sqrt(views.length))},minmax(0,1fr))` }}>{views.map((v) => <Pane key={v.name} title={last(v.name)}>{seen(v)}</Pane>)}</div>
          : <div className="grid h-full place-content-center justify-items-center gap-3 text-xs text-ink-3">This run recorded values only.{onData && <button type="button" onClick={onData} className="rounded-lg bg-ink px-3 py-1.5 font-medium text-ground hover:bg-ink-2">Open Data</button>}</div>}
        {many && <PartsPanel names={now.t.parts} hidden={hidden} own={own} xray={xray} onXray={() => setXray(!xray)} listed={listed} onList={() => setListed(!listed)} playing={playing} probe={probe} />}
        {solid && !beside && !!rig.length && <button type="button" onClick={() => setReal(true)} className="absolute right-3 top-3 h-7 rounded-lg border border-line bg-surface-0/95 px-3 text-xs text-ink-2 hover:bg-surface-2">Live cameras</button>}
        {beside && <div className="pointer-events-none absolute bottom-3 right-3 top-3 flex flex-col items-end gap-2 overflow-y-auto *:pointer-events-auto">
          {!!rig.length && <div role="group" aria-label="Cameras" style={{ width: wide }} className="flex shrink-0 gap-0.5 rounded-lg border border-line bg-surface-0/95 p-0.5">{["Recorded", "Live"].map((name) => <button key={name} type="button" aria-pressed={real === (name === "Live")} onClick={() => setReal(name === "Live")} className="h-6 flex-1 rounded-md text-xs text-ink-3 hover:text-ink aria-pressed:bg-surface-3 aria-pressed:font-medium aria-pressed:text-ink">{name}</button>)}</div>}
          {(one ? [one, ...views.filter((v) => v !== one)] : views).map((s) => <button key={s.name} type="button" aria-pressed={s === one} aria-label={`${s === one ? "Make smaller:" : "Enlarge"} ${s.name}`} style={{ width: s === one ? big : wide }} onClick={() => setLarge(large === s.name ? "" : s.name)}
            /* Black, as a simulated camera sees where nothing is, becomes the colour behind the 3D view. The pictures stay as they are. */
            className={"group relative isolate aspect-[4/3] shrink-0 overflow-hidden rounded-xl border bg-surface-1 text-left [&_canvas]:mix-blend-lighten [&_img]:mix-blend-lighten " + (large === s.name ? "border-ink-3" : "border-line hover:border-ink-4")}>
            {seen(s)}
            <span className="absolute left-1.5 top-1.5 rounded-md bg-ground/75 px-1.5 py-0.5 text-[11px] font-medium text-ink-2">{last(s.name)}</span>
            {s === one ? <Minimize2 size={12} className={grow} /> : <Maximize2 size={12} className={grow} />}</button>)}
        </div>}
      </div>
      {now.dock(!solid)}
    </div>
  );
}

export interface Page { name: string; count: ReactNode; view: ReactNode }
export const Entry = ({ name, count, on, onOpen }: { name: string; count: ReactNode; on: boolean; onOpen: () => void }) => <button type="button" aria-pressed={on} onClick={onOpen}
  className={"flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs " + (on ? "bg-surface-3 font-medium text-ink" : "text-ink-2 hover:bg-surface-2")}><span className="min-w-0 flex-1 truncate">{name}</span><span className="text-ink-4">{count}</span></button>;

/** Everything that was measured, by what it is about. `pages`: what else there is to read. */
export function Readings({ pages, films, title, onFilm, ...film }: Film & { pages: Page[]; /** More than one recording to read. */ films: string[]; title: string; onFilm: (name: string) => void }) {
  const now = useFilm(film), [at, setAt] = useKept("ov-data", ""), t = now.t, box = useRef<HTMLDivElement>(null);
  const about = useMemo(() => topics(t?.signals ?? []), [t]), picked = now.picked ?? "";
  const wanted = about.find((a) => a.title === at), log = at === "Log" && !!t?.logs.length, page = pages.find((p) => p.name === at);
  const signals = useMemo(() => wanted?.signals ?? t?.signals ?? [], [wanted, t]), groups = useMemo(() => plots(signals), [signals]);
  useEffect(() => {
    const view = groups.find((g) => g.signals.some((s) => s.name === picked))?.key;
    if (view) box.current?.querySelector(`[data-view="${CSS.escape(view)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [picked, groups]);
  if (now.wait) return now.wait;
  const { away, playing, pick, seek, clock, unit, hide } = now;
  const item = (name: string, count: ReactNode, on: boolean) => <Entry key={name} name={name} count={count} on={on} onOpen={() => setAt(name)} />;
  const seen = groups.filter((g) => g.signals.some((s) => !away.has(s.name)));
  return (
    <div {...now.page} className="flex h-full min-h-0 flex-col outline-none">
      <div className="flex min-h-0 flex-1">
        <nav aria-label="Data" className="flex w-48 shrink-0 flex-col gap-0.5 overflow-y-auto border-r border-line bg-surface-0 p-2">
          {films.length > 1 && <div className="mb-2 flex gap-0.5 rounded-lg bg-surface-2 p-0.5">{films.map((name) => <button key={name} type="button" aria-pressed={name === title} onClick={() => onFilm(name)} className="min-w-0 flex-1 truncate rounded-md px-2 py-1 text-[11px] text-ink-3 aria-pressed:bg-surface-3 aria-pressed:text-ink">{name}</button>)}</div>}
          {item("All values", t!.signals.length, !wanted && !log && !page)}
          {about.map((a) => <div key={a.title}>{item(a.title, a.signals.length, a === wanted)}
            {a === wanted && a.signals.length > 1 && <ul className="my-0.5 ml-2.5 border-l border-line pl-1.5">{a.signals.map((s) => { const gone = away.has(s.name); return <li key={s.name} className="group flex items-center gap-1 pr-1">
              <button type="button" aria-pressed={picked === s.name} title={s.name} onClick={() => pick(s.name)} className={"min-w-0 flex-1 truncate rounded-md px-1.5 py-1 text-left text-[11.5px] hover:text-ink aria-pressed:bg-surface-2 aria-pressed:text-ink " + (gone ? "text-ink-4" : "text-ink-3")}>{s.name.includes("/") ? s.name.slice(s.name.indexOf("/") + 1) : s.name}</button>
              <button type="button" aria-label={`${gone ? "Show" : "Hide"} ${s.name}`} aria-pressed={gone} onClick={() => hide([s.name], !gone)} className={"grid size-5 shrink-0 place-items-center text-ink-4 hover:text-ink focus-visible:opacity-100 group-hover:opacity-100 " + (gone ? "" : "opacity-0")}>{gone ? <EyeOff size={12} /> : <Eye size={12} />}</button></li>; })}</ul>}
          </div>)}
          {!!t!.logs.length && item("Log", t!.logs.reduce((n, l) => n + l.texts.length, 0), log)}
          <span className="mx-2.5 my-1.5 shrink-0 border-t border-line" />
          {pages.map((p) => item(p.name, p.count, p === page))}
        </nav>
        {page ? <div className="min-w-0 flex-1">{page.view}</div>
          : log ? <div className="relative min-w-0 flex-1"><Words logs={t!.logs} playing={playing} seek={seek} clock={clock} onPick={() => {}} /></div>
          : <div ref={box} className="@container min-w-0 flex-1 overflow-y-auto bg-ground p-2"><div className={"grid min-h-full auto-rows-[minmax(240px,1fr)] gap-2 " + (seen.length > 2 ? "@3xl:grid-cols-2 @3xl:[&>:last-child:nth-child(odd)]:col-span-2" : "")}>
            {seen.map((g) => <Pane key={g.key} view={g.key} title={g.title.replace(` (${g.unit})`, "")} unit={g.unit}><Plot all={g.signals} hidden={away} told={t!} playing={playing} picked={picked} onPick={pick} seek={seek} clock={clock} /></Pane>)}
            {!seen.length && <p className="m-auto text-xs text-ink-4">{groups.length ? "Every value here is hidden." : "No values were recorded."}</p>}
          </div></div>}
        {!page && !log && t!.signals.some((s) => s.name === picked) && <aside aria-label="Details" className="w-60 shrink-0 overflow-y-auto border-l border-line bg-surface-0 p-3">
          <div className="mb-3 flex items-start gap-2"><p className="min-w-0 flex-1 break-words text-xs font-medium">{picked}</p><button type="button" aria-label="Done" onClick={() => pick(picked)} className="text-ink-4 hover:text-ink"><X size={13} /></button></div>
          <Numbers signal={t!.signals.find((s) => s.name === picked)!} told={t!} playing={playing} seek={seek} clock={clock} unit={unit} /></aside>}
      </div>
      {!page && now.dock(true)}
    </div>
  );
}
