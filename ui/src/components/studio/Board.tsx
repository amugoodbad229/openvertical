import { useEffect, useRef, useState, type ReactNode } from "react";
import { Model3D } from "@/components/studio/Model3D";
import { Check, CircleAlert, Pause, Play } from "@/lib/keyline";
import { busy, num, str, type Detail } from "@/lib/api";

const STEPS = ["Prompt", "Schematic", "Layout", "3D", "Review", "Assembly", "Change"] as const;
type Step = (typeof STEPS)[number];
const STAY = 5000;

interface Finding { severity?: string; description?: string; items?: { description?: string }[] }
type Findings = Record<"schematic" | "board", Finding[] | null | undefined>;

function Drawing({ src, paper }: { src: string; paper?: boolean }) {
  return <div className="flex h-full items-center justify-center p-6"><img src={src} alt="" className={"max-h-full w-full max-w-4xl rounded-xl object-contain " + (paper ? "bg-[#f4f1ea] p-6" : "bg-surface-0 p-3")} /></div>;
}

function Review({ url }: { url: string }) {
  const [found, setFound] = useState<Findings | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch(url, { signal: controller.signal }).then((r) => r.json()).then((d: Findings) => setFound(d)).catch(() => {});
    return () => controller.abort();
  }, [url]);
  if (!found) return null;
  return (
    <div className="mx-auto grid h-full max-w-3xl content-center gap-4 overflow-y-auto p-6 sm:grid-cols-2">
      {(["schematic", "board"] as const).map((part) => {
        const rows = found[part], errors = rows?.filter((r) => r.severity !== "warning").length ?? 0;
        return <section key={part} className="rounded-xl border border-line bg-surface-0 p-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold">{part === "schematic" ? "Electrical rules" : "Design rules"}
            {rows && <span className={"ml-auto grid size-6 place-items-center rounded-full " + (errors ? "bg-fail/15 text-fail" : "bg-pass/15 text-pass")}>{errors ? <CircleAlert size={14} /> : <Check size={14} />}</span>}</h3>
          <p className="mt-1 text-xs text-ink-3">{!rows ? "Not checked yet" : errors ? `${errors} to fix` : rows.length ? `No errors, ${rows.length} to look at` : "Nothing found"}</p>
          {!!rows?.length && <ul className="mt-3 max-h-60 space-y-2 overflow-y-auto text-xs">{rows.slice(0, 40).map((r, i) => <li key={i} className="flex gap-2">
            <span className={"mt-1.5 size-1.5 shrink-0 rounded-full " + (r.severity === "warning" ? "bg-warn" : "bg-fail")} />
            <span>{r.description}<span className="block text-ink-4">{r.items?.map((x) => x.description).filter(Boolean).slice(0, 2).join(", ")}</span></span></li>)}</ul>}
        </section>;
      })}
    </div>
  );
}

/** What went back to the design and what was changed because of it. */
function Changes({ run }: { run: Detail }) {
  const rounds = run.loop.filter((a) => a.stage === "design" && a.attempt > 1).map((a) => ({
    n: a.attempt, changed: Object.entries(a.changed ?? {}),
    why: run.loop.slice(0, run.loop.indexOf(a)).findLast((b) => b.sent_to?.design)?.sent_to?.design ?? [],
  }));
  return (
    <div className="mx-auto flex h-full max-w-xl flex-col justify-center gap-3 overflow-y-auto p-6">
      {rounds.map((r) => <section key={r.n} className="rounded-xl border border-line bg-surface-0 p-4 text-xs">
        {r.why.map((w, i) => <p key={i} className="flex justify-between gap-3"><span>{str(w.name)}</span><span className="shrink-0 font-mono text-fail">{num(w.measured)} {w.unit} <span className="text-ink-4">{str(w.limit)}</span></span></p>)}
        {r.changed.map(([name, [from, to]]) => <p key={name} className="mt-1.5 flex justify-between gap-3 text-ink-3"><span>{name}</span><span className="shrink-0 font-mono">{num(from)} → <span className="text-ink">{num(to)}</span></span></p>)}
      </section>)}
      <p className="text-center text-xs text-ink-3">{rounds.length ? "Want something different? " : "Nothing had to be changed. "}Write it in the chat, and the board is designed again from there.</p>
    </div>
  );
}

