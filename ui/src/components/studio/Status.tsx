import type { ComponentType, ReactNode } from "react";
import { busy, checkSummary, statusLabel, useNow, type Run, type StageName } from "@/lib/api";
import { lasted } from "@/lib/flow";
import { Activity, Check, CircleAlert, CircleHalf, Clock, DraftingCompass, HandOpen, KeyRound, ListChecks, MessageCheck, Microscope, Pause, Question, ShieldSearch, Undo, X } from "@/lib/keyline";

type Icon = ComponentType<{ size?: number; className?: string }>;
interface Look { color: string; icon: Icon }

const WORKING: Record<StageName | "planning", Look> = {
  planning: { color: "var(--color-copper)", icon: ListChecks },
  design: { color: "var(--color-design)", icon: DraftingCompass },
  simulate: { color: "var(--color-simulate)", icon: Activity },
  verify: { color: "var(--color-verify)", icon: Microscope },
  audit: { color: "var(--color-audit)", icon: ShieldSearch },
};
const quiet = "var(--color-ink-3)";
const LOOKS: Record<string, Look> = {
  verified: { color: "var(--color-pass)", icon: Check },
  asks: { color: "var(--color-ask)", icon: Question },
  waiting: { color: "var(--color-warn)", icon: HandOpen },
  partial: { color: "var(--color-warn)", icon: CircleHalf },
  failed: { color: "var(--color-fail)", icon: X },
  error: { color: "var(--color-fail)", icon: CircleAlert },
  signed_out: { color: "var(--color-warn)", icon: KeyRound },
  paused: { color: "var(--color-warn)", icon: Pause },
  answered: { color: "var(--color-copper)", icon: MessageCheck },
  stopped: { color: quiet, icon: Pause },
  queued: { color: quiet, icon: Clock },
};

/** `time`: how long it has been so, or how long it took. */
export function Pill({ look: { color, icon: Mark }, children, time, title, compact = false, sizeClass }: { look: Look; children?: ReactNode; time?: string; title?: string; compact?: boolean; sizeClass?: string }) {
  const iconSize = sizeClass === "text-sm" ? 15 : compact ? 13 : 13;
  return <span className={"inline-flex shrink-0 items-center whitespace-nowrap font-bold leading-none " + (compact ? "gap-0.5 " : "gap-1 ") + (sizeClass ?? "text-xs")} style={{ color }} title={title}><Mark size={iconSize} className={(compact ? "" : "mr-0.5 ") + "shrink-0 [stroke-width:2.75]"} />{children}{time && <span className="tabular-nums">{time}</span>}</span>;
}

/** Where a run stands, and since when it works on that. */
export function RunStatus({ run }: { run: Run }) {
  const live = run.status === "running", now = useNow(live);
  const look = (busy(run.status) && WORKING[run.stage as StageName]) || LOOKS[run.signed_out ? "signed_out" : run.resumes_at ? "paused" : run.status === "waiting" && run.asks ? "asks" : run.status] || LOOKS.queued;
  return <Pill look={look} time={live ? lasted(run.stage_at, now) : ""}>{statusLabel(run)}</Pill>;
}

/** What the checks say, in the same language. */
export function CheckStatus({ run }: { run: Run }) {
  const { text, status } = checkSummary(run);
  return <Pill look={LOOKS[status] ?? LOOKS.queued}>{text}</Pill>;
}

const RESULTS: Record<string, [string, Look]> = {
  passed: ["Passed", LOOKS.verified], verified: ["Verified", LOOKS.verified], stopped: ["Stopped", LOOKS.stopped],
  running: ["Running", WORKING.simulate], waiting: ["Waiting", LOOKS.queued], skipped: ["Skipped", LOOKS.stopped],
  needs_physical_test: ["Physical test needed", LOOKS.partial], not_verified: ["Not verified", LOOKS.partial],
};
/** One result: a check, an audited requirement, or with `stage` one pass through a stage of the loop. */
export function Outcome({ status, stage, short, time, compact = false, sizeClass }: { status: string; stage?: StageName; short?: boolean; time?: string; compact?: boolean; sizeClass?: string }) {
  if (stage && status === "running") return <Pill look={WORKING[stage]} compact={compact} sizeClass={sizeClass}>Running</Pill>;
  if (stage && status === "failed") return <Pill look={{ ...LOOKS.failed, icon: Undo }} compact={compact} sizeClass={sizeClass}>Sent back</Pill>;
  const [label, look] = RESULTS[status] ?? ["Failed", LOOKS.failed];
  return <Pill look={look} time={time} compact={compact} sizeClass={sizeClass} title={short ? label : undefined}>{short ? <span className="sr-only">{label}</span> : label}</Pill>;
}
