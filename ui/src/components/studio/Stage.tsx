import { useEffect, useState, type ReactNode } from "react";
import { Canvas, rowState } from "@/components/studio/Canvas";
import { Data } from "@/components/studio/Data";
import { Prose } from "@/components/studio/Prose";
import { shows, Viewer } from "@/components/studio/Viewer";
import type { Tab } from "@/components/studio/Chat";
import { CheckStatus, Outcome } from "@/components/studio/Status";
import { standing } from "@/lib/flow";
import { checkState, fileUrl, num, str, type Detail, type Run } from "@/lib/api";

const TABS: Tab[] = ["Overview", "Workflow", "Viewer", "Data", "Checks", "Files", "Report"];
function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-line">
      <table className="w-full text-left text-xs">
        <thead className="bg-surface-1 text-ink-3"><tr>{head.map((name) => <th key={name} className="px-3 py-1.5 font-medium">{name}</th>)}</tr></thead>
        <tbody className="divide-y divide-line">
          {rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j} className="px-3 py-1.5 align-top">{cell}</td>)}</tr>)}
        </tbody>
      </table>
    </div>
  );
}

const ORDER = { failed: 0, needs_physical_test: 1, passed: 2 };
const sorted = (run: Detail) => [...run.checks].sort((a, b) => ORDER[checkState(a)] - ORDER[checkState(b)]);

/** Every check with its value and limit, what failed first. */
function Results({ rows, old }: ReturnType<typeof standing>) {
  return (
    <ul aria-label="Checks" className="grid max-h-full grid-cols-[repeat(auto-fill,minmax(210px,1fr))] gap-x-6 overflow-y-auto px-3.5 py-1">
      {old && <li className="col-span-full border-b border-line py-2.5 text-xs text-ink-3">Before the change being made now</li>}
      {rows.map((c, i) => <li key={i} className={"border-b border-line py-2.5 text-xs " + (old ? "opacity-60" : "")}>
        <span className="flex items-start justify-between gap-2"><span className="leading-snug text-ink-2">{str(c.name)}</span><span className="pt-0.5"><Outcome status={rowState(c)} /></span></span>
        <span className="mt-1 flex items-baseline justify-between gap-2 font-mono"><span className="text-[13px] text-ink">{num(c.measured)} {str(c.unit)}</span><span className="text-right text-[11px] text-ink-3">{str(c.limit)}</span></span>
      </li>)}
    </ul>
  );
}

/** The simulations, the checks and the workflow at once: nothing has to be opened to see how a run stands. */
function Overview({ run }: { run: Detail }) {
  const seen = shows(run).any, now = standing(run), checked = !!now.rows.length;
  return (
    <div className="flex h-full flex-col">
      {(seen || checked) && <div className={"flex min-h-0 border-b border-line " + (seen ? "flex-[1.15]" : "max-h-[45%] shrink-0")}>
        {seen && <div className="min-w-0 flex-1"><Viewer run={run} sims /></div>}
        {checked && <div className={seen ? "w-60 shrink-0 border-l border-line" : "min-w-0 flex-1"}><Results {...now} /></div>}
      </div>}
      <div className="min-h-0 flex-1"><Canvas run={run} brief /></div>
    </div>
  );
}

function Checks({ run }: { run: Detail }) {
  const checks = sorted(run);
  return (
    <div className="h-full space-y-4 overflow-y-auto p-4">
      <h2 className="flex items-center gap-2.5 text-sm font-semibold">Checks of #{run.number} <CheckStatus run={run} /></h2>
      {!!checks.length && <Table head={["Output", "Limit", "Value", "Result"]} rows={checks.map((c) => [
        str(c.name), <span className="font-mono">{str(c.limit)}</span>, <span className="font-mono">{num(c.measured)} {str(c.unit)}</span>, <Outcome status={checkState(c)} />])} />}
      {!!run.review.length && <>
        <h2 className="text-sm font-semibold">Independent audit</h2>
        <Table head={["Requirement", "Result", "Why"]} rows={run.review.map((r) => [str(r.text), <Outcome status={str(r.status)} />, str(r.reason)])} />
      </>}
      {!run.review.length && !!run.requirements.length && <>
        <h2 className="text-sm font-semibold">Requirements</h2>
        <Table head={["", "Requirement", "Source"]} rows={run.requirements.map((r) => [str(r.id), str(r.text), str(r.source)])} />
      </>}
      {!!run.findings.length && <ul className="ml-4 list-disc space-y-1 text-xs text-ink-2">{run.findings.map((f, i) => <li key={i}>{f}</li>)}</ul>}
    </div>
  );
}

function Source({ url }: { url: string }) {
  const [text, setText] = useState("Loading…");
  useEffect(() => {
    const controller = new AbortController();
    fetch(url, { signal: controller.signal }).then((r) => r.text()).then((body) => setText(body.slice(0, 200_000)))
      .catch(() => { if (!controller.signal.aborted) setText("The file could not be read."); });
    return () => controller.abort();
  }, [url]);
  return <pre className="h-full overflow-auto p-3 font-mono text-[11px] leading-relaxed text-ink-2">{text}</pre>;
}

