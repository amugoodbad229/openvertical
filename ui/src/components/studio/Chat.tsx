import { useEffect, useRef, useState } from "react";
import { Prose } from "@/components/studio/Prose";
import { Maker } from "@/components/studio/Bench";
import { LEVEL, type Worker } from "@/components/studio/Models";
import { Sent } from "@/components/studio/Attachments";
import { RunStatus } from "@/components/studio/Status";
import { Assumptions, Composer } from "@/components/studio/Composer";
import { atWork, Bot, isStage, STAGE } from "@/components/studio/stages";
import { login, post, runNote, type By, type Detail, type Entry, type Run } from "@/lib/api";


export type Tab = "Overview" | "Workflow" | "Viewer" | "Data" | "Checks" | "Files" | "Report";
const button = "rounded-lg border border-line-strong px-2.5 py-1 text-xs text-ink-2 hover:bg-surface-3";
const strong = "rounded-lg bg-ink px-3 py-1 text-xs font-medium text-ground hover:bg-ink-2";

/** Codex records the whole shell call; people want the command inside it. */
const command = (text: string) => text.replace(/^"?[^"\n]*?\b(?:pwsh|powershell|bash|sh|cmd)(?:\.exe)?"?\s+(?:-\w+\s+)*?(?:-Command|-l?c|\/c)\s+(["']?)([\s\S]*?)\1?$/i, "$2");

interface Turn { stage: string; turn?: number; by?: By; parts: ({ say: string } | { steps: Entry[] })[] }
/** One block per agent turn. Consecutive tool calls fold into one line; what the agent says stays readable. */
function turns(entries: Entry[]) {
  const result: Turn[] = [];
  for (const entry of entries) {
    let turn = result[result.length - 1];
    if (!turn || turn.stage !== entry.stage || turn.turn !== entry.turn) result.push(turn = { stage: entry.stage, turn: entry.turn, by: entry.by, parts: [] });
    const last = turn.parts[turn.parts.length - 1];
    if (!entry.tool) turn.parts.push({ say: entry.text });
    else if (last && "steps" in last) last.steps.push(entry);
    else turn.parts.push({ steps: [entry] });
  }
  return result;
}

/** The worker of a run, doing what it does right now. */
function AtWork({ run, size }: { run: Detail["runs"][number]; size: number }) {
  const { stage, mood, what } = atWork(run);
  return <span role="status" aria-label={what} title={what} className="flex shrink-0"><Bot stage={stage} size={size} mood={mood} /></span>;
}

