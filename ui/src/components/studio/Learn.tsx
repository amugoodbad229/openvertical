import { useEffect, useRef, useState } from "react";
import type { Worker } from "@/components/studio/Models";
import { Prose } from "@/components/studio/Prose";
import { atWork } from "@/components/studio/stages";
import { busy, post, type Detail } from "@/lib/api";
import { AIR, HEAD, playLearn, WINDOW, type Mood } from "@/lib/bots";
import { ArrowUp, Stop, X } from "@/lib/keyline";

const round = "flex size-7 shrink-0 items-center justify-center rounded-full bg-ink text-ground hover:bg-ink-2 disabled:bg-surface-3 disabled:text-ink-4";

/** Learn's own talk, for pages without a goal. */
export const HOME = "0".repeat(32);
export type Pupil = Pick<Detail, "id" | "thread" | "status" | "lessons">;
const PAGES: Record<string, [string, string[]]> = {
  cameras: ["Ask me about the cameras, or how a robot learns from them.", ["Where do they go?", "How does it learn?", "How much to record?"]],
  motion: ["Ask me how a film becomes a robot's motion.", ["How does it work?", "Why do robots fall?", "How to film well?"]],
  usage: ["Ask me what these numbers mean.", ["What is a token?", "What costs the most?", "How to use less?"]],
  "": ["Ask me about any idea, or the physics behind it.", ["What can I build?", "How is it tested?", "Show physics"]],
};

/** What it says before anybody has asked, and what one could ask. */
const opening = (run: Pupil, page: string): [string, string[]] => run.id === HOME ? PAGES[page] : !busy(run.status)
  ? ["Ask me about this design, or the physics behind it.", ["Explain design", "Show physics", "What to change?"]]
  : [`Working on now: ${atWork(run as Detail).what}. Ask me why, or how it works.`, ["What's running?", "Why this step?", "Show physics"]];

