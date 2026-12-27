import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { useFileDrop } from "@/components/studio/Attachments";
import { Model3D } from "@/components/studio/Model3D";
import { START, type Playing } from "@/components/studio/Player";
import { Pill } from "@/components/studio/Status";
import { Bot } from "@/components/studio/stages";
import { send, usePoll } from "@/lib/api";
import { API_BASE } from "@/lib/studio";
import { Activity, ArrowLeft, Check, CircleAlert, Clock, Download, Film, Loader2, Pause, RefreshCw, X } from "@/lib/keyline";

const URL_ = `${API_BASE}/api/motions`;
interface Result { fell: boolean; held: number; seconds: number; speed: number; notes: string[]; off_mm: number; drift_mm: number; /** Nothing when the robot's model does not say what its motors give. */ motor: number | null; robot_notes?: string[]; pictures: number; every: number }
/** One film of a person, and what became of it. */
interface Item { id: string; name: string; robot: string; status: "queued" | "running" | "done" | "error" | "stopped"; step: string; share: number; error: string | null; result: Result | null; /** How many pictures with the skeleton there are so far. */ pictures: number }

interface Robot { id: string; name: string }

const STEPS = [["watch", "Read the person"], ["fit", "Fit to the robot"], ["test", "Test in physics"]] as const;
const busy = (item: Item) => item.status === "queued" || item.status === "running";
const file = (item: Item, name: string) => `${URL_}/${item.id}/files/${name}`;
const picture = (item: Item, n: number) => file(item, `seen/${String(n).padStart(4, "0")}.jpg`);
const quiet = "flex h-8 items-center gap-1.5 rounded-lg border border-line-strong px-3 text-xs font-medium text-ink-2 hover:bg-surface-3";

const RULES = [
  ["Whole body in view", "Head to feet, with room for every step."],
  ["Camera still", "On something solid, hip high, 3 to 6 m away."],
  ["One take", "5 to 30 seconds. Start and end standing still."],
  ["Clear to see", "Even light, flat floor, fitted clothes, 30 fps or more."],
];
const AVOID = [["cut", "Feet cut off"], ["shaky", "Moving camera"], ["crowd", "Other people"], ["hold", "Holding things"]];

function State({ item: { status, result } }: { item: Item }) {
  const color = (name: string) => `var(--color-${name})`;
  return status === "done" ? result?.fell ? <Pill look={{ color: color("fail"), icon: X }}>Falls</Pill> : <Pill look={{ color: color("pass"), icon: Check }}>Stays up</Pill>
    : status === "running" ? <Pill look={{ color: color("simulate"), icon: Activity }}>Working</Pill>
    : status === "queued" ? <Pill look={{ color: color("ink-3"), icon: Clock }}>Queued</Pill>
    : status === "stopped" ? <Pill look={{ color: color("ink-3"), icon: Pause }}>Stopped</Pill>
    : <Pill look={{ color: color("fail"), icon: CircleAlert }}>Error</Pill>;
}

