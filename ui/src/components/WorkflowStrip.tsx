import { Check, GitBranch, Loader2, ShieldCheck, X } from "@/lib/keyline";
import type { MissionStatus, VerificationReport } from "@/types/simulation";

const steps = [
  ["ecad", "Board audit", "Read mounting points and estimate heat from the PCB.", "First"],
  ["aero_emag", "Aero, magnetics and RF", "Estimate pressure drop, coil force and trace response.", "After board audit"],
  ["manifest", "Coupled inputs", "Pass board geometry and loads to the next solvers.", "After board and field results"],
  ["cad", "Build geometry", "Generate and validate the study geometry.", "After coupled inputs"],
  ["warp_physics", "Thermal and structural analysis", "Estimate stress and temperature across the design.", "After geometry · parallel branch"],
  ["string_world", "Check vibration models", "Run the four-chain and tuning reference cases.", "After geometry · parallel branch"],
  ["candidate_checks", "Verify and compare", "Evaluate geometry and mesh convergence. Geometry checks share one GPU slot.", "After both branches"],
] as const;

export function WorkflowStrip({ missionStatus, verificationSummary, onOpenVerification }: {
  missionStatus: MissionStatus | null;
  verificationSummary: VerificationReport["summary"] | null;
  onOpenVerification: () => void;
}) {
  return (
    <section className="min-h-0 flex-1 overflow-y-auto p-5">
      <div className="mx-auto max-w-2xl">
        <header className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><GitBranch className="size-4 text-copper" /> Study procedure</h2>
          <button type="button" onClick={onOpenVerification} className="flex items-center gap-2 rounded-md border border-line px-3 py-1.5 text-xs hover:bg-surface-2">
            <ShieldCheck className="size-3.5" />
            {verificationSummary ? verificationSummary.passed + "/" + verificationSummary.total + " checks passed" : "View verification"}
          </button>
        </header>
        <p className="mb-4 text-xs leading-relaxed text-ink-3">This is the local cooling-duct reference procedure. The two branches can run together after geometry is ready. Liquid, granular and contact replays are separate studies.</p>
        {!missionStatus?.tasks && <p className="mb-3 text-xs text-ink-3">Start a study to see live task updates.</p>}
        <ol className="divide-y divide-line overflow-hidden rounded-md border border-line bg-surface-0">
          {steps.map(([id, label, detail, dependency], index) => {
            const task = missionStatus?.tasks?.[id];
            const status = task?.status ?? "planned";
            const active = status === "running";
            const done = status === "completed";
            return (
              <li key={id} className="flex gap-3 px-3 py-3">
                <span className="flex size-6 shrink-0 items-center justify-center rounded border border-line font-mono text-[10px] text-ink-3">
                  {active ? <Loader2 className="size-3 animate-spin text-warn" /> : done ? <Check className="size-3 text-pass" /> : index + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <h3 className="text-xs font-medium">{label}</h3>
                    <span className="text-[10px] capitalize text-ink-2">{status}</span>
                  </div>
                  <p className="mt-1 text-[11px] text-ink-3">{detail}</p>
                  <p className="mt-1 text-[10px] text-ink-4">{dependency}{task?.started_at ? " · " + new Date(task.started_at).toLocaleTimeString() : ""}{task?.finished_at ? " → " + new Date(task.finished_at).toLocaleTimeString() : ""}</p>
                </div>
              </li>
            );
          })}
        </ol>
        {missionStatus?.status === "FAILED" && <p role="status" className="mt-4 flex gap-2 text-xs text-fail"><X className="size-4" />{"The study did not finish. Check the local service log for details."}</p>}
      </div>
    </section>
  );
}
