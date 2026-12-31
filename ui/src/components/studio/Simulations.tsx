import { useEffect, useRef, useState, type RefObject } from "react";
import { Outcome } from "@/components/studio/Status";
import { fileUrl, num, str, useNow, type Check, type Detail } from "@/lib/api";
import { lasted, sizes } from "@/lib/flow";
import { Check as CheckIcon, ChevronLeft, ChevronRight, Download, LayoutGrid, Maximize2, Pause, Play } from "@/lib/keyline";
import type { Fact, Field, Look, Pane, Wall } from "@/lib/wall";

type Tools = typeof import("@/lib/wall");
/** Where all panes stand in their times; `turned` when films show their last moment from another side instead. */
interface Clock { at: number; on: boolean; turned: boolean }
/** One simulation of one run, and the picture it has written so far. */
interface Tile { key: string; run: string; step: string; title: string; status: string; at?: string; ended?: string; url: string | null; media: string | null }

const picture = (step: string) => (step ? `simulation_${step}.glb` : "simulation.glb");
type Work = Pick<Detail, "steps" | "loop"> & { fields?: Record<string, number> };
/** A step of the plan has words of its own for where it stands. */
const STEP: Record<string, string> = { done: "passed", pending: "waiting" };
/** What a run simulates: as planned, then as it is going, then whatever else has left a picture. */
export function simulations(run: Work) {
  const parts = run.loop?.findLast((a) => a.stage === "simulate" && a.parts?.length)?.parts;
  const found: { step: string; title: string; status: string; at?: string; ended?: string }[] = parts?.map((p) => ({ ...p }))
    ?? run.steps.filter((s) => s.kind === "simulate").map((s) => ({ step: str(s.id), title: str(s.title), status: STEP[s.status ?? "pending"] ?? s.status! }));
  for (const step of Object.keys(run.fields ?? {})) {
    // A single simulation writes simulation.glb, whatever its step is called.
    if (!step && found.length === 1) found[0].step = "";
    else if (!found.some((f) => f.step === step)) {
      // Another view of a planned simulation shares its result. Nothing has checked any other picture, so it claims none.
      const of = found.find((f) => f.step && step.startsWith(f.step + "_")), words = (s: string) => s.replace(/_/g, " ");
      const viewName = of ? words(step.slice(of.step.length + 1)) : "";
      const viewLabel = viewName === "flow" ? "Centerline Wake Flow" : viewName === "pressure" ? "Time-Averaged Pressure" : viewName ? viewName[0].toUpperCase() + viewName.slice(1) : "";
      const bodyPart = of ? of.title.split(" · ")[0] : "";
      found.push({ step, title: of ? `${bodyPart} · ${viewLabel}` : step ? step[0].toUpperCase() + words(step.slice(1)) : "Simulation", status: of?.status ?? "" });
    }
  }
  return found;
}

const NONE: string[] = [];
const chip = (on: boolean) => "flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-xs " + (on ? "bg-surface-3 font-medium text-ink" : "text-ink-3 hover:text-ink");