/** Which robot does the move. Any humanoid with a model file can be added. */
function RobotPick({ robots, value, onPick, onError }: { robots: Robot[]; value: string; onPick: (id: string) => void; onError: (words: string) => void }) {
  const file = useRef<HTMLInputElement>(null), [checking, setChecking] = useState("");
  const add = async (model: File) => {
    setChecking(model.name); onError("");
    try {
      const answer = await fetch(`${API_BASE}/api/motion-robots?name=${encodeURIComponent(model.name)}`, { method: "POST", body: model }), said = await answer.json();
      if (!answer.ok) throw new Error(said.message);
      onPick(said.id);
    } catch (e) { onError(e instanceof TypeError ? "That could not be read." : (e as Error).message); }
    setChecking("");
  };
  return <>
    <select aria-label="Robot" title="The robot that does the move" disabled={!!checking} value={checking ? "" : value} onChange={(e) => (e.target.value === "+" ? file.current?.click() : onPick(e.target.value))}
      className="h-8 max-w-48 rounded-lg border border-line-strong bg-surface-1 px-2 text-xs font-medium text-ink-2 hover:bg-surface-3">
      {checking && <option value="">Checking {checking}</option>}
      {robots.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
      {!robots.some((r) => r.id === value) && <option value={value}>{value}</option>}
      <option value="+">Add your robot…</option>
    </select>
    <input ref={file} type="file" hidden accept=".zip,.xml,.urdf" onChange={(e) => { if (e.target.files?.[0]) void add(e.target.files[0]); e.target.value = ""; }} />
  </>;
}

/** The film with the skeleton that was read from it, at the moment that the robot plays. */
function Pictures({ item, result, clock }: { item: Item; result: Result; clock: React.RefObject<Playing> }) {
  const [at, setAt] = useState(0);
  useEffect(() => {
    // Loaded ahead, so that it plays without gaps.
    const ahead = Array.from({ length: result.pictures }, (_, n) => { const image = new Image(); image.src = picture(item, n); return image; });
    return () => ahead.forEach((image) => { image.src = ""; });
  }, [item.id, result.pictures]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    let frame = 0;
    const look = () => { setAt(Math.min(result.pictures - 1, Math.round((clock.current.at * result.speed) / result.every))); frame = requestAnimationFrame(look); };
    look();
    return () => cancelAnimationFrame(frame);
  }, [clock, result]);
  return <img src={picture(item, at)} alt="The film with the skeleton that was read from it" className="h-full w-full object-contain" />;
}