/** What the agent set out to do, folded: the estimate, what it assumed, and the skills it opened. */
function Plan({ run }: { run: Detail }) {
  const skills = [...new Set(Object.values(run.skills ?? {}).flat())].map((name) => name.replace(/[-_]/g, " ")).sort(), count = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : "s"}`;
  return <details className="min-w-0 text-ink-3 open:w-full">
    <summary className="cursor-pointer hover:text-ink-2">Plan: {count(run.steps.length, "step")}{!!skills.length && `, ${count(skills.length, "skill")}`}</summary>
    <div className="ml-1.5 mt-1.5 space-y-2 border-l border-line pl-3">
      {run.estimate && <p className="text-ink-2">{run.estimate}</p>}
      <Assumptions run={run} />
      {!!skills.length && <div><p className="font-medium text-ink">Skills</p><p>{skills.join(", ")}</p></div>}
    </div>
  </details>;
}

function RunCard({ run, detail, worker, selected, onOpen }: { detail: Detail; run: Detail["runs"][number]; worker: Worker; selected: boolean; onOpen: (run: Run, tab: Tab) => void }) {
  const [note, setNote] = useState("");
  const own = worker.agents.find((a) => a.id === run.agent)?.label ?? "the agent";
  // Another model can carry on: the one picked below, or after an error one from another agent.
  const other = worker.models.find((m) => m.agent === worker.agent && m.id === worker.model && (m.agent !== run.agent || m.id !== run.model || (run.effort ?? m.effort) !== worker.effort))
    ?? worker.models.find((m) => run.status === "error" && m.default && m.agent !== run.agent);
  const mine = other?.agent === worker.agent && other.id === worker.model;
  const go = (path: string, body = {}) => void post(`/${run.id}/${path}`, body).then(() => setNote("")).catch((e: Error) => setNote(e.message));
  const stuck = run.status === "error" || run.status === "stopped" || (run.status === "failed" && !!run.loop.length);
  const hasActions = run.signed_out || stuck || !selected;
  const noteText = runNote(run);
  return (
    <div className={"space-y-2 rounded-xl border bg-surface-1 p-2.5 text-xs " + (selected ? "border-line-strong" : "border-line")}>
      <div className="flex items-center gap-2.5 has-[details[open]]:items-start">
        <AtWork run={run} size={34} />
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <span className="min-w-0 truncate text-[12.5px] font-semibold" title={run.concept?.name}>Run {run.number}{run.concept && ` · ${run.concept.name}`}</span>
            <RunStatus run={run} />
          </div>
          <p className="truncate text-ink-4"><Maker by={run.by} agent={run.agent} className="inline size-3.5 align-[-2px]" /> {run.by.label}{run.effort && `, ${LEVEL[run.effort]?.label.toLowerCase()}`}</p>
          <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
            {selected && !!detail.steps.length && <Plan run={detail} />}
            {!!noteText && <button type="button" disabled={!run.checks.length} className="rounded-[7px] text-left text-ink-3 enabled:hover:text-ink" onClick={() => onOpen(run, "Checks")}>{noteText}</button>}
          </div>
        </div>
      </div>
      {run.exhausted && <p className="text-warn">Still failing after {run.fixes} fixes. Keep going, or change the goal.</p>}
      {run.infeasible && <div className="rounded-lg bg-surface-2 p-2"><p className="mb-1 font-medium text-warn">The agent found no feasible design</p>
        <Prose text={run.infeasible} run={run.id} className="max-h-48 overflow-y-auto text-xs" /></div>}
      {run.error && <p className={"break-words " + (run.resumes_at ? "text-warn" : "text-fail")}>{run.error}</p>}
      {note && <p role="status" className="text-ink-3">{note}</p>}
      {hasActions && <div className="flex flex-wrap items-center gap-1.5">
        {run.signed_out && <button type="button" className={strong} onClick={() => void login(run.agent)
          .then((r) => setNote(r.opened ? "Finish signing in in the new window, then continue." : "Sign in from a terminal, then continue.")).catch((e: Error) => setNote(e.message))}>Sign in to {own}</button>}
        {stuck && <button type="button" className={run.signed_out ? button : strong} onClick={() => go("resume")}>{run.status === "failed" ? "Keep going" : run.resumes_at ? "Continue now" : "Continue"}</button>}
        {!!run.resumes_at && <button type="button" className={button} onClick={() => go("stop")}>Stop</button>}
        {stuck && other && <button type="button" className={button} onClick={() => { worker.choose(other.agent, other.id); go("resume", { agent: other.agent, model: other.id, effort: mine ? worker.effort : other.effort, modes: worker.on }); }}>Continue with {other.label}{mine && worker.effort && `, ${LEVEL[worker.effort].label.toLowerCase()} reasoning`}</button>}
        {!selected && <button type="button" className={button} onClick={() => onOpen(run, "Overview")}>Open run {run.number}</button>}
      </div>}
    </div>
  );
}

/** What the agent has to know first. Whatever is left open, it decides itself. */
export function Chat({ run, worker, onOpen, onStarted }: {
  run: Detail;
  worker: Worker;
  onOpen: (run: Run, tab: Tab) => void;
  onStarted: (run: Run) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);

  // Follow new output only while the reader is already at the bottom.
  useEffect(() => { if (pinned.current) scroller.current?.scrollTo({ top: scroller.current.scrollHeight }); });

  return (
    <section aria-label="Agent" className="flex min-h-0 flex-col border-r border-line">
      <div ref={scroller} className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3"
        onScroll={(e) => { const el = e.currentTarget; pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>
        {run.runs.map((item, i) => (
          <div key={item.id} className="space-y-3">
            {!(item.concept && run.runs[i - 1]?.concept && run.runs[i - 1].message === item.message) && <><Sent run={item} />
              <p className="whitespace-pre-wrap break-words rounded-xl bg-surface-3 px-3 py-2 text-[13px] leading-relaxed">{item.message}</p></>}
            {!item.answer && turns(item.activity).map((turn, i) => <div key={i} className="space-y-2">
              <p className="flex items-center gap-1.5 text-xs font-medium">
                {isStage(turn.stage) && <Bot stage={turn.stage} size={18} mood="idle" />}
                <span className="capitalize" style={isStage(turn.stage) ? { color: STAGE[turn.stage].color } : undefined}>{isStage(turn.stage) ? STAGE[turn.stage].label : turn.stage}</span>
                {turn.by && <span className="flex items-center gap-1.5 font-normal text-ink-4"><Maker by={turn.by} agent={item.agent} className="size-3" />{turn.by.label}</span>}
              </p>
              {turn.parts.map((part, j) => "say" in part
                ? <Prose key={j} text={part.say} run={item.id} className="text-[13px]" />
                : <details key={j} className="text-xs text-ink-4">
                  <summary className="flex cursor-pointer items-center gap-1.5 truncate hover:text-ink-2">
                    {isStage(turn.stage) && <span className="shrink-0"><Bot stage={turn.stage} size={14} mood="idle" /></span>}
                    <span className="truncate">{part.steps.length === 1 ? command(part.steps[0].text) || part.steps[0].tool : `${part.steps.length} steps`}{part.steps.some((s) => s.parallel) && ", in parallel"}</span>
                  </summary>
                  <ul className="mt-1 space-y-1 border-l border-line pl-3">
                    {part.steps.map((s, k) => <li key={k} className="break-words"><span className="text-ink-2">{s.tool}</span> {command(s.text)}</li>)}
                  </ul>
                </details>)}
            </div>)}
            {item.answer ? <Prose text={item.answer} run={item.id} className="text-[13px]" />
              // What it waits for is asked in the message box.
              : !(item.status === "waiting" && item.id === run.id) && <RunCard run={item} detail={run} worker={worker} selected={item.id === run.id} onOpen={onOpen} />}
          </div>
        ))}
      </div>
      <div className="shrink-0 px-3 pb-3">
        <Composer waiting={run.status === "waiting" ? run : undefined} latest={run.concept ? run : run.runs[run.runs.length - 1]} worker={worker}
          onStarted={(started) => { pinned.current = true; onStarted(started); }} />
      </div>
    </section>
  );
}