/** All simulations of a run side by side, or one of them in every run: seen from the same side, on the same scale, at the same moment. */
export function Simulations({ run, narrow = false }: { run: Detail; narrow?: boolean }) {
  const own = run.runs.find((r) => r.id === run.id) ?? run;
  const mine = simulations(own as Work), several = run.runs.filter((r) => Object.keys(r.fields ?? {}).length).length > 1;
  const search = run.loop.findLast((a) => a.search)?.search, tried = search?.designs.filter((d) => d.fields?.length) ?? [];
  const [across, setAcross] = useState<string | null>(null);
  /** With one simulation picked: in every run of the goal, or in every size that was tried in this one. */
  const [tries, setTries] = useState(false);
  const [large, setLarge] = useState("");
  const [locked, setLocked] = useState(true);
  const [same, setSame] = useState(false);
  const [facts, setFacts] = useState<Record<string, Fact>>({});
  const media = (step: string) => run.files.find((n) => step && !n.includes("/") && n.toLowerCase().includes(step.toLowerCase()) && /\.(mp4|webm|png|jpe?g|svg)$/i.test(n));
  const tile = (from: { id: string; fields?: Record<string, number> }, s: ReturnType<typeof simulations>[number], title: string): Tile => {
    const written = from.fields?.[s.step], film = from.id === run.id ? media(s.step) : undefined;
    return { ...s, title, run: from.id, key: `${from.id}/${s.step}`, url: written ? `${fileUrl(from.id, picture(s.step))}?v=${written}` : null, media: film ? fileUrl(from.id, film) : null };
  };
  const tiles = across === null ? mine.map((s) => tile(own, s, s.title))
    : tries ? [...tried].sort((a, b) => Number(b.id === search!.best) - Number(a.id === search!.best)).filter((d) => d.fields!.includes(across)).map((d): Tile => ({ key: `${run.id}/${d.id}/${across}`, run: run.id, step: across, status: d.status, at: d.at, ended: d.ended, media: null,
      title: `${d.id === search!.best ? "Built" : `Design ${d.id + 1}`}: ${sizes(d.params)}`, url: `${fileUrl(run.id, `designs/${d.id}/${picture(across)}`)}?v=${Date.parse(d.ended ?? "") || 0}` }))
    : run.runs.flatMap((r) => simulations(r as Work).filter((s) => s.step === across).map((s) => tile(r, s, `Run ${r.number}${r.concept ? `, ${r.concept.name}` : ""}`)));
  const shown = tiles.some((t) => t.key === large) ? tiles.filter((t) => t.key === large) : tiles;

  const [tools, setTools] = useState<Tools | null>(null);
  const wall = useRef<Wall | null>(null), panes = useRef(new Map<string, Pane>());
  const looks = useRef<Record<string, Look>>({});
  const time = useRef({ at: 0, turned: false, on: !matchMedia("(prefers-reduced-motion: reduce)").matches });
  const slider = useRef<HTMLInputElement>(null);
  const [clock, setClock] = useState<Clock>(() => ({ ...time.current }));
  const seek = (at: number, on = false, turned = false) => {
    time.current = { at, on, turned };
    setClock({ ...time.current });
    if (slider.current) slider.current.value = String(at);
    panes.current.forEach((p) => p.seek(at, turned));
  };
  useEffect(() => {
    let gone = false;
    void import("@/lib/wall").then((t) => {
      if (gone) return;
      wall.current = new t.Wall((passed) => {
        if (!time.current.on || !slider.current) return;
        time.current.at = (time.current.at + passed / 5) % 1;
        slider.current.value = String(time.current.at);
        panes.current.forEach((p) => p.seek(time.current.at));
      });
      setTools(t);
    });
    return () => { gone = true; wall.current?.close(); wall.current = null; };
  }, []);

  /** The same quantity has the same scale in every pane, and its movement is enlarged alike, so that they can be compared. */
  const range = (key: string): [number, number, number] => {
    const fact = facts[key], alike = same && !fact.colors ? shown.map((t) => facts[t.key]).filter((f) => f && !f.colors && f.name === fact.name && f.unit === fact.unit) : [fact];
    return [Math.min(...alike.map((f) => f.low)), Math.max(...alike.map((f) => f.high)), Math.min(...alike.map((f) => f.magnify ?? fact.magnify ?? 1))];
  };
  const turn = (key: string, more: (old: Look) => Look, aside = false) => {
    if (!tools) return;
    if (aside && !time.current.turned && shown.some((t) => (locked || t.key === key) && facts[t.key]?.around)) seek(1, false, true);
    if (locked) looks.current.all = more(looks.current.all ?? tools.LOOK); // for panes that open later
    for (const [k, pane] of panes.current) {
      if (!locked && k !== key) continue;
      pane.look = looks.current[k] = more(pane.look);
      pane.touch();
    }
  };
  const samples = shown.reduce<number[]>((best, t) => {
    const times = facts[t.key]?.times;
    return times && times.length > best.length ? times : best;
  }, []);
  if (!tiles.length) return <p className="p-6 text-xs text-ink-3">The plan has no simulations.</p>;
  const steps = [...new Map((tries ? mine : run.runs.flatMap((r) => simulations(r as Work))).map((s) => [s.step, s.title]))];
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-x-1 gap-y-1.5 px-3 py-2">
        {(several || !!tried.length) && <button type="button" aria-pressed={across === null} onClick={() => { setAcross(null); setTries(false); setSame(false); }} className={chip(across === null)}>This run</button>}
        {!!tried.length && <button type="button" aria-pressed={across !== null && tries} onClick={() => { setTries(true); setAcross(mine[0].step); setSame(true); }} className={chip(across !== null && tries)}>{tried.length} sizes tried</button>}
        {several && <button type="button" aria-pressed={across !== null && !tries} onClick={() => { setTries(false); setAcross((old) => old ?? steps[0][0]); setSame(true); }} className={chip(across !== null && !tries)}>All runs</button>}
        {across !== null && <div role="group" aria-label="Simulation" className="order-1 flex w-full gap-1 overflow-x-auto">{steps.map(([step, title]) => <button key={step} type="button" aria-pressed={across === step} onClick={() => setAcross(step)} className={chip(across === step)}>{title}</button>)}</div>}
        <span className="flex-1" />
        {tiles.length > 1 && <><label className="flex items-center gap-1.5 px-2 text-[11px] text-ink-3"><input type="checkbox" checked={locked} onChange={(e) => setLocked(e.target.checked)} />Turn together</label>
          <label className="flex items-center gap-1.5 px-2 text-[11px] text-ink-3"><input type="checkbox" checked={same} onChange={(e) => setSame(e.target.checked)} />Same scale</label></>}
      </div>
      <div className="grid min-h-0 flex-1 auto-rows-[minmax(210px,1fr)] gap-2 overflow-y-auto px-3 pb-3" style={{ gridTemplateColumns: shown.length === 1 ? "minmax(0,1fr)" : `repeat(auto-fit,minmax(min(100%,${narrow ? 190 : 300}px),1fr))` }}>
        {shown.map((t) => <Window key={t.key} tile={t} checks={run.checks} tools={tools} wall={wall} panes={panes} look={looks.current[locked ? "all" : t.key]} time={time} clock={clock} onSeek={seek} pausedAt={clock.on ? undefined : clock.at} range={facts[t.key] && range(t.key)} fact={facts[t.key]}
          onFact={(fact) => setFacts((old) => ({ ...old, [t.key]: fact }))} onTurn={turn} onLarge={tiles.length > 1 ? () => setLarge(large ? "" : t.key) : undefined} large={!!large} short={narrow && shown.length > 1} />)}
      </div>
      {samples.length > 1 && tools && <div className="flex shrink-0 items-center gap-2 border-t border-line px-3.5 py-2">
        <button type="button" aria-label={clock.on ? "Pause" : "Play"} onClick={() => seek(time.current.at, !clock.on)}
          className="grid size-[30px] place-items-center rounded-full bg-ink text-ground hover:bg-ink-2">{clock.on ? <Pause className="size-3.5" /> : <Play className="size-3.5 fill-current" />}</button>
        {[-1, 1].map((d) => {
          const label = d < 0 ? "Previous sample" : "Next sample";
          return <button key={d} type="button" aria-label={label} title={label} className="grid size-7 place-items-center rounded-lg text-ink-3 hover:bg-surface-2"
            onClick={() => seek(tools.sampleStep(samples, time.current.at, d))}>{d < 0 ? <ChevronLeft size={15} /> : <ChevronRight size={15} />}</button>;
        })}
        <input ref={slider} type="range" min={0} max={1} step={0.00001} defaultValue={clock.at} aria-label="Time, from the first to the last moment of every simulation" className="ov-range min-w-0 flex-1"
          onKeyDown={(e) => {
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            e.preventDefault();
            seek(tools.sampleStep(samples, time.current.at, e.key === "ArrowLeft" ? -1 : 1));
          }}
          onChange={(e) => seek(Number(e.target.value))} />
        {!clock.on && <span className="text-[11px] tabular-nums text-ink-3">{clock.turned ? "Final view" : `${tools.interval(samples, clock.at).nearest + 1} / ${samples.length}`}</span>}
      </div>}
    </div>
  );
}

