import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { Model3D } from "@/components/studio/Model3D";
import { useDock } from "@/components/studio/Player";
import { post, PRINTERS_URL, RUNS_URL, send } from "@/lib/api";
import { Check, ChevronDown, ChevronRight, CircleAlert, Clock, Download, Loader2, Pause, Printer, RotateCw, Search, Wifi, WifiOff, X } from "@/lib/keyline";

interface Link { kind: string; host: string; port: string; title: string }
interface Way { id: string; title: string; port: string; key: string; must: boolean }
interface Known { ready: boolean; note: string; printers: string[]; choice: Partial<Wish>; links: Record<string, Link> }
interface Wish { printer: string; material: string; quality: string; plate: string; copies: number; part: string; scale: number }
interface Setup {
  key: string; part: string; parts: string[]; printer: string; material: string; materials: string[]; plate: string; plates: string[]; bed_mm: number[]; part_mm: number[];
  layer_mm: number; infill_percent: number; turn: number[]; fits: boolean; why_not: string | null; overhang_mm2: number; strength_percent: number; ways: Way[];
}
interface Job { status: "ready" | "running" | "done" | "error"; error: string | null; result: { seconds: number; grams: number; meters: number; layers: number; warnings: string[]; before: string } | null }
interface Force { face: number; click: number[]; at: number[]; spot: boolean; direction: string; flat: boolean; newtons: number }
interface Loads { held: number[]; forces: Force[]; safety: number; version: string }
interface Scale { low: number; high: number; colors: string[]; limit?: number; larger?: number }
interface Infill {
  zones: { infill: number; share: number }[]; mean_infill: number; infill_holds: number; walls_hold: number; even_infill_holds: number; even_walls_hold: number; stiffer_percent: number; moves_mm: number; scales: { stress: Scale; infill: Scale };
}
interface Study { status: Job["status"]; stage?: string; share?: number; error: string | null; result: Infill | null }
interface Now { state: string; percent: number | null; left_s: number | null; file: string | null; nozzle: number | null; bed: number | null; problems: string[] }

