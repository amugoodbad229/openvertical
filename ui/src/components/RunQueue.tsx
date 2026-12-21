import { ArrowUpRight, Check, Layers, Loader2, X } from "@/lib/keyline";
import type { MissionStatus, RunRecord } from "@/types/simulation";

export function RunQueue({ runs, mission, selected, onInspect }: {
  runs: RunRecord[];
  mission: MissionStatus | null;
  selected: string | null;
  onInspect: (run: RunRecord) => void;
}) {
  const ids = [...new Set([...Object.keys(mission?.runs ?? {}), ...runs.map((run) => run.run_id)])].sort();
  const running = Object.values(mission?.runs ?? {}).filter((status) => status === "RUNNING").length;
  return (
    <aside className="ov-runs flex min-h-0 min-w-0 flex-col bg-surface-0" aria-label="Candidate runs">
      <header className="ov-pane-header">
        <span className="flex items-center gap-2"><Layers className="size-4 text-ink-3" /> Runs</span>
        <span className="font-mono text-[10px] text-ink-3">{ids.length}</span>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        <div className="mb-3 flex justify-between gap-2 text-[10px] text-ink-3">
          <span>Reference comparison</span><span>{running ? running + " active" : "2 slots"}</span>
        </div>
        {ids.length === 0 && <p className="text-xs text-ink-3">Run the study to compare candidates here.</p>}
        <div className="space-y-2">
          {ids.map((id) => {
            const run = runs.find((item) => item.run_id === id);
            const status = mission?.runs[id] ?? run?.status;
            const ready = run && (status === "PASS" || status === "FAIL");
            const color = status === "PASS" ? "text-pass" : status === "FAIL" || status === "ERROR"
              ? "text-fail" : status === "RUNNING" ? "text-warn" : "text-ink-3";
            const label = status === "PASS" ? "Passed checks" : status === "FAIL" ? "Failed checks"
              : status === "ERROR" ? "Solver error" : status === "RUNNING" ? "Checking" : "Queued";
            return (
              <button key={id} type="button" disabled={!ready} onClick={() => { if (ready) onInspect(run); }}
                className={"block w-full rounded-md border p-2.5 text-left enabled:hover:bg-surface-2 " +
                  (selected === id && ready ? "border-copper/60 bg-surface-1" : "border-line bg-ground")}>
                <span className="flex items-center justify-between gap-1">
                  <span className="font-mono text-[11px] text-ink">{id}</span>
                  {ready && <ArrowUpRight className="size-3 text-ink-3" />}
                </span>
                <span className="mt-1 block text-xs text-ink-2">{id === "run_001" ? "Baseline" : id === "run_002" ? "14-fin variant" : "Candidate"}</span>
                <span className={"mt-2 flex items-center gap-1.5 text-[10px] " + color}>
                  {status === "RUNNING" && <Loader2 className="size-3 animate-spin" />}
                  {status === "PASS" && <Check className="size-3" />}
                  {(status === "FAIL" || status === "ERROR") && <X className="size-3" />}
                  {label}
                </span>
                {ready && <span className="mt-1 block font-mono text-[10px] text-ink-3">{run.metrics.max_junction_temp_c} °C · {run.metrics.gci_fine_percent}% GCI</span>}
              </button>
            );
          })}
        </div>
      </div>
    </aside>
  );
}