/** An answer with a picture, a formula or a table in it, and one that ends by asking something back. */
const shows = (answer: string) => /!\[|`|^\|/m.test(answer), asks = (answer: string) => !!answer.trim().split("\n").at(-1)?.includes("?");

/** A small bot that sleeps in the corner. Asked, it puts its glasses on and takes its place at the head of a panel next to the work. The model picked in the chat answers. */
export function Learn({ run, page = "", worker, open, onOpen: setOpen, low }: { run: Pupil; page?: string; worker: Worker; open: boolean; onOpen: (open: boolean) => void; low: number }) {
  const [text, setText] = useState(""), [error, setError] = useState(""), [fresh, setFresh] = useState(false);
  const scroller = useRef<HTMLDivElement>(null), canvas = useRef<HTMLCanvasElement>(null);
  const talk = run.lessons, busyNow = talk.at(-1)?.status === "running", answered = talk.filter((l) => l.answer).length, said = useRef(answered);
  const last = talk.at(-1), told = last?.answer ?? "";
  const mood: Mood = busyNow ? "work read" : last?.status === "error" && open ? "oops" : fresh ? (shows(told) ? "work show tell" : "work tell") : !open ? "asleep" : text.trim() ? "work listen" : asks(told) ? "work ask" : "idle";
  const popH = talk.length ? 460 : 268;
  const now = useRef({ open, mood, low, popH });
  useEffect(() => { now.current = { open, mood, low, popH }; });
  useEffect(() => (canvas.current ? playLearn(canvas.current, () => now.current) : undefined), []);
  // A new answer is told for about as long as it takes to read.
  useEffect(() => {
    if (answered <= said.current) return;
    said.current = answered; setFresh(true);
    const timer = window.setTimeout(() => setFresh(false), Math.min(14000, Math.max(4000, told.length * 30)));
    return () => window.clearTimeout(timer);
  }, [answered]); // eslint-disable-line react-hooks/exhaustive-deps
  // The last lesson always has a whole view to itself, so a new question stands at the top and its answer grows below.
  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight }); }, [talk.length, open]);
  const ask = (words: string) => {
    if (busyNow || !words.trim()) return;
    setError("");
    post(`/${run.id}/teach`, { ask: words.trim(), page, agent: worker.agent, model: worker.model, effort: worker.effort, modes: worker.on }).then(() => setText("")).catch((e: Error) => setError(e.message));
  };
  const edge = 16;
  const bot = <>
    <canvas ref={canvas} aria-hidden="true" className="pointer-events-none absolute z-30 max-w-none" style={{ right: -AIR, bottom: -AIR, width: HEAD + 2 * AIR, height: HEAD + 2 * AIR }} />
    <button type="button" aria-label={open ? "Close Learn" : "Learn"} title={open ? undefined : "Learn"} aria-expanded={open} onClick={() => setOpen(!open)} className="absolute z-30 rounded-full"
      style={{ ...(open ? { bottom: edge + popH - 10 - HEAD, right: edge + WINDOW - 12 - HEAD } : { bottom: low, right: edge }), width: HEAD, height: HEAD }} />
  </>;
  const [hello, starters] = opening(run, page);
  const doing = busyNow ? "Reading the files" : fresh ? "Explaining" : mood === "work listen" ? "Listening" : mood === "work ask" ? "Your turn" : "Engineering tutor";
  return (
    <>{bot}{open && <aside aria-label="Learn" onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
      style={{ width: WINDOW, height: `min(${popH}px, calc(100% - 32px))`, right: edge, bottom: edge }}
      className="ov-slide absolute z-20 flex flex-col overflow-hidden rounded-[20px] border-[1.5px] border-line-strong bg-surface-2 shadow-[0_24px_64px_rgba(0,0,0,0.72)]">
      <header className="flex h-[66px] shrink-0 items-center border-b border-line pr-2.5" style={{ paddingLeft: HEAD + 22 }}>
        <div className="min-w-0 flex-1"><h2 className="text-[14px] font-semibold leading-tight">Learn</h2><p role="status" className={"text-[11.5px] " + (mood.startsWith("work") ? "text-copper" : "text-ink-3")}>{doing}</p></div>
        <button type="button" aria-label="Close" className="rounded-lg p-1.5 text-ink-3 hover:bg-surface-3 hover:text-ink" onClick={() => setOpen(false)}><X size={15} /></button></header>
      <div ref={scroller} className="min-h-0 flex-1 space-y-3.5 overflow-y-auto px-3.5 py-3 text-[12.5px] [container-type:size]">
        {!talk.length && <p className="text-ink-2">{hello}</p>}
        {talk.map((l, i) => <div key={i} className="space-y-3 last:min-h-[calc(100cqh-24px)]">
          <p className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-surface-3 px-3 py-2 leading-relaxed">{l.ask}</p>
          {l.answer ? <Prose text={l.answer} run={run.thread} /> : l.status === "running" ? null // its head says so
            : l.status === "stopped" ? <p className="text-ink-3">Stopped</p> : <p role="alert" className="text-fail">{l.error ?? "No answer came."}</p>}
        </div>)}
      </div>
      <form className="shrink-0 space-y-2 px-3 pb-3 pt-1.5" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <div className="flex flex-wrap gap-1.5">{starters.map((words) => <button key={words} type="button" disabled={busyNow} onClick={() => ask(words)}
          className="rounded-full border border-line bg-surface-1 px-2.5 py-1 text-[11.5px] text-ink-2 hover:bg-surface-3 disabled:opacity-40">{words}</button>)}</div>
        {error && <p role="alert" className="text-xs text-fail">{error}</p>}
        <div className="flex items-end gap-1.5 rounded-2xl border border-line-strong bg-ground p-1.5 pl-3 focus-within:border-ink-3">
          <textarea aria-label="Your question" rows={1} maxLength={8000} autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder={run.id === HOME ? "Ask about anything here..." : "Ask about this design or physics..."}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(text); } }}
            className="field-sizing-content max-h-24 min-w-0 flex-1 resize-none bg-transparent py-1 text-[12.5px] placeholder:text-ink-4 focus:outline-none" />
          {busyNow ? <button type="button" aria-label="Stop" title="Stop" className={round} onClick={() => void post(`/${run.id}/hush`)}><Stop size={14} /></button>
            : <button type="submit" aria-label="Ask" disabled={!text.trim()} className={round}><ArrowUp size={14} /></button>}
        </div>
      </form>
    </aside>}</>
  );
}
