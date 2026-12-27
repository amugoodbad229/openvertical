import { useEffect, useRef, type ReactNode } from "react";
import { DOING, str, type Attempt, type Detail, type StageName, type Status, type Step } from "@/lib/api";
import { playBot, working, type Mood } from "@/lib/bots";
import { Activity, DraftingCompass, Microscope, ShieldSearch } from "@/lib/keyline";

export const ORDER: StageName[] = ["design", "simulate", "verify", "audit"];
export const STAGE: Record<StageName, { label: string; color: string; icon: ReactNode; does: string }> = {
  design: { label: "Design", color: "var(--color-design)", icon: <DraftingCompass size={14} />, does: "Geometry and sizing" },
  simulate: { label: "Simulate", color: "var(--color-simulate)", icon: <Activity size={14} />, does: "Physics and loads" },
  verify: { label: "Verify", color: "var(--color-verify)", icon: <Microscope size={14} />, does: "Results against limits" },
  audit: { label: "Audit", color: "var(--color-audit)", icon: <ShieldSearch size={14} />, does: "Independent review" },
};
export const isStage = (value: unknown): value is StageName => ORDER.includes(value as StageName);

export const stepStage = (kind: unknown): StageName => (kind === "simulate" ? "simulate" : kind === "verify" || kind === "test" ? "verify" : "design");

/** What the attempt at work is about: of the simulations, the ones that run right now. The audit goes over all of it. */
function fieldsOf({ stage, parts }: Attempt, steps: Step[]) {
  const live = parts?.filter((p) => p.status === "running").map((p) => p.step) ?? [];
  return steps.filter((s) => (stage === "audit" || stepStage(s.kind) === stage) && (!live.length || live.includes(str(s.id)))).map((s) => str(s.field));
}
/** How the worker of one stage feels about where the run stands, from its last attempt. */
export const moodOf = (last: Attempt | undefined, busy: boolean, steps: Step[], status = last?.status as string | undefined): Mood =>
  !last ? "asleep" : status === "running" && busy ? working(fieldsOf(last, steps)) : status === "passed" || status === "partial" ? "done" : status === "failed" || status === "error" ? "oops" : "idle";

const REST: Partial<Record<Status, Mood>> = { verified: "done", partial: "done", answered: "done", failed: "oops", error: "oops", stopped: "asleep" };
/** The one worker of a run, and on what. Simulations run side by side: it goes from one to the next for as long as they run.
 * Between and after work it shows how the run went. */
export function atWork(run: Pick<Detail, "loop" | "steps" | "status">): { stage: StageName; mood: Mood; what: string } {
  const last = run.loop.findLast((a) => a.status === "running");
  if (run.status !== "running") return { stage: run.loop.at(-1)?.stage ?? "design", mood: REST[run.status] ?? "idle", what: "" };
  if (!last) return { stage: "design", mood: working([]), what: "Planning" };
  const live = last.parts?.filter((p) => p.status === "running").map((p) => p.title) ?? [];
  return { stage: last.stage, mood: moodOf(last, true, run.steps), what: live.join(", ") || DOING[last.stage] };
}

/** The worker for one stage. What it holds may reach out of its place. */
export function Bot({ stage, size = 28, mood = "idle" }: { stage: StageName; size?: number; mood?: Mood }) {
  const canvas = useRef<HTMLCanvasElement>(null), now = useRef<[StageName, Mood]>([stage, mood]);
  useEffect(() => { now.current = [stage, mood]; }, [stage, mood]);
  useEffect(() => (canvas.current ? playBot(canvas.current, size, () => now.current) : undefined), [size]);
  return <span aria-hidden="true" className="relative block shrink-0" style={{ width: size, height: size }}>
    <canvas ref={canvas} className="pointer-events-none absolute max-w-none" style={{ inset: -size * 0.45, width: size * 1.9, height: size * 1.9 }} />
  </span>;
}