/** The board from the first sentence to the last change, one step after the other. */
export function Board({ run, src }: { run: Detail; src: (name: string) => string }) {
  const has = (name: string) => run.files.includes(name);
  const ready: Record<Step, boolean> = {
    Prompt: true, Schematic: has("view/pcb/schematic.svg"), Layout: has("view/pcb/layout.svg"), "3D": has("pcb.glb"),
    Review: has("view/pcb/review.json"), Assembly: has("assembly.glb"), Change: !busy(run.status),
  };
  const open = STEPS.filter((s) => ready[s]), working = busy(run.status);
  const [step, setStep] = useState<Step>(ready["3D"] ? "3D" : open[open.length - 1]);
  const [on, setOn] = useState(false);
  const [back, setBack] = useState(false);
  const line = useRef<HTMLSpanElement>(null);
  // While the board is being made, the newest step comes up by itself, until someone picks one.
  const [picked, setPicked] = useState(false);
  const newest = open.filter((s) => s !== "Review").at(-1) ?? "Prompt";
  useEffect(() => { if (working && !picked) setStep(newest); }, [newest, working, picked]);
  const list = open.join();
  useEffect(() => {
    if (!on) return;
    const all = list.split(",") as Step[], run = line.current?.animate([{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }], { duration: STAY, fill: "forwards" });
    const timer = window.setTimeout(() => setStep(all[(all.indexOf(step) + 1) % all.length]), STAY);
    return () => { window.clearTimeout(timer); run?.cancel(); };
  }, [on, step, list]);
  const show: Record<Step, () => ReactNode> = {
    Prompt: () => <div className="flex h-full items-center justify-center p-8"><p className="max-w-2xl text-balance text-center text-xl leading-relaxed">{run.goal}</p></div>,
    Schematic: () => <Drawing paper src={src("view/pcb/schematic.svg")} />,
    Layout: () => <div className="relative h-full"><Drawing src={src(back ? "view/pcb/layout-back.svg" : "view/pcb/layout.svg")} />
      <div role="group" aria-label="Side" className="absolute bottom-3 left-1/2 flex -translate-x-1/2 gap-0.5 rounded-full border border-line bg-surface-0/90 p-1">
        {[false, true].map((side) => <button key={String(side)} type="button" aria-pressed={back === side} onClick={() => setBack(side)}
          className={"rounded-full px-3 py-1.5 text-[11px] font-medium " + (back === side ? "bg-ink text-ground" : "text-ink-3 hover:text-ink")}>{side ? "Back" : "Front"}</button>)}</div></div>,
    "3D": () => <Model3D key="pcb" url={src("pcb.glb")} />,
    Review: () => <Review url={src("view/pcb/review.json")} />,
    Assembly: () => <Model3D key="assembly" url={src("assembly.glb")} />,
    Change: () => <Changes run={run} />,
  };
  return (
    <div className="flex h-full flex-col">
      <div key={step} className="ov-appear min-h-0 flex-1">{show[step]()}</div>
      <div className="flex shrink-0 items-center gap-3 border-t border-line bg-surface-0 px-3 py-2.5">
        <button type="button" onClick={() => setOn(!on)} aria-label={on ? "Pause" : "Play the steps"} className="grid size-8 shrink-0 place-items-center rounded-full bg-ink text-ground hover:bg-ink-2">
          {on ? <Pause className="size-3.5" /> : <Play className="size-3.5 fill-current" />}</button>
        <ol className="grid flex-1 grid-cols-7 gap-2">
          {STEPS.map((s, i) => <li key={s}><button type="button" disabled={!ready[s]} aria-current={s === step} onClick={() => { setStep(s); setPicked(true); setOn(false); }}
            className={"w-full rounded-md px-1 pb-1 pt-1.5 text-left text-xs disabled:text-ink-4/50 " + (s === step ? "font-medium text-ink" : "text-ink-3 enabled:hover:text-ink")}>
            <span className="block truncate">{s}</span>
            <span className="mt-1.5 block h-[3px] overflow-hidden rounded-full bg-surface-3">
              <span ref={s === step ? line : undefined} className={"block h-full w-full origin-left rounded-full " + (s === step ? "bg-ink" : ready[s] && i < STEPS.indexOf(step) ? "bg-ink-4" : "scale-x-0")} /></span>
          </button></li>)}
        </ol>
      </div>
    </div>
  );
}