/** Split "Body / Part · Test" (or "Part: Test") into primary body name and secondary test label. */
function splitTitle(title: string): [string, string] {
  if (title.includes(" · ")) {
    const [body, ...rest] = title.split(" · ");
    return [body.trim(), rest.join(" · ").trim()];
  }
  if (title.includes(": ")) {
    const [body, ...rest] = title.split(": ");
    return [body.trim(), rest.join(": ").trim()];
  }
  return [title, ""];
}

/** Match run-level verification checks relevant to a specific simulation tile for the zoomed inspector. */
function relatedChecks(checks: Check[], tile: Tile): Check[] {
  const base = tile.step.replace(/_(flow|pressure)$/, "").toLowerCase();
  const hints: Record<string, RegExp> = {
    xlb_wing: /xlb|naca 0018|wing.*wake|taylor/i,
    grid_fin: /grid fin|supersonic|m=2\.0/i,
    rae2822: /rae\s*2822|transonic/i,
    ahmed25: /ahmed.*25|drag drop/i,
    ahmed35: /ahmed.*35|drag drop/i,
    cylinder: /cylinder|strouhal|pw40/i,
    fsi_wing: /fsi|flutter|spar|swept wing/i,
    bracket: /bracket|mesh control/i,
    onera_m6: /onera m6(?!.*adjoint)/i,
    onera_m6_adjoint: /adjoint|sensitivity/i,
    hypersonic_dsmc: /dsmc|hypersonic|rarefied/i,
    mrf_rotor: /rotor|apc|mrf/i,
  };
  const rx = hints[base];
  if (rx) {
    return checks.filter((c) => rx.test(String(c.name ?? ""))).slice(0, 4);
  }
  const stop = new Set(["flow", "wing", "body", "pressure", "surface", "wake", "vortex", "hover", "shock", "stress", "speed"]);
  const words = tile.title.toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length >= 4 && !stop.has(w));
  return checks.filter((c) => words.some((w) => String(c.name ?? "").toLowerCase().includes(w))).slice(0, 4);
}

