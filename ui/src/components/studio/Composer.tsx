import { useRef, useState } from "react";
import { Tray, useAttachments, useFileDrop } from "@/components/studio/Attachments";
import { Models, type Worker } from "@/components/studio/Models";
import { busy, post, str, type Detail, type Run } from "@/lib/api";
import { ArrowUp, Check, Paperclip, Stop, Upload } from "@/lib/keyline";

const chip = "flex h-8 items-center gap-1.5 rounded-full px-2.5 text-xs text-ink-2 hover:bg-surface-3 hover:text-ink";

export const Assumptions = ({ run, assumed = run.requirements.filter((r) => r.source === "assumed") }: { run: Detail; assumed?: Detail["requirements"] }) => !!assumed.length && <div>
  <p className="font-medium text-ink">Assumptions</p>
  <ul className="ml-4 list-disc space-y-0.5 text-ink-3">{assumed.map((r, i) => <li key={i}>{str(r.text)}</li>)}</ul>
</div>;

const row = "flex w-full items-start gap-2.5 rounded-lg px-2 py-1.5 text-left hover:bg-surface-2";
const pill = "h-8 shrink-0 rounded-full px-3.5 text-xs font-medium";

/** What an agent needs to know, one question at a time, and what was answered so far. An own answer counts more than a picked one.
 *  The own answer to `""` is what to change about a plan. */
function useAnswers(run: Detail | undefined, worker: Worker, fail: (why: string) => void) {
  const [at, setAt] = useState(0), [picks, setPicks] = useState<Record<string, string>>({}), [own, setOwn] = useState<Record<string, string>>({}), [left, setLeft] = useState<string[]>([]);
  const questions = run?.questions ?? [], question = questions[at], concepts = run?.concepts.map((c) => c.name).filter((n) => !left.includes(n)) ?? [];
  const key = question?.text ?? "", none = !!run?.concepts.length && !concepts.length;
  const answer = (q: string, picked = picks) => own[q]?.trim() || picked[q] || "";
  function go(picked = picks, words = own) {
    if (!run || none) return;
    if (at + 1 < questions.length) return setAt(at + 1);
    const said = (q: string) => words[q]?.trim() || picked[q] || "";
    post(`/${run.id}/approve`, { answers: questions.map((q) => said(q.text)), change: said(""), agent: worker.agent, model: worker.model, effort: worker.effort, modes: worker.on, concepts })
      .then(() => { setAt(0); setPicks({}); setOwn({}); setLeft([]); }).catch((e: Error) => fail(e.message));
  }
  return {
    go, none, text: own[key] ?? "", write: (text: string) => setOwn({ ...own, [key]: text }),
    label: question ? (!answer(key) ? "You decide" : at + 1 < questions.length ? "Next" : "Submit") : concepts.length > 1 ? `Build ${concepts.length}` : "Approve",
    /** The upper part of the message box. */
    panel: run && <div key={at} className="max-h-80 overflow-y-auto border-b border-line px-2 pb-2 pt-3 text-[13px]">
      {question ? <>
        <p className="flex items-start justify-between gap-3 px-2 pb-2">{question.text}{questions.length > 1 && <span className="flex shrink-0 gap-2.5 text-xs leading-5 text-ink-3">
          {at > 0 && <button type="button" className="hover:text-ink" onClick={() => setAt(at - 1)}>Back</button>}<span className="font-mono">{at + 1}/{questions.length}</span></span>}</p>
        <div role="radiogroup" aria-label={question.text}>{question.options.map((o) => { const on = answer(key) === o; return (
          <button key={o} type="button" role="radio" aria-checked={on} className={row + (on ? "" : " text-ink-2")} onClick={() => {
            const picked = { ...picks, [key]: o }, words = { ...own, [key]: "" };
            setPicks(picked); setOwn(words); go(picked, words);
          }}><span className={"mt-[3px] flex size-3.5 shrink-0 items-center justify-center rounded-full border " + (on ? "border-copper" : "border-line-strong")}>{on && <span className="size-1.5 rounded-full bg-copper" />}</span>{o}</button>); })}</div>
      </> : <div className="space-y-2 text-xs">
        <p className="px-2 text-[13px] font-semibold">Approve this plan?</p>
        {run.estimate && <p className="px-2 text-ink-2">{run.estimate}</p>}
        {run.concepts.map((c) => { const on = !left.includes(c.name); return (
          <button key={c.name} type="button" role="checkbox" aria-checked={on} className={row} onClick={() => setLeft(on ? [...left, c.name] : left.filter((n) => n !== c.name))}>
            <span className={"flex size-4 shrink-0 items-center justify-center rounded border " + (on ? "border-copper bg-copper text-ground" : "border-line-strong")}>{on && <Check size={11} />}</span>
            <span><b className="block font-medium">{c.name}</b><span className="text-ink-3">{c.idea}</span></span></button>); })}
        <div className="px-2"><Assumptions run={run} /></div>
      </div>}
    </div>,
  };
}

/** What was written and not sent yet, by goal. */
const DRAFTS = new Map<string, string>();

