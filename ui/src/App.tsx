import { useEffect, useState } from "react";
import { DOCK } from "@/lib/recording";
import { BrandMark } from "@/components/BrandMark";
import { CamerasPage } from "@/components/studio/Cameras";
import { Bench, Crew, Maker } from "@/components/studio/Bench";
import { Chat, type Tab } from "@/components/studio/Chat";
import { Composer } from "@/components/studio/Composer";
import { HOME, Learn, type Pupil } from "@/components/studio/Learn";
import type { Worker } from "@/components/studio/Models";
import { MotionPage } from "@/components/studio/Motion";
import { RunStatus } from "@/components/studio/Status";
import { Stage } from "@/components/studio/Stage";
import { atWork, Bot, ORDER, STAGE } from "@/components/studio/stages";
import { Team } from "@/components/studio/Team";
import { UsagePage } from "@/components/studio/Usage";
import { busy, checkState, coming, goalNote, installing, newer, RUNS_URL, TOOLBOX_URL, update, updateTools, useAgents, useModels, usePoll, useKept, useSaved, type Detail, type Kit, type Model, type Run } from "@/lib/api";
import { Camera, ChartColumn, ChevronDown, Download, Loader2, PanelLeft, PersonWalking, Search, Settings, SquarePen, Undo } from "@/lib/keyline";

const BAR: Record<string, string> = { passed: "bg-pass", failed: "bg-fail", needs_physical_test: "bg-warn" };
const toggle = "flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-ink-3 hover:bg-surface-2 hover:text-ink aria-pressed:text-ink";
const corner = "flex size-8 shrink-0 items-center justify-center rounded-lg text-ink-3 hover:bg-surface-2 hover:text-ink aria-pressed:bg-surface-2 aria-pressed:text-ink";

/** Only there when the app or one of its tools has a newer version. The app comes first: it brings its tools along. */
function UpdateIcon({ tools }: { tools: Kit[] }) {
  const [app, setApp] = useState<Awaited<ReturnType<typeof update>>>(null), [going, setGoing] = useState(false);
  useEffect(() => { void update().then(setApp).catch(() => {}); }, []);
  const names = newer(tools);
  useEffect(() => { if (!names) setGoing(false); }, [names]);
  if (app) return <a href={app.url} target="_blank" rel="noreferrer" aria-label={`Get version ${app.version}`} title={`Get version ${app.version}`} className={corner + " text-copper"}><Download size={16} /></a>;
  return names && <button type="button" disabled={going} aria-label={going ? `Updating ${names}` : `Update ${names}`} title={going ? `Updating ${names}. Waits for runs to finish.` : `Update ${names}`} className={corner + " text-copper"}
    onClick={() => { setGoing(true); void updateTools().catch(() => setGoing(false)); }}>{going ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}</button>;
}

function NewGoal({ worker, waiting, progress, onStarted }: { worker: Worker; waiting: boolean; progress: string; onStarted: (run: Run) => void }) {
  return (
    <main className="flex min-h-0 min-w-0 flex-1 flex-col items-center justify-center overflow-y-auto bg-[radial-gradient(60%_50%_at_50%_30%,#19191d,transparent)] p-6">
      <div className="w-full max-w-2xl">
        <h1 className="mb-6 text-center text-[34px] font-semibold leading-tight tracking-tight">What are we building?</h1>
        <Composer worker={worker} onStarted={onStarted} />
        <div className="mt-12"><Team key={String(waiting)} scene="story" size={52} /></div>
        <ol className="mt-2 grid grid-cols-4">
          {ORDER.map((stage) => <li key={stage} className="flex flex-col items-center text-center">
            <p className="text-[13px] font-medium">{STAGE[stage].label}</p>
            <p className="mt-0.5 max-w-32 text-xs leading-snug text-ink-3">{STAGE[stage].does}</p>
          </li>)}
        </ol>
        <p className="mt-6 flex items-center justify-center gap-2 text-xs text-ink-3">{progress ? <><Loader2 size={13} className="animate-spin" />{progress}</> : <><Undo size={13} />Failures go back to their source and rerun until they pass.</>}</p>
      </div>
    </main>
  );
}

