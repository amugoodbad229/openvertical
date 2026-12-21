import { Check, GitBranch, Loader2, ShieldCheck, X } from "@/lib/keyline";
import type { MissionStatus, RunRecord, VerificationReport } from "@/types/simulation";

const steps = [
  ["ecad", "Board audit", "Read mounting points and estimate heat from the PCB."],
  ["aero_emag", "Aero, magnetics and RF", "Estimate pressure drop, coil force and trace response."],
  ["manifest", "Coupled inputs", "Pass the board geometry and loads to the next solvers."],
  ["cad", "Build geometry", "Generate and validate the study geometry."],
  ["warp_physics", "Thermal and structural analysis", "Estimate stress and temperature across the design."],
  ["string_world", "Check vibration models", "Check the four-chain cases and the A4 harp solution."],
  ["candidate_checks", "Check both candidates", "Evaluate geometry and GCI. The CUDA geometry checks share one GPU slot."],
] as const;

export function WorkflowStrip({ runs, missionStatus, verificationSummary, onOpenVerification }: {
  runs: RunRecord[];
  missionStatus: MissionStatus | null;
  verificationSummary: VerificationReport["summary"] | null;
  onOpenVerification: () => void;
}) {
  const complete = missionStatus?.status === "COMPLETED" || (!missionStatus && runs.length > 0);
  const activeIndex = steps.findIndex(([id]) => id === missionStatus?.stage);
  return (
    <section className="min-h-0 flex-1 overflow-y-auto p-5">
      <div className="mx-auto max-w-2xl">
        <header className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><GitBranch className="size-4 text-copper" /> Reference workflow</h2>
          <button type="button" onClick={onOpenVerification} className="flex items-center gap-2 rounded-md border border-line px-3 py-1.5 text-xs hover:bg-surface-2">
            <ShieldCheck className="size-3.5" />
            {verificationSummary ? verificationSummary.passed + "/" + verificationSummary.total + " checks passed" : "View verification"}
          </button>
        </header>
        <ol className="divide-y divide-line overflow-hidden rounded-md border border-line bg-surface-0">
          {steps.map(([id, label, detail], index) => {
            const active = missionStatus?.status === "RUNNING" && index === activeIndex;
            const done = complete || (activeIndex >= 0 && index < activeIndex);
            return (
              <li key={id} className="flex gap-3 px-3 py-3">
                <span className="flex size-6 shrink-0 items-center justify-center rounded border border-line font-mono text-[10px] text-ink-3">
                  {active ? <Loader2 className="size-3 animate-spin text-warn" /> : done ? <Check className="size-3 text-pass" /> : index + 1}
                </span>
                <div><h3 className="text-xs font-medium">{label}</h3><p className="mt-1 text-[11px] text-ink-3">{detail}</p></div>
              </li>
            );
          })}
        </ol>
        {missionStatus?.status === "FAILED" && <p role="status" className="mt-4 flex gap-2 text-xs text-fail"><X className="size-4" />{"The study did not finish. Check the local service log for details."}</p>}
      </div>
    </section>
  );
}