function Window({ tile, checks, tools, wall, panes, look, time, clock, onSeek, pausedAt, range, fact, onFact, onTurn, onLarge, large, short }: {
  tile: Tile; checks: Check[]; tools: Tools | null; wall: RefObject<Wall | null>; panes: RefObject<Map<string, Pane>>; look?: Look; time: RefObject<Clock>; clock: Clock;
  onSeek: (at: number, on?: boolean, turned?: boolean) => void;
  pausedAt?: number; range?: [number, number, number]; fact?: Fact; onFact: (fact: Fact) => void; onTurn: (key: string, more: (old: Look) => Look, aside?: boolean) => void; onLarge?: () => void; large: boolean; short: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null), pane = useRef<Pane | null>(null);
  const [field, setField] = useState<Field | null>(null);
  const original=useRef<Field | null>(null);
  const [inspection,setInspection]=useState("");
  const [modeKey,setModeKey]=useState("");
  const [sliceLevel,setSliceLevel]=useState(50);
  const [deform,setDeform]=useState(1);
  const [volInfo,setVolInfo]=useState<{ peak:number; surfaceMax:number; unit:string; limit?:number; violations?:number; peak_m?:number[]; hasPrincipal:boolean; hasVectors:boolean; hasMotion:boolean } | null>(null);
  const plane=useRef({key:"",level:50});
  const anchor=useRef<number[] | null>(null);
  const down=useRef<number[] | null>(null);
  const applyMode=(nextKey:string, nextLevel:number, nextFactor:number)=>{
    const base=original.current;
    if(!tools||!base)return false;
    const next=nextKey?tools.inspect(base,nextKey,nextLevel,nextFactor):base;
    if(!next){setInspection("No data at this selection");return true;}
    anchor.current=null;
    plane.current={key:nextKey,level:nextLevel};
    setModeKey(nextKey);setSliceLevel(nextLevel);setDeform(nextFactor);setField(next);onFact(next.fact);
    setInspection([nextKey?next.fact.method:"",nextFactor!==1?"Deformation ×"+nextFactor:""].filter(Boolean).join(" · "));
    return true;
  };
  const inspect=(command:string)=>{
    const base=original.current;
    if(!tools||!base)return false;
    let {key,level}=plane.current;
    let factor=deform;
    if(command==="0"||command==="escape"){key="";level=50;factor=1;}
    else if(command==="d" && base.moves.length)factor=deform===1?0:deform===0?10:deform===10?100:1;
    else if(["[","]"].includes(command)&&["x","y","z","i"].includes(key))level=Math.max(1,Math.min(99,level+(command==="["?-5:5)));
    else if(["x","y","z","i","c","e","p","v"].includes(command)&&base.volume)key=command;
    else return false;
    return applyMode(key,level,factor);
  };
  const [bad, setBad] = useState(false);
  const last = useRef<[number, number] | null>(null);
  useEffect(() => {
    if (!tools || !canvas.current || !wall.current) return;
    const { panes: all } = wall.current, open = panes.current, mine = new tools.Pane(canvas.current);
    if (look) mine.look = look;
    mine.at = time.current.at; mine.turned = time.current.turned;
    pane.current = mine; all.add(mine); open.set(tile.key, mine);
    const fit = new ResizeObserver(() => mine.touch());
    fit.observe(canvas.current);
    const visible = new IntersectionObserver(([entry]) => { mine.visible = entry.isIntersecting; if (mine.visible) mine.touch(); });
    visible.observe(canvas.current);
    return () => { visible.disconnect(); fit.disconnect(); mine.clear(); all.delete(mine); open.delete(tile.key); };
    // The pane lives as long as its canvas; the look is only where it starts.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tools, tile.key]);
  useEffect(() => {
    if (!tools || !tile.url) { setField(null); return; }
    const controller = new AbortController();
    let gone = false;
    fetch(tile.url, { signal: controller.signal }).then((r) => { if (!r.ok) throw new Error(); return r.arrayBuffer(); }).then(tools.read)
      .then((f) => { if (!gone) {
        original.current=f;
        const {key,level}=plane.current;
        const next=key&&f.volume?tools.inspect(f,key,level,deform)??f:f;
        anchor.current=null;
        if(next===f){plane.current={key:"",level:50};setModeKey("");setSliceLevel(50);setInspection("");}
        setVolInfo(f.volume?{peak:f.volume.meta.peak,surfaceMax:f.fact.high,unit:f.fact.unit,limit:f.volume.meta.limit,violations:f.volume.meta.violations,peak_m:f.volume.meta.peak_m,hasPrincipal:!!f.volume.principal,hasVectors:!!f.volume.vectors,hasMotion:!!f.moves.length}:null);
        setField(next); setBad(false); onFact(next.fact);
      } }, () => { if (!gone) setBad(true); });
    return () => { gone = true; controller.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tools, tile.url]);
  const [low, high] = fact?.colors ? [fact.low, fact.high] : range && tools ? tools.span(range[0], range[1]) : [0, 1];
  const colors = fact?.colors ?? (range && tools ? tools.ramp(range[0], range[1], fact?.name, fact?.unit) : NONE);
  const enlarged = range?.[2] ?? 1, less = enlarged / (fact?.magnify ?? 1);
  const qtyName = fact && tools ? tools.cleanQuantity(fact.name) : fact?.name ?? "";
  const tickValues = (count: number) => Array.from({ length: count }, (_, i) => {
    const v = low + ((high - low) * i) / (count - 1);
    return Math.abs(v) < 1e-9 * Math.max(1, Math.abs(high - low)) ? "0" : num(v);
  });
  const gridTicks = tickValues(3), fullTicks = tickValues(5);
  // Keep grid cards crisp: hide raw mesh/step clutter on grid tiles, show full details when zoomed.
  const isNoisyNote = (s: string) => /\b\d+[×x]\d+\b|\bpoints\b|\bstep\s+\d+\b|\belements\b|\bmesh control\b|\bmillion cells\b|\bcut through\b|\bmean over\b/i.test(s);
  const cardCondition = fact?.note && !isNoisyNote(fact.note) && fact.note.length <= 28 ? fact.note : "";
  const toolLabel = fact?.tool || (fact?.note && /xlb/i.test(fact.note) ? "Autodesk XLB (CUDA)" : fact?.note && /su2|adjoint/i.test(fact.note) ? "SU2 CFD" : fact?.note && /dsmc|foam/i.test(fact.note) ? "OpenFOAM" : "OpenVertical GPU Solver");
  const methodLabel = fact?.method || fact?.note || "";
  useEffect(() => {
    if (pane.current) {
      pane.current.highRes = large;
      pane.current.touch();
    }
    if (field) pane.current?.show(field, [low, high], colors, less*deform);
  }, [field, low, high, colors, less, tools, deform, large]);
  // What is taken by the wheel must not scroll the page as well.
  useEffect(() => {
    const el = canvas.current;
    const zoom = (e: WheelEvent) => { e.preventDefault(); onTurn(tile.key, (l) => ({ ...l, zoom: Math.min(20, Math.max(0.3, l.zoom * Math.exp(-e.deltaY * 0.0012))) })); };
    el?.addEventListener("wheel", zoom, { passive: false });
    return () => el?.removeEventListener("wheel", zoom);
  });
  const running = tile.status === "running";
  const stamp = pausedAt !== undefined && tools && field && fact && fact.times.length > 1 && ["m/s", "Pa"].includes(fact.unit)
    ? `${num(field.film.length ? fact.times[tools.taken(fact, pausedAt)] : tools.interval(fact.times, pausedAt).t)} s` : "";
  const now = useNow(running), spent = lasted(tile.at, tile.ended ?? (running ? now : undefined));
  const empty = !field && (bad ? "This result could not be read." : tile.url ? "Loading" : running ? "Solving" : tile.status === "waiting" ? "Waits for its turn" : "It left no picture.");
  const [bodyName, testName] = splitTitle(tile.title);
  const myChecks = large ? relatedChecks(checks, tile) : [];
  const triggerSnapshot = () => {
    if (!fact) return;
    const frameTag = fact.times.length > 1 ? `Frame ${curFrame}/${fact.times.length}` : "";
    const sub = [qtyName + (fact.unit ? ` (${fact.unit})` : ""), frameTag, curTimeSec ? `t = ${curTimeSec}` : stamp, inspection || fact.note].filter(Boolean).join(" · ");
    const peakTag = volInfo ? `Solver peak ${num(volInfo.peak)} ${volInfo.unit}` + (volInfo.limit !== undefined ? ` (limit ${num(volInfo.limit)} ${volInfo.unit}, ${volInfo.violations ?? 0} violations)` : "") : "";
    const det = [toolLabel, methodLabel, peakTag].filter(Boolean).join(" — ");
    void pane.current?.snapshot(wall.current, tile.title, low, high, colors, fullTicks, sub, det).then((blob) => {
      if (!blob) return;
      const url = URL.createObjectURL(blob), a = document.createElement("a");
      const frameSlug = fact.times.length > 1 ? `_f${curFrame}` : "";
      const modeSlug = modeKey ? `_${modeKey}` : "";
      a.href = url; a.download = `${(tile.title.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "simulation")}${modeSlug}${frameSlug}.png`;
      a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  };
  const renderColorbar = (ticks: string[], tall: boolean) => (
    <div className={tall ? "space-y-1.5" : "space-y-1"}>
      <div className={"relative w-full rounded-full " + (tall ? "h-3" : "h-2")} style={{ background: `linear-gradient(90deg in srgb, ${colors.join(", ")})` }}>
        {ticks.slice(1, -1).map((_, idx, arr) => {
          const pct = ((idx + 1) * 100) / (arr.length + 1);
          const isZero = low < 0 && high > 0 && Math.abs(pct - (100 * -low) / (high - low)) < 2;
          if (isZero) return null;
          return <span key={idx} className={"pointer-events-none absolute -top-0.5 w-0.5 rounded-full bg-ink " + (tall ? "h-4" : "h-3")} style={{ left: `${pct}%` }} />;
        })}
        {low < 0 && high > 0 && <span title={`0 ${fact?.unit ?? ""}`} className={"absolute -top-0.5 w-0.5 rounded-full bg-ink " + (tall ? "h-4" : "h-3")} style={{ left: `${100 * -low / (high - low)}%` }} />}
      </div>
      <div className={"flex items-center justify-between font-mono tabular-nums " + (tall ? "text-xs text-ink-2" : "text-[10px] text-ink-3")}>
        {ticks.map((lbl, i) => <span key={i}>{lbl}</span>)}
      </div>
    </div>
  );
  const curFrame = tools && fact && fact.times.length > 1 ? tools.interval(fact.times, clock.at).nearest + 1 : 1;
  const curTimeSec = tools && field && fact && fact.times.length > 1
    ? `${num(field.film.length ? fact.times[tools.taken(fact, clock.at)] : tools.interval(fact.times, clock.at).t)} s` : "";
  const regimeTags = (fact?.note ?? "").split("·").map((s) => s.trim()).filter(Boolean);

  return (
    <section aria-label={tile.title} className={"flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border border-line bg-surface-1 " + (large ? "" : "last:[&_footer]:pr-16")}>
      <header className={"flex shrink-0 flex-col border-b border-line/50 " + (large ? "gap-1 px-4 py-2.5" : "gap-0.5 py-1.5 pl-3 pr-1.5")}>
        <div className="flex min-w-0 items-center justify-between gap-2">
          <h3 className={large ? "min-w-0 flex-1 text-sm font-semibold leading-none text-ink" : "min-w-0 flex-1 text-xs font-semibold leading-none text-ink"} title={tile.title}>{bodyName}</h3>
          <div className="flex shrink-0 items-center gap-0.5">
            {tile.status && <span className="mr-0.5 inline-flex items-center"><Outcome status={tile.status} short={short} time={spent} compact sizeClass={large ? "text-sm" : "text-xs"} /></span>}
            {field && fact && <button type="button" aria-label={`Download ${tile.title} snapshot`} title="Download high-res PNG snapshot" className={(large ? "size-6 rounded-md" : "size-5 rounded") + " inline-flex items-center justify-center text-ink-3 hover:bg-surface-2 hover:text-ink"} onClick={triggerSnapshot}><Download size={large ? 15 : 13} /></button>}
            {onLarge ? <button type="button" onClick={onLarge} aria-label={large ? "Show all" : `Enlarge ${tile.title}`} title={large ? "Back to grid" : "Enlarge & inspect"} className={(large ? "size-6 rounded-md" : "size-5 rounded") + " inline-flex items-center justify-center text-ink-3 hover:bg-surface-2 hover:text-ink"}>{large ? <LayoutGrid size={large ? 15 : 13} /> : <Maximize2 size={large ? 15 : 13} />}</button> : null}
          </div>
        </div>
        {testName && <p className={large ? "text-xs leading-tight text-ink-3" : "text-[11px] leading-tight text-ink-3"}>{testName}</p>}
      </header>
      <div className={"flex min-h-0 flex-1 " + (large ? "flex-col lg:flex-row" : "flex-col")}>
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <div className={"relative flex-1 " + (large ? "min-h-[260px]" : "min-h-0")}>
            <canvas ref={canvas} tabIndex={0} onKeyDown={e=>{if(!e.altKey&&!e.ctrlKey&&!e.metaKey&&inspect(e.key.toLowerCase())){e.preventDefault();e.stopPropagation();}}} role="img" aria-label={`${tile.title}. Drag to turn it, scroll to zoom, double-click to reset.`} className={"peer absolute inset-0 h-full w-full cursor-grab touch-none active:cursor-grabbing " + (field ? "" : "invisible")}
              onPointerDown={(e) => { e.currentTarget.focus({preventScroll:true}); e.currentTarget.setPointerCapture(e.pointerId); down.current=last.current = [e.clientX, e.clientY]; }}
              onPointerMove={(e) => {
                if (!last.current) return;
                const [x, y] = [e.clientX - last.current[0], e.clientY - last.current[1]];
                last.current = [e.clientX, e.clientY];
                onTurn(tile.key, (l) => ({ ...l, turn: l.turn - x * 0.009, tilt: Math.min(3, Math.max(-3, l.tilt + y * 0.009)) }), true);
              }}
              onPointerUp={e=>{
                last.current=null;
                if(!down.current || Math.hypot(e.clientX-down.current[0],e.clientY-down.current[1])>=3)return;
                const hit=pane.current?.probe(e.clientX,e.clientY);
                if(!hit){anchor.current=null;setInspection(field===original.current?"":field?.fact.method??"");return;}
                const p=hit.point.toArray(), a=anchor.current;
                const mm=a?Math.hypot(...p.map((x,i)=>x-a[i]))*1000:null;
                anchor.current=a?null:p;
                setInspection(hit.value.toPrecision(7)+" "+(fact?.unit??"")+(mm===null?"":" · display distance "+mm.toFixed(4)+" mm"));
              }} onPointerCancel={() => { last.current = null; }}
              onDoubleClick={() => tools && onTurn(tile.key, () => tools.LOOK)} />
            {inspection && <div className="pointer-events-none absolute left-3 top-2.5 rounded-md bg-ground/90 px-2 py-1 text-xs text-ink">{inspection}</div>}
            {large && field && (
              <div className="pointer-events-none absolute bottom-2.5 right-3 rounded-md bg-ground/70 px-2 py-0.5 text-[10px] text-ink-4 backdrop-blur-sm">
                Drag to orbit · Scroll to zoom · Double-click to reset
              </div>
            )}
            <p className="pointer-events-none absolute inset-0 hidden place-items-center text-xs text-fail peer-data-[decode-error]:grid">Frame unavailable</p>
            {!field && tile.media && (/\.(mp4|webm)$/i.test(tile.media) ? <video src={tile.media} muted loop autoPlay playsInline className="absolute inset-0 h-full w-full object-contain" /> : <img src={tile.media} alt={tile.title} className="absolute inset-0 h-full w-full object-contain p-2" />)}
            {empty && !tile.media && <p className={"absolute inset-0 grid place-items-center text-xs " + (bad ? "text-fail" : "text-ink-4")}>{empty}</p>}
          </div>
          {fact && field && <footer className={"shrink-0 " + (large ? "space-y-2 border-t border-line/60 px-5 py-3.5" : "space-y-1.5 px-3 pb-2.5 pt-1 text-[11px]")}>
            {renderColorbar(large ? fullTicks : gridTicks, large)}
            <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
              <span className={large ? "text-sm font-semibold text-ink" : "font-medium text-ink-2"}>{qtyName}{fact.unit && <span className={large ? "ml-1.5 font-mono text-xs font-normal text-ink-3" : "ml-1 font-mono text-[10px] font-normal text-ink-4"}>({fact.unit})</span>}</span>
              {!large && (stamp || cardCondition || (fact.magnify && enlarged !== 1)) && (
                <span className="text-[10px] text-ink-4">{[stamp, cardCondition, fact.magnify && enlarged !== 1 ? `×${num(enlarged)}` : ""].filter(Boolean).join(" · ")}</span>
              )}
              {large && curTimeSec && <span className="font-mono text-xs text-ink-3">t = {curTimeSec}</span>}
            </div>
          </footer>}
        </div>
        {large && fact && field && (
          <aside className="flex shrink-0 flex-col gap-3.5 overflow-y-auto border-t border-line bg-surface-0/70 p-4 lg:w-[340px] lg:border-l lg:border-t-0 xl:w-[370px]">
            <div className="rounded-xl border border-line bg-surface-1 p-3.5">
              <p className="text-[11px] font-medium uppercase tracking-wider text-ink-4">Field Range</p>
              <div className="mt-2 grid grid-cols-3 gap-2">
                {[["Min", num(low)], ["Mid", fullTicks[2]], ["Max", num(high)]].map(([lbl, val]) => (
                  <div key={lbl} className="rounded-lg bg-surface-2/80 px-2.5 py-2">
                    <span className="block text-[10px] text-ink-4">{lbl}</span>
                    <span className="mt-0.5 block font-mono text-sm font-semibold tabular-nums text-ink">{val}</span>
                  </div>
                ))}
              </div>
              <p className="mt-2 text-xs text-ink-3">{qtyName}{fact.unit ? ` measured in ${fact.unit}` : " (dimensionless)"}</p>
              {volInfo && (
                <div className="mt-2.5 space-y-1.5 border-t border-line/70 pt-2.5 text-xs">
                  <div className="flex items-baseline justify-between">
                    <span className="text-ink-4">Raw Solver Peak</span>
                    <span className="font-mono font-semibold text-ink">{volInfo.peak.toPrecision(6)} {volInfo.unit}</span>
                  </div>
                  <div className="flex items-baseline justify-between">
                    <span className="text-ink-4">Nodal Surface Max</span>
                    <span className="font-mono text-ink-2">{volInfo.surfaceMax.toPrecision(6)} {volInfo.unit}</span>
                  </div>
                  {volInfo.limit !== undefined && (
                    <div className="flex items-baseline justify-between">
                      <span className="text-ink-4">Allowable Limit</span>
                      <span className={"font-mono " + ((volInfo.violations ?? 0) > 0 ? "font-semibold text-fail" : "text-pass")}>
                        {num(volInfo.limit)} {volInfo.unit} · {volInfo.violations ?? 0} violations
                      </span>
                    </div>
                  )}
                  {volInfo.peak_m && (
                    <p className="font-mono text-[11px] text-ink-4">Peak at ({volInfo.peak_m.map((x) => (x * 1000).toFixed(2)).join(", ")}) mm</p>
                  )}
                </div>
              )}
            </div>

            {volInfo && (
              <div className="space-y-2.5 rounded-xl border border-line bg-surface-1 p-3.5">
                <div className="flex items-center justify-between">
                  <p className="text-[11px] font-medium uppercase tracking-wider text-ink-4">Inspection Mode</p>
                  {volInfo.hasMotion && (
                    <button type="button" onClick={() => inspect("d")} className="rounded-md border border-line bg-surface-2 px-2 py-0.5 font-mono text-[11px] text-ink-2 hover:text-ink">Deform ×{deform}</button>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {([
                    ["", "Smooth"],
                    ["e", "Element"],
                    ["c", "Critical"],
                    ...(volInfo.hasPrincipal ? [["p", "Principal"]] : []),
                    ...(volInfo.hasVectors ? [["v", "Vectors"]] : []),
                    ["x", "X Slice"],
                    ["y", "Y Slice"],
                    ["z", "Z Slice"],
                    ["i", "Isosurface"],
                  ] as [string, string][]).map(([k, lbl]) => (
                    <button key={k || "0"} type="button" aria-pressed={modeKey === k} onClick={() => applyMode(k, sliceLevel, deform)}
                      className={"rounded-lg px-2.5 py-1 text-[11px] font-medium " + (modeKey === k ? "bg-ink text-ground" : "border border-line bg-surface-2 text-ink-2 hover:text-ink")}>
                      {lbl}
                    </button>
                  ))}
                </div>
                {["x", "y", "z", "i"].includes(modeKey) && (
                  <label className="block space-y-1 pt-1">
                    <div className="flex items-center justify-between text-[11px] text-ink-3">
                      <span>{modeKey === "i" ? "Isosurface threshold" : `${modeKey.toUpperCase()} cut position`}</span>
                      <span className="font-mono tabular-nums">{sliceLevel}%</span>
                    </div>
                    <input type="range" min={1} max={99} step={1} value={sliceLevel} className="ov-range w-full"
                      onChange={(e) => applyMode(modeKey, Number(e.target.value), deform)} />
                  </label>
                )}
              </div>
            )}

            <div className="space-y-2.5 rounded-xl border border-line bg-surface-1 p-3.5">
              <div>
                <p className="text-[11px] font-medium uppercase tracking-wider text-ink-4">Solver / Tool</p>
                <p className="mt-1 text-sm font-semibold text-ink">{toolLabel}</p>
              </div>
              <div className="border-t border-line/70 pt-2.5">
                <p className="text-[11px] font-medium uppercase tracking-wider text-ink-4">Main Numerical Method</p>
                <p className="mt-1 text-xs leading-relaxed text-ink-2">{methodLabel || "GPU-accelerated continuum field simulation"}</p>
              </div>
              {regimeTags.length > 0 && (
                <div className="flex flex-wrap gap-1.5 border-t border-line/70 pt-2.5">
                  {regimeTags.map((tag, i) => (
                    <span key={i} className="rounded-md border border-line bg-surface-2 px-2 py-0.5 font-mono text-[11px] text-ink-2">{tag}</span>
                  ))}
                </div>
              )}
            </div>

            {fact.times.length > 1 && tools && (
              <div className="space-y-2 rounded-xl border border-line bg-surface-1 p-3.5">
                <div className="flex items-center justify-between">
                  <p className="text-[11px] font-medium uppercase tracking-wider text-ink-4">Frame Replay</p>
                  <span className="font-mono text-xs tabular-nums text-ink-2">{clock.turned ? "3D Orbit View" : `${curFrame} / ${fact.times.length}`}</span>
                </div>
                <input type="range" min={0} max={1} step={0.0001} value={clock.at} aria-label="Replay frame scrubber" className="ov-range w-full"
                  onChange={(e) => onSeek(Number(e.target.value), false)} />
                <div className="flex items-center gap-2">
                  <button type="button" onClick={() => onSeek(time.current.at, !clock.on)} className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-ground hover:bg-ink-2">
                    {clock.on ? <><Pause className="size-3.5" />Pause</> : <><Play className="size-3.5 fill-current" />Play</>}
                  </button>
                  <button type="button" aria-label="Step back" onClick={() => onSeek(tools.sampleStep(fact.times, time.current.at, -1))} className="grid size-8 place-items-center rounded-lg border border-line bg-surface-2 text-ink-2 hover:text-ink"><ChevronLeft size={15} /></button>
                  <button type="button" aria-label="Step forward" onClick={() => onSeek(tools.sampleStep(fact.times, time.current.at, 1))} className="grid size-8 place-items-center rounded-lg border border-line bg-surface-2 text-ink-2 hover:text-ink"><ChevronRight size={15} /></button>
                </div>
                {curTimeSec && <p className="font-mono text-xs text-ink-3">Timestamp: {curTimeSec}</p>}
              </div>
            )}

            {myChecks.length > 0 && (
              <div className="space-y-2 rounded-xl border border-line bg-surface-1 p-3.5">
                <p className="text-[11px] font-medium uppercase tracking-wider text-ink-4">Verified Benchmarks</p>
                <div className="space-y-2">
                  {myChecks.map((c, i) => (
                    <div key={i} className="rounded-lg bg-surface-2/70 px-2.5 py-2">
                      <div className="flex items-start gap-1.5">
                        <CheckIcon size={13} className="mt-0.5 shrink-0 text-pass [stroke-width:3]" />
                        <p className="min-w-0 flex-1 text-xs leading-snug text-ink-2">{str(c.name)}</p>
                      </div>
                      <div className="mt-1 flex items-baseline justify-between pl-5 font-mono text-xs">
                        <span className="font-semibold text-ink">{typeof c.measured === "number" ? num(c.measured) : str(c.measured)}{c.unit ? ` ${c.unit}` : ""}</span>
                        <span className="text-[11px] text-ink-4">target {str(c.limit)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <button type="button" onClick={triggerSnapshot} className="mt-auto inline-flex w-full items-center justify-center gap-2 rounded-xl border border-line-strong bg-surface-2 px-3.5 py-2.5 text-xs font-medium text-ink hover:bg-surface-3">
              <Download size={14} />
              Download Publication PNG
            </button>
          </aside>
        )}
      </div>
    </section>
  );
}