function Open({ item, robots, onBack, onError }: { item: Item; robots: Robot[]; onBack: () => void; onError: (words: string) => void }) {
  const clock = useRef<Playing>({ ...START, on: !matchMedia("(prefers-reduced-motion: reduce)").matches });
  const { result, status } = item, done = status === "done" && !!result, now = STEPS.findIndex(([id]) => id === item.step);
  const [sure, setSure] = useState(false);
  const tell = (what: string, more = {}) => send(`${URL_}/${item.id}/${what}`, more).catch((e: Error) => onError(e.message));
  const facts = result && [
    ["On its feet", "How long the robot stayed up", `${result.held.toFixed(1)} of ${result.seconds.toFixed(1)} s`], ["Off the plan", "How far its body was from the planned pose, on average", `${result.off_mm} mm`], ["Drift", "How far it ended from where the person stood", `${result.drift_mm} mm`], ["Hardest motor", result.motor === null ? "This robot's model does not say what its motors give" : "The highest share of what a motor can give", result.motor === null ? "unknown" : `${result.motor}%`], ["Speed", "Slower than the film when it would fall otherwise", `${result.speed}×`],
  ];
  return <main className="flex min-h-0 min-w-0 flex-1 flex-col">
    <div className="flex h-12 shrink-0 items-center gap-2 border-b border-line px-3">
      <button type="button" aria-label="All motions" title="All motions" onClick={onBack} className="rounded-lg p-1.5 text-ink-3 hover:bg-surface-2 hover:text-ink"><ArrowLeft size={16} /></button>
      <span className="min-w-0 truncate text-sm font-medium">{item.name}</span><State item={item} />
      <span className="ml-auto flex shrink-0 items-center gap-2">
        {!busy(item) && <RobotPick robots={robots} value={item.robot} onPick={(robot) => void tell("again", { robot })} onError={onError} />}
        {done && <><a href={file(item, "motion.csv")} download={`${item.name}.csv`} className={quiet} title="50 rows a second: position, turn and joint angles"><Download size={13} />Motion</a>
          <a href={file(item, "motion.glb")} download={`${item.name}.glb`} className={quiet}><Download size={13} />3D</a></>}
        {busy(item) ? <button type="button" className={quiet} onClick={() => void tell("stop")}><Pause size={13} />Stop</button>
          : <button type="button" className={quiet} onClick={() => void tell("again")}><RefreshCw size={13} />Again</button>}
        <button type="button" className={quiet + (sure ? " border-fail! text-fail!" : "")} onBlur={() => setSure(false)} title="Deletes the film and everything made from it"
          onClick={() => (sure ? void tell("delete").then(onBack) : setSure(true))}>{sure ? "Delete for good?" : "Delete"}</button>
      </span>
    </div>
    {done ? <>
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,2fr)_minmax(0,3fr)] grid-rows-[minmax(0,1fr)]">
        <div className="min-h-0 border-r border-line bg-black"><Pictures key={item.id} item={item} result={result} clock={clock} /></div>
        <Model3D key={item.id} url={file(item, "motion.glb")} clock={clock} />
      </div>
      <div className="grid shrink-0 gap-x-10 gap-y-3 border-t border-line px-5 py-4 lg:grid-cols-[auto_minmax(0,1fr)]">
        <dl className="flex flex-wrap gap-x-8 gap-y-2">{facts!.map(([name, means, value]) => <div key={name} title={means}><dt className="text-xs text-ink-3">{name}</dt><dd className="mt-0.5 font-mono text-sm tabular-nums">{value}</dd></div>)}</dl>
        <div className="flex flex-wrap gap-x-10 gap-y-3 text-xs">{([["For the next take", result.notes], ["About this robot", result.robot_notes ?? []]] as const).map(([title, notes]) => !!notes.length &&
          <div key={title} className="min-w-0 max-w-md"><p className="text-ink-3">{title}</p><ul className="mt-1 space-y-1 text-ink-2">{notes.map((n) => <li key={n}>{n}</li>)}</ul></div>)}</div>
      </div>
    </> : <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-7 p-6">
      {item.pictures > 0 ? <img src={picture(item, item.pictures - 1)} alt="" className="min-h-0 max-w-full rounded-xl object-contain" style={{ maxHeight: "55%" }} />
        : <Bot stage="simulate" size={84} mood={busy(item) ? "work motion" : status === "error" ? "oops" : "idle"} />}
      {busy(item) ? <ol className="flex gap-6">{STEPS.map(([id, label], i) => { const part = item.step === "save" || i < now ? 1 : i === now ? item.share : 0; return (
        <li key={id} className="w-40"><p className={"flex items-center gap-1.5 text-[13px] " + (i === now ? "text-ink" : "text-ink-3")}>{part === 1 && <Check size={13} className="text-pass" />}{label}</p>
          <span className="mt-2 block h-1 overflow-hidden rounded-full bg-surface-3"><span className={"block h-full rounded-full transition-[width] duration-500 " + (part === 1 ? "bg-pass" : "bg-simulate")} style={{ width: `${part * 100}%` } as CSSProperties} /></span></li>); })}</ol>
        : item.error && <p role="alert" className="max-w-md text-center text-sm text-fail">{item.error}</p>}
    </div>}
  </main>;
}