function Diff({ url }: { url: string }) {
  const [text, setText] = useState("Loading…");
  useEffect(() => {
    const controller = new AbortController();
    fetch(url, { signal: controller.signal }).then((r) => r.text()).then((body) => setText(body.slice(0, 200_000)))
      .catch(() => { if (!controller.signal.aborted) setText("The changes could not be read."); });
    return () => controller.abort();
  }, [url]);
  return <pre className="h-full overflow-auto p-3 font-mono text-[11px] leading-relaxed text-ink-3">
    {text.split("\n").map((line, i) => <div key={i} className={
      line.startsWith("+") && !line.startsWith("+++") ? "bg-pass/10 text-pass"
        : line.startsWith("-") && !line.startsWith("---") ? "bg-fail/10 text-fail"
        : line.startsWith("@@") ? "text-copper" : ""}>{line || " "}</div>)}
  </pre>;
}

function Files({ run }: { run: Detail }) {
  const [picked, setPicked] = useState("");
  const [whole, setWhole] = useState(false);
  const open = run.files.includes(picked) ? picked
    : run.changed.find((n) => n.endsWith(".py")) ?? run.files.find((n) => n === "verify.py") ?? run.files[0];
  if (!open) return <p className="p-6 text-xs text-ink-3">No files yet.</p>;
  const binary = /\.(glb|stl|step|stp|png|jpe?g|gif|mp4|webm|zip|msh|npz|npy|html)$/i.test(open);
  const changed = !binary && run.changed.includes(open);
  return (
    <div className="flex h-full min-h-0">
      <ul className="w-52 shrink-0 space-y-0.5 overflow-y-auto border-r border-line p-2">
        {run.files.map((name) => <li key={name}><button type="button" aria-pressed={name === open} onClick={() => setPicked(name)} title={name}
          className={"block w-full truncate rounded px-2 py-1 text-left font-mono text-[11px] " + (name === open ? "bg-surface-3 text-ink" : "text-ink-3 hover:bg-surface-2")}>
          {run.changed.includes(name) && <span className="text-copper" title="Changed from the previous run">● </span>}{name}</button></li>)}
      </ul>
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <p className="flex shrink-0 justify-between gap-2 border-b border-line px-3 py-1.5 text-[11px] text-ink-3"><span className="truncate">{open}</span>
          <span className="flex shrink-0 gap-3">
            {changed && <button type="button" className="underline" onClick={() => setWhole(!whole)}>{whole ? "Show changes" : "Show whole file"}</button>}
            <a href={fileUrl(run.id, open)} download className="text-copper underline">Download</a>
          </span></p>
        <div className="min-h-0 flex-1">
          {binary ? <p className="p-4 text-xs text-ink-4">No preview for this file type.</p>
            : changed && !whole ? <Diff key={run.id + open} url={fileUrl(run.id, open).replace("/files/", "/diff/")} />
            : <Source key={run.id + open} url={fileUrl(run.id, open)} />}
        </div>
      </div>
    </div>
  );
}

function Report({ run }: { run: Detail }) {
  if (!run.report) return <p className="p-6 text-xs text-ink-3">The report appears when the run ends.</p>;
  return (
    <div className="h-full overflow-y-auto p-6">
      <Prose text={run.report} run={run.id} className="mx-auto max-w-3xl text-[13px]" />
    </div>
  );
}

export function Stage({ run, tab, onTab, onSelect }: {
  run: Detail | null; tab: Tab; onTab: (tab: Tab) => void; onSelect: (run: Run) => void;
}) {
  return (
    <main className="relative flex min-h-0 min-w-0 flex-col">
      <div className="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-line px-2">
        <nav aria-label="Views" className="flex min-w-0 flex-1 gap-0.5 overflow-x-auto">
          {TABS.map((name) => <button key={name} type="button" aria-pressed={tab === name} onClick={() => onTab(name)}
            className={"rounded-lg px-3 py-1 text-xs " + (tab === name ? "bg-surface-3 font-medium text-ink" : "text-ink-3 hover:bg-surface-2 hover:text-ink")}>{name}</button>)}
        </nav>
      </div>
      <div className="min-h-0 flex-1">
        {!run ? <p className="p-6 text-xs text-ink-3">Results appear here.</p>
          : tab === "Overview" ? <Overview key={run.id} run={run} />
          : tab === "Workflow" ? <Canvas key={run.id} run={run} />
          : tab === "Viewer" ? <Viewer key={run.id} run={run} onData={() => onTab("Data")} />
          : tab === "Data" ? <Data key={run.thread} run={run} onSelect={onSelect} />
          : tab === "Checks" ? <Checks run={run} />
          : tab === "Files" ? <Files key={run.id} run={run} />
          : <Report run={run} />}
      </div>
    </main>
  );
}