/** What to write beside a page that is not about a goal. It starts a new one. */
const BESIDE: Record<string, string> = { cameras: "What should it learn?", motion: "What should it do?", usage: "What are we building?" };

/** Where a goal, or a change to one, is written. While an agent waits for the person, it asks here too: the question on top, the
 *  answer where every message is written. */
export function Composer({ latest, waiting, page, worker, onStarted }: { latest?: Run; waiting?: Detail; page?: string; worker: Worker; onStarted: (run: Run) => void }) {
  const goal = latest?.thread ?? "", [text, write] = useState(DRAFTS.get(goal) ?? "");
  const setText = (words: string) => { DRAFTS.set(goal, words); write(words); };
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const { files, add, remove, clear } = useAttachments();
  const over = useFileDrop(add, page !== "motion"), small = !!latest || !!page; // a film dropped there is for that page
  const picker = useRef<HTMLInputElement>(null);
  const asks = useAnswers(waiting, worker, setError);
  const working = !!latest && busy(latest.status), locked = latest?.status === "waiting";
  const open = !!text.trim() && !sending && !locked && files.every((f) => f.id);

  async function send() {
    if (waiting) return asks.go();
    if (!open) return;
    setSending(true);
    setError("");
    try {
      const started = await post<Run>("", { goal: text, page, parent: latest?.id, agent: worker.agent, model: worker.model, effort: worker.effort, modes: worker.on, attachments: files.map((f) => f.id) });
      setText("");
      clear();
      onStarted(started);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The run could not start.");
    } finally {
      setSending(false);
    }
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <div className={"relative rounded-[20px] border bg-surface-1 shadow-[0_16px_40px_-20px_#000] transition-[border-color,transform] duration-200 " + (over ? "scale-[1.012] border-transparent" : "border-line-strong focus-within:border-ink-3")}>
        {asks.panel || <Tray files={files} onRemove={remove} />}
        <textarea aria-label={waiting ? "Your answer" : latest ? "Message the agent" : "Your goal"} rows={small ? 1 : 4} maxLength={8000} value={waiting ? asks.text : text} autoFocus={!small}
          onChange={(e) => (waiting ? asks.write : setText)(e.target.value)}
          onPaste={(e) => { if (e.clipboardData.files.length) { e.preventDefault(); add([...e.clipboardData.files]); } }}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }}
          placeholder={waiting ? (waiting.questions.length ? "Or type your own answer" : "Changes (optional)") : locked ? "The newest run waits for your answer" : working ? "Change something while it works" : latest ? `Ask for a change${latest.concept ? ` to ${latest.concept.name}` : ""}` : page ? BESIDE[page] : "Function, loads, dimensions, limits, materials"}
          className={"field-sizing-content block max-h-48 w-full resize-none bg-transparent px-4 placeholder:text-ink-4 focus:outline-none " + (small ? "pt-3 text-[13px]" : "pt-3.5 text-[15px] leading-relaxed")} />
        <div className="flex shrink-0 items-center gap-1 p-2">
          <input ref={picker} type="file" multiple hidden onChange={(e) => { add([...(e.target.files ?? [])]); e.target.value = ""; }} />
          {!locked && <button type="button" aria-label="Attach files" title="Attach files, or drop them anywhere" onClick={() => picker.current?.click()} className={chip + " w-8 justify-center px-0"}><Paperclip size={16} /></button>}
          {worker.agents.some((a) => a.state === "ready") && <Models worker={worker} />}
          {waiting ? <span className="ml-auto flex shrink-0 items-center gap-1">
            <button type="button" aria-label="Don't run" title="Don't run" className="flex size-8 items-center justify-center rounded-full bg-surface-3 text-ink-3 hover:text-ink" onClick={() => void post(`/${waiting.id}/stop`)}><Stop size={14} /></button>
            <button type="submit" disabled={asks.none} className={pill + " bg-ink text-ground hover:bg-ink-2 disabled:opacity-40"}>{asks.label}</button></span>
            : latest && working && !text.trim()
            ? <button type="button" aria-label="Stop" title="Stop" className="ml-auto flex size-8 shrink-0 items-center justify-center rounded-full bg-ink text-ground hover:bg-ink-2" onClick={() => void post(`/${latest.id}/stop`)}><Stop size={14} /></button>
            : <button type="submit" aria-label="Send" disabled={!open} className="ml-auto flex size-8 shrink-0 items-center justify-center rounded-full bg-ink text-ground hover:bg-ink-2 disabled:bg-surface-3 disabled:text-ink-4"><ArrowUp size={16} /></button>}
        </div>
        {over && <div aria-hidden="true" className="ov-drop pointer-events-none absolute -inset-px z-10 flex items-center justify-center gap-2.5 rounded-[20px] text-[13px] font-medium">
          <svg className="absolute inset-0 size-full"><rect x="1" y="1" rx="19" style={{ width: "calc(100% - 2px)", height: "calc(100% - 2px)" }} /></svg>
          <span className="ov-drop-icon flex size-9 items-center justify-center rounded-full bg-copper text-ground"><Upload size={18} /></span>Drop to attach</div>}
      </div>
      {error && <p role="alert" className="mt-1.5 text-xs text-fail">{error}</p>}
    </form>
  );
}