/** Films of people become motions of a robot, tested in physics. */
export function MotionPage() {
  const [pace, setPace] = useState(1000);
  const [state] = usePoll<{ ready: boolean; note: string; motions: Item[]; robots: Robot[] }>(URL_, pace);
  const [chosen, setChosen] = useState(""), [error, setError] = useState(""), [adding, setAdding] = useState(false), [robot, setRobot] = useState("unitree_g1");
  const picker = useRef<HTMLInputElement>(null), motions = state?.motions ?? [], open = motions.find((m) => m.id === chosen);
  const next = !state?.ready || motions.some(busy) ? 1000 : 4000;
  useEffect(() => setPace(next), [next]);
  const add = useCallback(async (files: Iterable<File>) => {
    setError(""); setAdding(true);
    let last = "";
    for (const film of files) {
      try {
        const answer = await fetch(`${URL_}?name=${encodeURIComponent(film.name)}&robot=${encodeURIComponent(robot)}`, { method: "POST", body: film }), said = await answer.json();
        if (!answer.ok) throw new Error(said.message);
        last = said.id;
      } catch (e) { setError(e instanceof TypeError ? "That could not be read." : (e as Error).message); }
    }
    setAdding(false);
    if (last) { setPace((p) => p - 1); setChosen(last); } // asks for the list at once
  }, [robot]);
  const over = useFileDrop(add);
  if (open) return <Open key={open.id} item={open} robots={state!.robots} onBack={() => setChosen("")} onError={setError} />;
  return <main className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-[radial-gradient(60%_50%_at_50%_20%,#19191d,transparent)] p-6">
    <div className="mx-auto max-w-4xl py-4">
      <h1 className="text-center text-[34px] font-semibold leading-tight tracking-tight">Move like you</h1>
      <p className="mt-2 text-center text-sm text-ink-3">Film a person. A robot copies the move and has to stay on its feet in physics.</p>

      <div className={"relative mt-7 flex flex-col items-center gap-3 rounded-3xl border border-line-strong bg-surface-1 px-6 py-9 " + (state?.ready ? "" : "opacity-60")}>
        {over && <div className="ov-drop absolute inset-0 rounded-3xl"><svg aria-hidden className="absolute inset-0 size-full"><rect x="1" y="1" rx="23" style={{ width: "calc(100% - 2px)", height: "calc(100% - 2px)" }} /></svg></div>}
        <Film size={26} className={"relative text-ink-2 " + (over ? "ov-drop-icon" : "")} />
        <span className="relative flex flex-wrap items-center justify-center gap-3"><RobotPick robots={state?.robots ?? []} value={robot} onPick={(id) => { setRobot(id); setPace((p) => p - 1); }} onError={setError} />
        <button type="button" disabled={!state?.ready || adding} onClick={() => picker.current?.click()} className="flex h-10 items-center gap-2 rounded-full bg-ink px-6 text-sm font-medium text-ground hover:bg-ink-2 disabled:opacity-50">
          {adding && <Loader2 size={14} className="animate-spin" />}{adding ? "Adding" : "Choose a film"}</button></span>
        <p className="relative text-xs text-ink-3">{state && !state.ready ? state.note : "Or drop it here. MP4, MOV or WebM. It stays on this computer."}</p>
        <input ref={picker} type="file" hidden multiple accept="video/*,.mkv,.mov" onChange={(e) => { if (e.target.files?.length) void add([...e.target.files]); e.target.value = ""; }} />
      </div>
      {error && <p role="alert" className="mt-3 text-center text-xs text-fail">{error}</p>}

      <section aria-label="How to film" className="mt-10 grid items-center gap-x-10 gap-y-6 md:grid-cols-[minmax(0,5fr)_minmax(0,4fr)]">
        <img src="/motion/setup.svg" alt="A camera on a tripod at hip height, 3 to 6 metres from one person who fits in the picture from head to feet" className="w-full" />
        <dl className="space-y-3.5">{RULES.map(([name, why]) => <div key={name}><dt className="flex items-center gap-2 text-[13px] font-medium"><Check size={13} className="text-pass" />{name}</dt><dd className="mt-0.5 pl-[21px] text-xs leading-relaxed text-ink-3">{why}</dd></div>)}</dl>
      </section>
      <ul aria-label="What to avoid" className="mt-7 grid grid-cols-2 gap-4 sm:grid-cols-4">{AVOID.map(([name, label]) => <li key={name} className="text-center text-xs text-ink-3"><img src={`/motion/${name}.svg`} alt="" className="mx-auto mb-1.5 w-full max-w-40" />{label}</li>)}</ul>

      {!!motions.length && <section className="mt-10"><h2 className="mb-3 text-sm font-semibold">Your motions</h2>
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">{motions.map((m) => <li key={m.id}><button type="button" onClick={() => { setError(""); setChosen(m.id); }} className="block w-full overflow-hidden rounded-xl border border-line bg-surface-1 text-left hover:border-line-strong">
          <span className="flex aspect-video items-center justify-center bg-black">{m.pictures ? <img src={picture(m, Math.floor(m.pictures / 2))} alt="" className="h-full w-full object-cover" /> : <Film size={20} className="text-ink-4" />}</span>
          <span className="flex items-center justify-between gap-2 p-2.5"><span className="min-w-0 truncate text-[13px]">{m.name}</span><State item={m} /></span></button></li>)}</ul></section>}
    </div>
  </main>;
}
