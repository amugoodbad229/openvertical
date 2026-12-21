import { useState } from "react";
import { ArrowUp, Box, Loader2 } from "@/lib/keyline";
import { API_BASE, PRESET_MISSIONS } from "@/lib/studio";
import type { AuthProviderOption, MissionResponse, MissionStatus } from "@/types/simulation";

interface MissionSidebarProps {
  provider: AuthProviderOption;
  missionStatus: MissionStatus | null;
  onAccepted: (response: MissionResponse) => void;
  draft?: boolean;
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

export function MissionSidebar({ provider, missionStatus, onAccepted, draft = false }: MissionSidebarProps) {
  const preset = PRESET_MISSIONS[0];
  const [goal, setGoal] = useState(draft ? "" : missionStatus?.goal ?? preset.goal);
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
        body: JSON.stringify({ goal: goal.trim(), fidelity: preset.fidelity, auth_provider: provider.id }),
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

  if (draft) {
    return (
      <section className="grid flex-1 place-items-center overflow-auto p-6">
        <form className="w-full max-w-2xl space-y-5" onSubmit={(e) => { e.preventDefault(); void launch(); }}>
          <div>
            <p className="ov-kicker mb-2">NEW STUDY</p>
            <h1 className="text-3xl font-semibold tracking-tight">What do you want to check?</h1>
            <p className="mt-2 text-sm text-ink-3">Write the goal, then run the cooling-duct comparison.</p>
          </div>
          <div className="rounded-xl border border-line-strong bg-surface-1 p-4 focus-within:border-copper">
            <label className="text-xs font-medium text-ink-2" htmlFor="study-goal">Study goal</label>
            <textarea id="study-goal" value={goal} onChange={(e) => setGoal(e.target.value)} rows={4}
              maxLength={2000} required placeholder="Describe what the design should achieve…"
              className="mt-2 w-full resize-y bg-transparent text-base leading-relaxed text-ink focus:outline-none" />
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
              <p className="max-w-xs text-xs text-ink-3">The goal is recorded with the run. The comparison uses two predefined candidates.</p>
              <button type="submit" disabled={!goal.trim() || submitting || running}
                className="flex items-center gap-2 rounded-md bg-copper px-4 py-2 text-xs font-semibold text-[#111119] disabled:opacity-50">
                {submitting ? <Loader2 className="size-4 animate-spin" /> : <ArrowUp className="size-4" />}
                {submitting ? "Starting study" : "Run two candidates"}
              </button>
            </div>
          </div>
          {error && <p role="alert" className="text-sm text-fail">{error}</p>}
        </form>
      </section>
    );
  }

  return (
    <aside className="ov-agent flex min-h-0 min-w-0 flex-col bg-surface-0">
      <header className="ov-pane-header"><span>Study brief</span><span className="ov-kicker">LOCAL METHOD</span></header>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        <div>
          <p className="ov-kicker mb-2">REFERENCE STUDY</p>
          <h2 className="text-[17px] font-semibold text-ink">ESC cooling duct</h2>
          <p className="mt-2 text-xs leading-relaxed text-ink-3">
            Compare the baseline with a wider-clearance, 14-fin variant. Both use the same engineering checks.
          </p>
        </div>
        <div className="rounded-md border border-line bg-ground p-3">
          <div className="mb-3 flex items-center gap-2 text-xs font-medium"><Box className="size-4 text-ink-3" /> Run plan</div>
          <dl className="space-y-2 text-[11px]">
            <div className="flex justify-between gap-2"><dt className="text-ink-3">Candidates</dt><dd>2 in parallel</dd></div>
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
        <label className="text-xs font-medium text-ink-2" htmlFor="study-goal">Study goal</label>
        <p className="text-[10px] leading-relaxed text-ink-3">Saved with this run. Editing the goal does not change the reference method.</p>
        <textarea id="study-goal" value={goal} onChange={(e) => setGoal(e.target.value)} rows={3} required
          className="w-full resize-y rounded-md border border-line-strong bg-ground p-2.5 text-xs leading-relaxed text-ink focus:border-copper focus:outline-none" />
        {error && <p role="alert" className="break-words text-xs text-fail">{error}</p>}
        <button type="submit" disabled={!goal.trim() || submitting || running}
          className="flex h-8 w-full items-center justify-center gap-2 rounded-md bg-copper text-xs font-semibold text-[#111119] hover:bg-copper-2 disabled:opacity-50">
          {submitting || running ? <Loader2 className="size-3.5 animate-spin" /> : <ArrowUp className="size-3.5" />}
          {submitting ? "Starting study" : running ? "Study running" : "Run two candidates"}
        </button>
      </form>
    </aside>
  );
}