const time = (s: number) => { const m = Math.max(1, Math.round(s / 60)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };
const field = "h-8 w-full min-w-0 rounded-lg border border-line-strong bg-surface-1 px-2.5 text-xs text-ink placeholder:text-ink-4";
const button = "flex h-9 w-full items-center justify-center gap-1.5 rounded-lg text-xs font-medium disabled:opacity-50 ";
const main = button + "bg-ink text-ground hover:bg-ink-2";
const second = button + "border border-line-strong text-ink-2 hover:bg-surface-3";
function Row({ name, children }: { name: string; children: React.ReactNode }) {
  return <label className="grid grid-cols-[76px_1fr] items-center gap-2"><span className="text-ink-3">{name}</span>{children}</label>;
}
function Pick({ name, value, options, onPick }: { name: string; value: string; options: (string | [string, string])[]; onPick: (value: string) => void }) {
  return <Row name={name}><select value={value} onChange={(e) => onPick(e.target.value)} className={field}>
    {options.map((o) => { const [id, label] = Array.isArray(o) ? o : [o, o]; return <option key={id} value={id}>{label}</option>; })}
  </select></Row>;
}
/** A few answers side by side, each with its words and what it means. */
function Choice({ name, value, options, onPick }: { name: string; value: string; options: [string, string, string?][]; onPick: (value: string) => void }) {
  return <div role="group" aria-label={name} className="flex rounded-lg bg-surface-2 p-0.5">
    {options.map(([id, label, help]) => <button key={id} type="button" aria-pressed={value === id} title={help} onClick={() => onPick(id)}
      className={"h-7 min-w-0 flex-1 rounded-md px-1 text-xs disabled:opacity-50 " + (value === id ? "bg-surface-0 font-medium text-ink shadow-sm ring-1 ring-line-strong" : "text-ink-3 hover:text-ink")}>{label}</button>)}
  </div>;
}
function Part({ name, side, children }: { name: string; side?: React.ReactNode; children: React.ReactNode }) {
  return <section className="flex flex-col gap-2"><h3 className="flex items-baseline justify-between font-medium text-ink">{name}{side}</h3>{children}</section>;
}

const WHERE: [string, string][] = [["-z", "Down"], ["+z", "Up"], ["-x", "Left"], ["+x", "Right"], ["-y", "To the front"], ["+y", "To the back"]];
const HELD = "#14b8a6", PUSHED = "#ef4444";
/** The faces that are held and the forces, as they were clicked in the model. */
function Clicked({ loads, as, onAs, onChange }: { loads: Loads; as: string; onAs: (as: string) => void; onChange: (more: Partial<Loads>) => void }) {
  const edit = (i: number, more: Partial<Force>) => onChange({ forces: loads.forces.map((f, k) => (k === i ? { ...f, ...more } : f)) });
  const away = (name: string, go: () => void) => <button type="button" aria-label={`Remove ${name}`} onClick={go} className="grid size-5 place-items-center rounded text-ink-4 hover:bg-surface-3 hover:text-ink"><X size={11} /></button>;
  const dot = (color: string) => <span aria-hidden className="size-2 shrink-0 rounded-full" style={{ background: color }} />;
  return <>
    <Part name={as === "held" ? "Where is the part held?" : "Where does the force act?"}>
      <Choice name="What a click sets" value={as} onPick={onAs} options={[["held", "Held"], ["force", "Force"]]} />
      <p className="text-ink-3">{as === "held" ? "Click the faces that cannot move: screw holes, or the side on the wall." : "Click the face that is pushed or pulled."}</p>
    </Part>
    {loads.held.length > 0 && <Part name="Held"><ul className="flex flex-wrap gap-1.5">
      {loads.held.map((k) => <li key={k} className="flex h-7 items-center gap-1.5 rounded-lg border border-line-strong pl-2 pr-1 text-ink">{dot(HELD)}Face {k + 1}{away(`face ${k + 1}`, () => onChange({ held: loads.held.filter((h) => h !== k) }))}</li>)}
    </ul></Part>}
    {loads.forces.map((f, i) => <section key={f.face} aria-label={`Force on face ${f.face + 1}`} className="flex flex-col gap-2 rounded-lg border border-line-strong p-2">
      <div className="flex items-center gap-1.5 font-medium text-ink">{dot(PUSHED)}<span className="flex-1">Force on face {f.face + 1}</span>{away(`force on face ${f.face + 1}`, () => onChange({ forces: loads.forces.filter((_, k) => k !== i) }))}</div>
      <div className="grid grid-cols-[1fr_auto_1.4fr] items-center gap-2"><Amount name="Force in newton" value={f.newtons} low={1} high={1000000} onSet={(newtons) => edit(i, { newtons })} /><span className="text-ink-3" title="10 N is the weight of 1 kg">N</span>
        <select aria-label="Direction" value={f.direction} onChange={(e) => edit(i, { direction: e.target.value })} className={field}>
          {[...(f.flat ? [["in", "Press in"], ["out", "Pull out"]] : []), ...WHERE].map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></div>
      <Choice name="Where on the face" value={f.spot ? "spot" : "face"} onPick={(on) => edit(i, { spot: on === "spot" })} options={[["face", "Whole face"], ["spot", "Where I clicked"]]} />
    </section>)}
    <Part name="Safety"><Choice name="Safety" value={String(loads.safety)} onPick={(n) => onChange({ safety: Number(n) })} options={[["2", "2×"], ["3", "3×"], ["4", "4×"]]} /></Part>
  </>;
}

const shade = (scale: Scale, value: number) => {
  const at = Math.min(1, Math.max(0, (value - scale.low) / (scale.high - scale.low || 1))) * (scale.colors.length - 1), i = Math.min(scale.colors.length - 2, Math.floor(at));
  return `color-mix(in srgb, ${scale.colors[i + 1]} ${Math.round(100 * (at - i))}%, ${scale.colors[i]})`;
};
/** What the stress analysis found: the scale of the film on screen, how much holds, and the zones. */
function Found({ found, safety, film, onFilm }: { found: Infill; safety: number; film: string; onFilm: (film: string) => void }) {
  const { stress, infill } = found.scales, scale = film === "stress" ? stress : infill, unit = film === "stress" ? " MPa" : "%";
  const times = (n: number) => `${n.toFixed(1)}×`;
  return <>
    <div className="flex flex-col gap-2">
      <Choice name="Film" value={film} onPick={onFilm} options={[["stress", "Stress"], ["infill", "Infill"]]} />
      <div aria-hidden className="h-2 rounded-full" style={{ background: `linear-gradient(to right, ${scale.colors.join(", ")})` }} />
      <p className="flex justify-between tabular-nums text-ink-3"><span>{scale.low}{unit}</span><span>{scale.high}{unit}</span></p>
      {film === "stress" && <p className="text-ink-4">The plastic gives at {stress.limit} MPa.{(stress.larger ?? 1) > 1 && ` Bending is drawn ${stress.larger}× larger.`}</p>}
    </div>
    <table className="w-full tabular-nums"><thead><tr className="text-left text-ink-3"><th className="pb-1.5 font-normal">Holds the load</th><th className="pb-1.5 text-right font-normal">Optimized</th><th className="pb-1.5 text-right font-normal" title="The same plastic, spread evenly">Even infill</th></tr></thead>
      <tbody>{([["Infill", found.infill_holds, found.even_infill_holds], ["Walls", found.walls_hold, found.even_walls_hold]] as const).map(([name, now, even]) => <tr key={name} className="border-t border-line">
        <th className="py-1.5 text-left font-normal text-ink-2">{name}</th><td className={"py-1.5 text-right font-semibold " + (now >= 0.9 * safety ? "text-pass" : now >= 1 ? "text-warn" : "text-fail")}>{times(now)}</td><td className="py-1.5 text-right text-ink-3">{times(even)}</td></tr>)}</tbody></table>
    {found.walls_hold < 0.9 * safety ? <p className="text-warn">The walls give first. More infill does not help there: make the part thicker where it is red.</p>
      : found.infill_holds < 0.9 * safety && <p className="text-warn">Even the densest infill is not enough here. Make the part thicker.</p>}
    <Part name="Zones" side={<span className="font-normal tabular-nums text-ink-3">{Math.round(found.mean_infill)}% on average</span>}>
      <ul className="flex flex-col gap-1.5">{found.zones.map((z) => <li key={z.infill} className="grid grid-cols-[40px_1fr_32px] items-center gap-2 tabular-nums"><span className="text-ink">{z.infill}%</span>
        <span aria-hidden className="h-2 rounded-full" style={{ width: `${Math.max(2, 100 * z.share)}%`, background: shade(infill, z.infill) }} /><span className="text-right text-ink-3" title="Share of the inside">{Math.round(100 * z.share)}%</span></li>)}</ul>
    </Part>
    <p className="text-ink-4">Computed, not tested on a printed part.</p>
  </>;
}

const STATES: Record<string, [string, string, typeof Check]> = {
  idle: ["Ready", "text-pass", Check], cancelled: ["Ready", "text-pass", Check], finished: ["Finished", "text-pass", Check], printing: ["Printing", "text-copper", Printer], paused: ["Paused", "text-warn", Pause],
  failed: ["Failed", "text-fail", CircleAlert], offline: ["Not reachable", "text-fail", WifiOff],
};

/** The connected printer: what it is doing and, with a sliced part, the start. Before that, how to reach it. */
function Machine({ printer, link, ways, start, onLinks }: { printer: string; link?: Link; ways: Way[]; start?: { plate: string; go: () => Promise<unknown> }; onLinks: () => Promise<unknown> }) {
  const [now, setNow] = useState<Now | null>(null);
  const [open, setOpen] = useState(false);
  const [asks, setAsks] = useState<"" | "start" | "stop">("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [told, setTold] = useState({ kind: "", host: "", port: "", key: "", serial: "" });
  const linked = !!link;
  const look = useCallback(() => fetch(`${PRINTERS_URL}/state?printer=${encodeURIComponent(printer)}`).then(async (r) => { const d = await r.json(); if (!r.ok) throw new Error(d.message); setNow(d as Now); })
    .catch((e: Error) => setNow({ state: "offline", percent: null, left_s: null, file: null, nozzle: null, bed: null, problems: [e.message] })), [printer]);
  useEffect(() => {
    if (!linked) return;
    let timer = 0, gone = false;
    const again = () => void look().then(() => { if (!gone) timer = window.setTimeout(again, 4000); });
    again();
    return () => { gone = true; window.clearTimeout(timer); };
  }, [linked, look]);
  const act = async (what: () => Promise<unknown>) => {
    setBusy(true); setError("");
    try { await what(); setAsks(""); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  const wrong = error && <p role="alert" className="font-medium text-fail">{error}</p>;

  if (!link) {
    if (!ways.length) return <p className="text-ink-3">This printer can't be started from here yet. Save the G-code instead.</p>;
    const way = ways.find((w) => w.id === told.kind) ?? ways[0];
    if (!open) return <button type="button" onClick={() => setOpen(true)} className={start ? main : second}><Wifi size={14} />Connect printer</button>;
    const set = (more: Partial<typeof told>) => setTold({ ...told, ...more });
    const join = () => void act(async () => { await send(`${PRINTERS_URL}/link`, { ...told, printer, kind: way.id }); setTold({ kind: "", host: "", port: "", key: "", serial: "" }); setOpen(false); await onLinks(); });
    return <form aria-label="Connect printer" onSubmit={(e) => { e.preventDefault(); join(); }} className="flex flex-col gap-2.5">
      {ways.length > 1 && <Pick name="Type" value={way.id} options={ways.map((w): [string, string] => [w.id, w.title])} onPick={(kind) => set({ kind, port: "" })} />}
      <Row name="Address"><input required autoFocus value={told.host} placeholder="192.168.1.20" spellCheck={false} onChange={(e) => set({ host: e.target.value })} className={field} /></Row>
      {way.port && <Row name="Port"><input inputMode="numeric" value={told.port} placeholder={way.port} onChange={(e) => set({ port: e.target.value })} className={field} /></Row>}
      <Row name={way.key}><input type="password" autoComplete="off" required={way.must} value={told.key} placeholder={way.must ? "" : "Only if it has one"} onChange={(e) => set({ key: e.target.value })} className={field} /></Row>
      {way.id === "bambu" && <Row name="Serial no."><input required value={told.serial} spellCheck={false} onChange={(e) => set({ serial: e.target.value })} className={field} /></Row>}
      {wrong}
      <div className="flex gap-1.5"><button type="submit" disabled={busy} className={start ? main : second}>{busy ? <><Loader2 size={13} className="animate-spin" />Connecting</> : "Connect"}</button>
        <button type="button" onClick={() => { setOpen(false); setError(""); }} className={second}>Cancel</button></div>
      <p className="text-ink-4">The key stays on this computer.</p>
    </form>;
  }

  const [word, color, Icon] = STATES[now?.state ?? ""] ?? [now ? now.state[0].toUpperCase() + now.state.slice(1) : "Looking", "text-ink-3", Clock];
  const works = now?.state === "printing" || now?.state === "paused";
  return <div className="flex flex-col gap-2.5" aria-live="polite">
    <div className="flex items-center justify-between gap-2">
      <span className={"flex items-center gap-1.5 font-semibold " + color}><Icon size={14} strokeWidth={2.4} />{word}</span>
      {works ? <span className="tabular-nums text-ink-3">{Math.round(now.percent ?? 0)}%{now.left_s ? ` · ${time(now.left_s)} left` : ""}</span>
        : !start && <button type="button" disabled={busy} onClick={() => void act(async () => { await send(`${PRINTERS_URL}/unlink`, { printer }); setNow(null); await onLinks(); })} className="text-ink-4 hover:text-ink">Disconnect</button>}
    </div>
    {works && <div role="progressbar" aria-label="Print" aria-valuenow={Math.round(now.percent ?? 0)} className="h-1.5 overflow-hidden rounded-full bg-surface-3"><div className="h-full rounded-full bg-copper transition-[width]" style={{ width: `${now.percent ?? 0}%` }} /></div>}
    {now && (now.nozzle !== null || now.bed !== null) && <p className="tabular-nums text-ink-3">Nozzle {Math.round(now.nozzle ?? 0)} °C · Bed {Math.round(now.bed ?? 0)} °C</p>}
    {now?.problems.map((p) => <p key={p} className="text-warn">{p}</p>)}
    {wrong}
    {asks ? <>
      <p className="font-medium text-ink">{asks === "stop" ? "Stop this print? It can't go on afterwards." : `Is the plate empty, and is it the ${start?.plate}?`}</p>
      <div className="flex gap-1.5">
        <button type="button" disabled={busy} onClick={() => void act(async () => { if (asks === "stop") await send(`${PRINTERS_URL}/stop`, { printer }); else await start?.go(); await look(); })} className={main}>
          {busy ? <Loader2 size={13} className="animate-spin" /> : asks === "stop" ? "Stop print" : "Yes, start"}</button>
        <button type="button" disabled={busy} onClick={() => { setAsks(""); setError(""); }} className={second}>{asks === "stop" ? "Keep printing" : "Not yet"}</button>
      </div></>
      : works ? <button type="button" onClick={() => setAsks("stop")} className={second}>Stop</button>
      : start && <button type="button" disabled={!now || now.state === "offline"} onClick={() => setAsks("start")} className={main}><Printer size={14} />Print</button>}
  </div>;
}

/** The printers by name. The connected ones and the last one come first. */
function Printers({ known, now, onPick }: { known: Known; now: string; onPick: (name: string) => void }) {
  const [typed, setTyped] = useState("");
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
  const first = [...new Set([now, ...Object.keys(known.links)])].filter((n) => known.printers.includes(n));
  const found = (words.length ? known.printers : [...first, ...known.printers.filter((n) => !first.includes(n))]).filter((n) => words.every((w) => n.toLowerCase().includes(w)));
  return <>
    <label className="flex h-9 shrink-0 items-center gap-2 rounded-lg border border-line-strong bg-surface-1 px-2.5 text-ink-3 focus-within:border-ink-4"><Search size={14} />
      <input type="search" aria-label="Search printers" autoFocus={!now} value={typed} placeholder={`Search ${known.printers.length.toLocaleString("en")} printers`} onChange={(e) => setTyped(e.target.value)} className="min-w-0 flex-1 bg-transparent text-xs text-ink outline-none placeholder:text-ink-4" /></label>
    <ul aria-label="Printers" className="-mx-1 min-h-32 flex-1 overflow-y-auto">
      {found.slice(0, 60).map((n) => <li key={n}><button type="button" aria-pressed={n === now} onClick={() => onPick(n)}
        className={"flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left " + (n === now ? "bg-surface-3 font-medium text-ink" : "text-ink-2 hover:bg-surface-2")}>
        <span className="min-w-0 flex-1 truncate">{n}</span>{known.links[n] && <Wifi size={13} aria-label="Connected" className="shrink-0 text-pass" />}{n === now && <Check size={14} strokeWidth={2.4} className="shrink-0" />}</button></li>)}
      {!found.length && <li className="px-2.5 py-2 text-ink-3">No printer has this name.</li>}
    </ul>
  </>;
}

/** From a part to a print: the printer, the part on its bed, for optimized infill its loads, and the finished program with the film of it. */
export function Print({ run, file }: { run: string; file: string }) {
  const [known, setKnown] = useState<Known | null>(null);
  const [wish, setWish] = useState<Wish>({ printer: "", material: "PLA", quality: "normal", plate: "", copies: 1, part: "", scale: 100 });
  const [choosing, setChoosing] = useState(false);
  const [up, setUp] = useState("strong");
  const [setup, setSetup] = useState<Setup | null>(null);
  const [how, setHow] = useState({ supports: "needed", infill: "", brim: "auto", smooth: false, optimized: false });
  const [loading, setLoading] = useState(false);
  const [loads, setLoads] = useState<Loads | null>(null);
  const [as, setAs] = useState("held");
  const [study, setStudy] = useState<Study | null>(null);
  const [film, setFilm] = useState("stress");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const turn = useRef(0);
  const foot = useRef<HTMLDivElement>(null);
  useDock(foot);

  const place = useCallback(async (next: Wish, more: { turn?: number[]; then?: string; face?: number[] }) => {
    setWish(next); setJob(null); setError("");
    if (!next.printer) return;
    const mine = (turn.current += 1);
    setBusy(true);
    try {
      const told = await post<Setup>(`/${run}/print`, { file, ...next, ...more });
      if (mine !== turn.current) return;
      setSetup(told); setLoads(null); setStudy(null);
    } catch (e) { if (mine === turn.current) setError((e as Error).message); }
    if (mine === turn.current) setBusy(false);
  }, [run, file]);

  useEffect(() => {
    let timer = 0, gone = false;
    const look = () => fetch(PRINTERS_URL).then((r) => r.json()).then((told: Known & { message?: string }) => {
      if (gone) return;
      if (told.message) { setError(told.message); return; }
      setKnown(told);
      if (!told.ready) { timer = window.setTimeout(look, 3000); return; }
      void place({ printer: "", material: "PLA", quality: "normal", plate: "", copies: 1, part: "", scale: 100, ...told.choice }, { then: "strong" });
    }).catch(() => { if (!gone) timer = window.setTimeout(look, 3000); });
    void look();
    return () => { gone = true; turn.current += 1; window.clearTimeout(timer); };
  }, [place]);

  const at = setup && `/${run}/print/${setup.key}`;
  const running = job?.status === "running";
  useEffect(() => {
    if (!running || !at) return;
    const id = window.setInterval(() => { void fetch(RUNS_URL + at).then((r) => r.json()).then((told: Job) => { if (told.status) setJob((old) => old && told); }).catch(() => {}); }, 700);
    return () => window.clearInterval(id);
  }, [running, at]);

  const change = (more: Partial<Wish>) => void place({ ...wish, ...more }, "part" in more || !setup ? { then: up || "strong" } : { turn: setup.turn });
  const rotate = (then: string) => { setUp(then.length > 1 ? then : ""); void place(wish, { turn: setup?.turn, then }); };
  const set = (more: Partial<typeof how>) => { setHow({ ...how, ...more }); setJob(null); };
  const slice = async () => {
    setError(""); setJob({ status: "running", error: null, result: null });
    try { setJob(await post<Job>(at as string, { ...how, infill: how.infill === "" ? null : Number(how.infill) })); }
    catch (e) { setJob(null); setError((e as Error).message); }
  };
  const load = async (more: object) => {
    const mine = (turn.current += 1);
    setError(""); setStudy(null);
    try { const told = await post<Loads>(`${at}/loads`, more); if (mine === turn.current) setLoads(told); }
    catch (e) { if (mine === turn.current) setError((e as Error).message); }
  };
  const solving = study?.status === "running", found = study?.status === "done" ? study.result : null;
  useEffect(() => {
    if (!solving || !at) return;
    const id = window.setInterval(() => { void fetch(`${RUNS_URL}${at}/infill`).then((r) => r.json()).then((told: Study) => { if (told.status) setStudy((old) => old && told); }).catch(() => {}); }, 500);
    return () => window.clearInterval(id);
  }, [solving, at]);
  const optimize = async () => {
    setError(""); setStudy({ status: "running", stage: "Starting", share: 0, error: null, result: null });
    try { setStudy(await post<Study>(`${at}/infill`)); } catch (e) { setStudy(null); setError((e as Error).message); }
  };
  const links = () => fetch(PRINTERS_URL).then((r) => r.json()).then((told: Known) => { if (told.ready) setKnown(told); });
  const done = job?.status === "done" ? job.result : null;
  const wrong = error || job?.error || study?.error || "";
  const steps = how.optimized ? ["Printer", "Setup", "Loads", "Print"] : ["Printer", "Setup", "Print"];
  const step = done ? "Print" : choosing || !wish.printer ? "Printer" : loading && how.optimized ? "Loads" : "Setup";
  const go = (to: string) => { setChoosing(to === "Printer"); setLoading(to === "Loads"); setJob(null); setError(""); if (to === "Loads" && !loads) void load({}); };
  const machine = setup && setup.printer === wish.printer && known && { printer: wish.printer, link: known.links[wish.printer], ways: setup.ways, onLinks: links };
  return (
    <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
      <div className="relative min-h-[240px] min-w-0 flex-1 bg-surface-1">
        {setup && at && (done ? <Model3D key="film" url={`${RUNS_URL}${at}/print.glb`} title="3D print" />
          : step === "Loads" ? found ? <Model3D key={film} url={`${RUNS_URL}${at}/infill_${film === "stress" ? "stress" : "map"}.glb?v=${loads?.version}`} title={film === "stress" ? "Stress" : "Infill"} />
            : loads && <Model3D key="loads" url={`${RUNS_URL}${at}/loads.glb?v=${loads.version}`} title="Loads" onTouch={(part, spot) => { if (!solving && part.startsWith("Face ")) void load({ touch: { part, at: spot, as } }); }} />
          : <Model3D key="setup" url={`${RUNS_URL}${at}/print_setup.glb`} title="Print setup" onTouch={(name, face) => { if (!busy && !running && (name === "Part" || name === "Overhang")) { setUp(""); void place(wish, { turn: setup.turn, face }); } }} />)}
        {!setup && !wrong && <p className="p-6 text-xs text-ink-3">{known && !known.ready ? known.note : known && !wish.printer ? "" : "Loading"}</p>}
      </div>
      <aside aria-label="Print" className="flex w-full shrink-0 flex-col border-line text-xs max-sm:max-h-[60%] max-sm:border-t sm:w-80 sm:border-l">
        <ol className="flex shrink-0 items-center gap-0.5 border-b border-line px-3 py-2.5">
          {steps.map((name, i) => { const at_ = i + 1, here = steps.indexOf(step) + 1; return <Fragment key={name}>
            {i > 0 && <ChevronRight size={11} aria-hidden className="shrink-0 text-ink-4" />}
            <li><button type="button" aria-current={here === at_ ? "step" : undefined} disabled={running || solving || at_ >= here} onClick={() => go(name)}
              className={"flex items-center gap-1 rounded-lg px-0.5 py-1 " + (here === at_ ? "font-semibold text-ink" : at_ < here ? "text-ink-2 hover:bg-surface-2" : "text-ink-4")}>
              <span className={"grid size-5 place-items-center rounded-full text-[11px] tabular-nums " + (here === at_ ? "bg-ink text-ground" : "bg-surface-3")}>{at_ < here ? <Check size={11} strokeWidth={3} /> : at_}</span>{name}</button></li>
          </Fragment>; })}
        </ol>

        {step === "Printer" && known?.ready && <div className="flex min-h-0 flex-1 flex-col gap-3 p-3">
          <Printers known={known} now={wish.printer} onPick={(printer) => { setChoosing(true); if (printer !== wish.printer || !setup) change({ printer, plate: "" }); }} />
        </div>}

        {step === "Setup" && setup && <fieldset disabled={running} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-3">
          <p className="truncate text-ink-3">{wish.printer}</p>
          {setup.parts.length > 1 && <Pick name="Part" value={setup.part} options={setup.parts} onPick={(part) => change({ part })} />}
          <Part name="Orientation" side={<span title="How much of the solid part's strength is left when it is printed this way up." className="font-normal tabular-nums text-ink-3">Strength {setup.strength_percent}%</span>}>
            <Choice name="Orientation" value={up} onPick={rotate} options={[["strong", "Strongest", "Layers lie so that they are pulled apart the least"], ["best", "Least support", "The way up that needs the least support"]]} />
            <div className="flex items-center gap-1.5">
              <span className="flex-1 text-ink-4">Or click a face to lay it down.</span>
              {["x", "y", "z"].map((axis) => <button key={axis} type="button" disabled={busy} aria-label={`Turn about ${axis.toUpperCase()}`} title={`Turn 90° about ${axis.toUpperCase()}`} onClick={() => rotate(axis)}
                className="flex h-7 items-center gap-1 rounded-lg border border-line-strong px-1.5 text-ink-2 hover:bg-surface-3 disabled:opacity-50"><RotateCw size={11} />{axis.toUpperCase()}</button>)}
            </div>
          </Part>
          <Part name="Supports">
            <Choice name="Supports" value={how.supports} onPick={(supports) => set({ supports })} options={[["needed", "As needed", "Thin walls under what hangs over"], ["waves", "Waves", "Prints what hangs over in the air, in waves, without supports"], ["none", "None"]]} />
          </Part>
          <Part name="Infill" side={<span className="font-normal tabular-nums text-ink-3">{how.optimized ? "Dense where the load goes" : `${how.infill || setup.infill_percent}%`}</span>}>
            <Choice name="Infill" value={how.optimized ? "optimized" : "normal"} onPick={(id) => set({ optimized: id === "optimized" })} options={[["normal", "Normal", "The same everywhere"], ["optimized", "Optimized", "You click where the part is held and pushed. A stress analysis finds how dense the inside has to be."]]} />
          </Part>
          <Part name="Quality" side={<span className="font-normal tabular-nums text-ink-3">{setup.layer_mm} mm layers</span>}>
            <Choice name="Quality" value={wish.quality} onPick={(quality) => change({ quality })} options={[["draft", "Draft"], ["normal", "Normal"], ["fine", "Fine"]]} />
          </Part>
          <div className="flex flex-col gap-2">
            <Row name="Size"><span className="flex items-center gap-2"><Amount name="Size in percent" value={wish.scale} low={1} high={1000} onSet={(scale) => change({ scale })} />
              <span className="shrink-0 tabular-nums text-ink-3">% · {setup.part_mm.map((v) => Math.round(v)).join(" × ")} mm</span></span></Row>
            <Pick name="Material" value={wish.material} options={setup.materials.includes(wish.material) ? setup.materials : [wish.material, ...setup.materials]} onPick={(material) => change({ material })} />
            <Row name="Copies"><Amount name="Copies" value={wish.copies} low={1} high={200} onSet={(copies) => change({ copies })} /></Row>
          </div>
          <details className="group">
            <summary className="flex cursor-pointer list-none items-center gap-1 text-ink-3 hover:text-ink"><ChevronDown size={12} className="-rotate-90 group-open:rotate-0" />More</summary>
            <div className="mt-2.5 flex flex-col gap-2">
              {!how.optimized && <Pick name="Density" value={how.infill} options={[["", `${setup.infill_percent}%`], ...[5, 10, 15, 25, 40, 60, 100].filter((n) => n !== setup.infill_percent).map((n): [string, string] => [String(n), `${n}%`])]} onPick={(infill) => set({ infill })} />}
              <Pick name="Plate" value={setup.plate} options={setup.plates} onPick={(plate) => change({ plate })} />
              <Pick name="Brim" value={how.brim} options={[["auto", "Auto"], ["on", "On"], ["off", "Off"]]} onPick={(brim) => set({ brim })} />
              <Row name="Smooth top"><input type="checkbox" checked={how.smooth} onChange={(e) => set({ smooth: e.target.checked })} className="size-4 justify-self-start" /></Row>
            </div>
          </details>
        </fieldset>}

        {step === "Loads" && loads && <fieldset disabled={solving || running} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-3">
          {found ? <Found found={found} safety={loads.safety} film={film} onFilm={setFilm} /> : <Clicked loads={loads} as={as} onAs={setAs} onChange={(more) => void load(more)} />}
        </fieldset>}

        {step === "Print" && done && <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-3">
          <div><p className="text-2xl font-semibold tabular-nums tracking-tight text-ink">{time(done.seconds)}</p>
            <p className="mt-0.5 tabular-nums text-ink-3">{done.grams.toFixed(1)} g · {done.meters} m · {done.layers} layers</p></div>
          <dl className="grid grid-cols-[76px_1fr] gap-x-2 gap-y-1.5"><dt className="text-ink-3">Printer</dt><dd className="text-ink">{setup?.printer}</dd><dt className="text-ink-3">Material</dt><dd className="text-ink">{wish.material}</dd><dt className="text-ink-3">Plate</dt><dd className="text-ink">{setup?.plate}</dd></dl>
          {done.warnings.map((w) => <p key={w} className="text-warn">{w}</p>)}
        </div>}

        <div ref={foot} className="mt-auto flex shrink-0 flex-col gap-2.5 border-t border-line p-3 empty:hidden" aria-live="polite">
          {step === "Setup" && setup && !wrong && (!setup.fits ? <p className="font-medium text-fail">{setup.why_not}</p> : how.supports === "none" && setup.overhang_mm2 >= 1 && <p className="text-warn">{Math.round(setup.overhang_mm2).toLocaleString("en")} mm² hang over without support.</p>)}
          {wrong && <p role="alert" className="font-medium text-fail">{wrong}</p>}
          {step === "Printer" && !wrong && (machine ? <><Machine key={wish.printer} {...machine} /><button type="button" onClick={() => setChoosing(false)} className={main}>Next</button></>
            : busy && <p className="flex items-center gap-1.5 text-ink-3"><Loader2 size={13} className="animate-spin" />Loading</p>)}
          {(step === "Setup" || found && step === "Loads") && setup && <button type="button" disabled={busy || running || !setup.fits || !!error} onClick={() => void (how.optimized && step === "Setup" ? go("Loads") : slice())} className={main}>{running ? <><Loader2 size={13} className="animate-spin" />Slicing</> : busy ? <Loader2 size={13} className="animate-spin" /> : how.optimized && step === "Setup" ? "Next" : "Slice"}</button>}
          {step === "Loads" && (found ? <button type="button" disabled={running} onClick={() => { setStudy(null); setJob(null); }} className={second}>Change loads</button>
            : solving ? <><div role="progressbar" aria-label="Stress analysis" aria-valuenow={Math.round(100 * (study.share ?? 0))} className="h-1.5 overflow-hidden rounded-full bg-surface-3"><div className="h-full rounded-full bg-copper transition-[width]" style={{ width: `${100 * (study.share ?? 0)}%` }} /></div><p className="text-ink-3">{study.stage}</p></>
            : as === "held" && !loads?.forces.length ? <button type="button" disabled={!loads?.held.length} onClick={() => setAs("force")} className={main}>Next</button>
            : <button type="button" disabled={!loads?.held.length || !loads.forces.length} onClick={() => void optimize()} className={main}>Optimize infill</button>)}
          {step === "Print" && setup && <>{machine && <Machine key={wish.printer} {...machine} start={{ plate: setup.plate, go: () => post(`${at}/send`) }} />}
            <a href={`${RUNS_URL}${at}/print.gcode`} download className={second}><Download size={13} />Save G-code</a></>}
        </div>
      </aside>
    </div>
  );
}

/** A whole number that counts once it is typed: on Enter, on leaving, or after a moment. */
function Amount({ name, value, low, high, onSet }: { name: string; value: number; low: number; high: number; onSet: (value: number) => void }) {
  const [typed, setTyped] = useState<string | null>(null);
  const take = (text: string) => { setTyped(null); const n = Math.min(high, Math.max(low, Math.round(Number(text)) || value)); if (n !== value) onSet(n); };
  const newest = useRef(take);
  useEffect(() => { newest.current = take; });
  useEffect(() => { if (typed === null) return; const id = window.setTimeout(() => newest.current(typed), 900); return () => window.clearTimeout(id); }, [typed]);
  return <input type="number" aria-label={name} min={low} max={high} value={typed ?? value} className={field + " tabular-nums"} onChange={(e) => setTyped(e.target.value)}
    onBlur={() => { if (typed !== null) take(typed); }} onKeyDown={(e) => { if (e.key === "Enter" && typed !== null) take(typed); }} />;
}