export default function App() {
  const [list, offline] = usePoll<{ runs: Run[] }>(RUNS_URL, 2500, "");
  const runs = list?.runs ?? [];
  // The open run. "": composing a new goal, which is where every start leads. "motion", "cameras" and "usage" are pages of their own.
  const [page, setSelected] = useState(""), moving = page === "motion", filming = page === "cameras", counting = page === "usage", current = moving || filming || counting ? "" : page;
  const activeBusy = runs.some((r) => r.id === current && busy(r.status));
  const [run] = usePoll<Detail>(current ? `${RUNS_URL}/${current}` : null, activeBusy ? 700 : 2000, current || null);
  // Without a goal on screen Learn has a talk of its own.
  const [asked, setAsked] = useState(false), [home] = usePoll<Pupil>(current ? null : `${RUNS_URL}/${HOME}`, asked ? 700 : 2000);
  useEffect(() => setAsked(home?.lessons.at(-1)?.status === "running"), [home]);
  const pupil: Pupil = (current && run) || home || { id: HOME, thread: HOME, status: "answered", lessons: [] }, beside = current ? "" : page;
  const [tab, setTab] = useState<Tab>("Overview");
  const [sidebar, setSidebar] = useState(() => window.innerWidth >= 900);
  const [runList, setRunList] = useState(false), [learning, setLearning] = useState(false);
  const [dock, setDock] = useState(0);
  useEffect(() => {
    const seen = (e: Event) => setDock((e as CustomEvent<number>).detail);
    addEventListener(DOCK, seen);
    return () => removeEventListener(DOCK, seen);
  }, []);
  // The model and its data get the whole page: beside them the conversation is one bar until it is opened. Remembered for each of the two.
  const [search, setSearch] = useState("");

  const [welcomed, setWelcomed] = useSaved("ov-welcomed");
  const [saved, setAgent] = useSaved("ov-agent");
  const [savedModel, setModel] = useSaved("ov-model");
  const [levels, setLevels] = useKept<Record<string, string>>("ov-levels", {});
  const [kinds, setKinds] = useKept<Record<string, string[]>>("ov-modes", {});
  const [stars, setStars] = useKept<string[]>("ov-stars", []);
  const [setup, setSetup] = useState(false);
  const [entered, setEntered] = useState(false);
  const asking = setup || !entered;
  const known = useAgents(asking || !!run?.signed_out)[0];
  const [pace, setPace] = useState(1000);
  const tools = usePoll<{ tools: Kit[] }>(TOOLBOX_URL, pace)[0]?.tools ?? [];
  const next = !tools.length || tools.some(coming) ? 1000 : 20_000;
  useEffect(() => setPace(next), [next]);
  const progress = installing(tools);
  const usable = known?.filter((a) => a.state === "ready") ?? [];
  const agent = usable.find((a) => a.id === saved)?.id ?? usable[0]?.id ?? "claude";
  const models = useModels(known);
  const own = models.filter((m) => m.agent === agent);
  const found = own.find((m) => m.id === savedModel) ?? own.find((m) => m.default);
  // Until the agent has listed its models, the last one it worked with.
  const [last, setLast] = useKept<Model | null>("ov-last-model", null), model = found ?? (last?.agent === agent ? last : undefined);
  useEffect(() => { if (found) setLast(found); }, [found?.agent, found?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const key = `${agent}|${model?.id}`, modes = model?.modes ?? [], on = modes.filter((m) => kinds[key]?.includes(m)), ultra = on.includes("ultracode");
  const worker: Worker = {
    agent, model: model?.id ?? (agent === saved ? savedModel : ""), models, agents: known ?? [],
    by: model ?? { label: "Finding models" }, choose: (a, m) => { setAgent(a); setModel(m); },
    // The level belongs to the model: each one remembers its own.
    // Ultracode runs at one level only, so picking another one ends it.
    efforts: model?.efforts ?? [], effort: ultra ? "xhigh" : model ? model.efforts.find((e) => e === levels[key]) ?? model.effort : "",
    think: (e) => { setLevels({ ...levels, [key]: e }); if (ultra) setKinds({ ...kinds, [key]: on.filter((m) => m !== "ultracode") }); },
    modes, on, toggle: (mode) => setKinds({ ...kinds, [key]: on.includes(mode) ? on.filter((m) => m !== mode) : [...on, mode] }),
    stars, star: (key) => setStars(stars.includes(key) ? stars.filter((k) => k !== key) : [...stars, key]),
  };
  // After the first start the opening screen moves on by itself, once there was time to see what was found.
  const greeted = !!usable.length && !!welcomed;
  useEffect(() => {
    if (!greeted || entered) return;
    const timer = window.setTimeout(() => setEntered(true), 2600);
    return () => window.clearTimeout(timer);
  }, [greeted, entered]);

  // One sidebar entry per goal, described by its newest run, or by one still at work.
  const newest = [...runs].reverse();
  const threads = [...new Map([...newest, ...newest.filter((r) => busy(r.status))].map((r) => [r.thread, r])).values()]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .filter((r) => (r.title + " " + r.goal).toLowerCase().includes(search.toLowerCase()));
  const open = (target: Run, view?: Tab) => { setSelected(target.id); if (view) setTab(view); };
  const started = (target: Run) => open(target, "Overview");

  return (
    <div className="ov-shell flex overflow-clip bg-ground text-ink">
      {sidebar && <aside className="flex w-60 shrink-0 flex-col border-r border-line bg-surface-0">
        <div className="flex h-12 shrink-0 items-center gap-2 px-3"><BrandMark className="size-6" /><span className="text-sm font-semibold tracking-tight">OpenVertical</span></div>
        <div className="shrink-0 space-y-1 px-2 pb-2">
          <button type="button" onClick={() => setSelected("")} className={"flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] font-medium hover:bg-surface-2 " + (page ? "" : "bg-surface-2")}><SquarePen size={15} />New goal</button>
          <button type="button" onClick={() => setSelected("motion")} className={"flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] font-medium hover:bg-surface-2 " + (moving ? "bg-surface-2" : "")}><PersonWalking size={15} />Motion</button>
          <button type="button" onClick={() => setSelected("cameras")} className={"flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] font-medium hover:bg-surface-2 " + (filming ? "bg-surface-2" : "")}><Camera size={15} />Cameras</button>
          <label className="flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-ink-3 focus-within:bg-surface-2"><Search size={15} />
            <input aria-label="Search goals" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search" className="w-full bg-transparent text-[13px] text-ink placeholder:text-ink-3 focus:outline-none" /></label>
        </div>
        <nav aria-label="Goals" className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-2">
          {threads.map((item) => {
            const group = newest.filter((r) => r.thread === item.thread);
            const note = goalNote(group);
            const goalAgents = [...new Set(group.map((r) => r.agent).filter(Boolean))].slice(0, 4);
            const sub = note.doing || note.count;
            return <button key={item.thread} type="button" aria-current={!!current && item.thread === run?.thread} onClick={() => open(item)}
              className={"block w-full rounded-lg px-2.5 py-2 text-left " + (current && item.thread === run?.thread ? "bg-surface-3" : "hover:bg-surface-2")}>
              <span className="flex items-center gap-2"><span title={item.title || item.goal} className="min-w-0 flex-1 truncate text-[13px] leading-snug">{item.title || item.goal}</span><RunStatus run={item} /></span>
              <span className="mt-1 flex items-center gap-2">
                <span title={sub} className="min-w-0 flex-1 truncate text-[11.5px] text-ink-3">{sub}</span>
                {!!goalAgents.length && <Crew ids={goalAgents} compact />}
              </span>
            </button>;
          })}
        </nav>
        <div className="flex h-[52px] shrink-0 items-center border-t border-line pl-3.5 pr-2 text-xs">
          {!usable.length && <><span className={"mr-2.5 size-2 rounded-full " + (known ? "bg-fail" : "bg-line-strong")} />{known ? "No agent signed in" : "Looking for agents"}</>}
          <span className="ml-auto" /><UpdateIcon tools={tools} />
          <button type="button" aria-label="Usage" title="Usage" aria-pressed={counting} onClick={() => setSelected("usage")} className={corner}><ChartColumn size={16} /></button>
          <button type="button" aria-label="Settings" title="Settings" onClick={() => setSetup(true)} className={corner}><Settings size={16} /></button>
        </div>
      </aside>}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="relative flex h-12 shrink-0 items-center gap-2 border-b border-line px-3">
          <button type="button" aria-label="Goal list" aria-pressed={sidebar} onClick={() => setSidebar(!sidebar)} className={toggle}><PanelLeft size={16} /></button>
          {!!current && run && <span className="min-w-0 truncate text-[13px] font-medium">{run.title || run.goal}</span>}
          <span className="ml-auto flex shrink-0 items-center gap-1.5 text-xs">
            {offline && <span className="text-warn">Service not responding</span>}
            {!!current && !!run?.cost_usd && <span className="px-1 font-mono text-ink-3" title="Estimated cost at API prices">${run.cost_usd.toFixed(2)}</span>}
            {!!current && run && <><button type="button" aria-haspopup="true" aria-expanded={runList} onClick={() => setRunList(!runList)} className={toggle}>Run {run.runs.find((r) => r.id === run.id)?.number} of {run.runs.length}<ChevronDown size={13} /></button></>}
          </span>
          {runList && !!current && run && <><button type="button" aria-label="Close" tabIndex={-1} onClick={() => setRunList(false)} className="fixed inset-0 z-40 cursor-default" />
            <ul aria-label="Runs" onKeyDown={(e) => { if (e.key === "Escape") setRunList(false); }} className="ov-slide absolute right-3 top-11 z-50 max-h-[70vh] w-64 space-y-1.5 overflow-y-auto rounded-2xl border border-line-strong bg-surface-0 p-2 shadow-[0_24px_64px_rgba(0,0,0,0.72)]">
              {[...run.runs].reverse().map((item) => <li key={item.id}><button type="button" aria-current={item.id === run.id} onClick={() => { open(item); setRunList(false); }}
                className={"block w-full rounded-xl border p-2.5 text-left text-xs " + (item.id === run.id ? "border-line-strong bg-surface-2" : "border-line hover:bg-surface-1")}>
                <span className="flex justify-between"><b className="min-w-0 truncate font-medium">Run {item.number}{item.concept && ` · ${item.concept.name}`}</b>
                  <Bot {...atWork(item)} size={24} /></span>
                <span className="mt-2.5 flex h-1.5 gap-px overflow-hidden rounded-full bg-surface-3">
                  {item.checks.map((c, i) => <span key={i} className={"flex-1 " + BAR[checkState(c)]} />)}
                </span>
                <span className="mt-2 flex items-center justify-between"><RunStatus run={item} /><span title={item.by.label}><Maker by={item.by} agent={item.agent} className="size-3.5" /></span></span>
              </button></li>)}
            </ul></>}
        </header>

        <div className="relative flex min-h-0 flex-1">
          {!!beside && <section aria-label="Agent" className="flex min-h-0 w-[clamp(248px,17vw,272px)] shrink-0 flex-col justify-end border-r border-line p-3 pt-0">
            <Composer page={beside} worker={worker} onStarted={started} /></section>}
          {moving ? <MotionPage /> : filming ? <CamerasPage onRun={(id) => { setSelected(id); setTab("Viewer"); }} /> : counting ? <UsagePage /> : !current ? <NewGoal progress={progress} worker={worker} waiting={asking} onStarted={started} />
            : run ? <div className="grid min-h-0 min-w-0 flex-1 grid-cols-[clamp(248px,17vw,272px)_minmax(0,1fr)]">
              <Chat key={run.thread} run={run} worker={worker} onOpen={open} onStarted={started} />
              <Stage run={run} tab={tab} onTab={setTab} onSelect={(r) => open(r)} />
            </div> : <p className="p-6 text-xs text-ink-3">Loading</p>}

          {/* The bot is always there. It sleeps off the loop, and off the steps of a board. */}
          <Learn key={pupil.thread} run={pupil} page={beside} worker={worker} open={learning} onOpen={setLearning}
            low={!current ? 12 : tab === "Workflow" && run?.loop.length ? 160 : tab === "Viewer" || tab === "Data" ? Math.max(64, dock + 8) : 12} />
        </div>
      </div>

      {asking && <Bench offline={offline} tools={tools} progress={progress} agents={known} goals={runs.length > 0} first={!entered} onClose={() => { setSetup(false); setEntered(true); if (usable.length) setWelcomed("yes"); }} />}
    </div>
  );
}
