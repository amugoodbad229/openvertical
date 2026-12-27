import { useState } from "react";
import { ArrowUp, Box, Loader2 } from "@/lib/keyline";
import { API_BASE, PRESET_MISSIONS } from "@/lib/studio";
import type { AuthProviderOption, MissionResponse, MissionStatus } from "@/types/simulation";

interface MissionSidebarProps {
  provider: AuthProviderOption;
  missionStatus: MissionStatus | null;
  onAccepted: (response: MissionResponse) => void;

}

const missionStages: Record<string, string> = {
  queued: "Waiting for the first results.",
  ecad: "Checking the circuit board.",
  aero_emag: "Estimating aerodynamic, magnetic, and electrical behavior.",
  manifest: "Preparing inputs for the checks.",
  cad: "Building candidate geometry.",
  warp_physics: "Checking temperature and structural loads.",
  string_world: "Checking vibration models.",
  candidate_checks: "Evaluating both candidates.",
};

function describeMission(mission: MissionStatus): string {
  if (mission.status === "FAILED") return "The study did not finish. Check the local service log for details.";
  if (mission.status === "COMPLETED") return "The study is ready to review.";
  return missionStages[mission.stage] ?? "Running the engineering checks.";
}

export function MissionSidebar({ provider, missionStatus, onAccepted }: MissionSidebarProps) {
  const preset = PRESET_MISSIONS[0];
  const goal = preset.goal;
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = missionStatus?.status === "RUNNING";

  async function launch() {
    if (!goal.trim() || submitting || running) return;
    setSubmitting(true);
    setError(null);
    try {
      const response = await fetch(API_BASE + "/api/mission", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workflow: "cooling-duct-reference", goal: goal.trim(), fidelity: preset.fidelity, auth_provider: provider.id }),
      });
      const result: MissionResponse = await response.json();
      if (!response.ok) throw new Error("The study could not start. Check that the local service is running.");
      onAccepted(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the study.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <aside className="ov-agent flex min-h-0 min-w-0 flex-col bg-surface-0">
      <header className="ov-pane-header"><span>Study brief</span><span className="ov-kicker">LOCAL METHOD</span></header>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        <div>
          <p className="ov-kicker mb-2">COOLING DUCT</p>
          <h2 className="text-[17px] font-semibold text-ink">Cooling-duct study</h2>
          <p className="mt-2 text-xs leading-relaxed text-ink-3">
            This reference uses predefined geometry and constraints. For goal-driven design, open Goal Runs.
          </p>
        </div>
        <div className="rounded-md border border-line bg-ground p-3">
          <div className="mb-3 flex items-center gap-2 text-xs font-medium"><Box className="size-4 text-ink-3" /> Run plan</div>
          <dl className="space-y-2 text-[11px]">
            <div className="flex justify-between gap-2"><dt className="text-ink-3">Checks</dt><dd>Run together</dd></div>
            <div className="flex justify-between gap-2"><dt className="text-ink-3">Thermal limit</dt><dd className="font-mono">&lt; 55 °C</dd></div>
            <div className="flex justify-between gap-2"><dt className="text-ink-3">Fine-grid GCI</dt><dd className="font-mono">&lt; 1.5%</dd></div>
          </dl>
        </div>
        {missionStatus && (
          <div className="space-y-2 border-t border-line pt-4 text-xs" role="status">
            <p className={missionStatus.status === "FAILED" ? "text-fail" : "text-ink"}>
              {running ? "Study running" : missionStatus.status === "COMPLETED" ? "Study finished" : "Study stopped"}
            </p>
            <p className="break-words leading-relaxed text-ink-3">{describeMission(missionStatus)}</p>
            {running && <progress className="h-1.5 w-full accent-(--color-copper)" value={missionStatus.progress} max={100} aria-label="Study progress" />}
          </div>
        )}
      </div>
      <form className="space-y-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); void launch(); }}>
        {error && <p role="alert" className="break-words text-xs text-fail">{error}</p>}
        <button type="submit" disabled={!goal.trim() || submitting || running}
          className="flex h-8 w-full items-center justify-center gap-2 rounded-md bg-copper text-xs font-semibold text-[#111119] hover:bg-copper-2 disabled:opacity-50">
          {submitting || running ? <Loader2 className="size-3.5 animate-spin" /> : <ArrowUp className="size-3.5" />}
          {submitting ? "Starting study" : running ? "Study running" : "Run reference"}
        </button>
      </form>
    </aside>
  );
}
