import { useCallback, useEffect, useMemo, useState } from "react";
import { API_BASE } from "@/lib/studio";
import { num, str } from "@/lib/words";
export { num, str };

export type Status = "queued" | "running" | "waiting" | "verified" | "partial" | "failed" | "stopped" | "error" | "answered";
export interface Check {
  requirement?: string;
  name?: string;
  measured?: unknown;
  limit?: unknown;
  unit?: string;
  pass?: unknown;
}
export interface Step {
  id?: string;
  title?: string;
  kind?: string;
  /** What it is about, such as "heat" or "electronics". */
  field?: string;
  status?: string;
  depends_on: string[];
}
export type StageName = "design" | "simulate" | "verify" | "audit";
export interface Result { name?: string; measured?: unknown; limit?: unknown; unit?: string; pass?: unknown; reason?: unknown; /** The simulation and the requirement it belongs to. */ step?: string; requirement?: string }
/** One size of the design that was built and simulated during a search. */
export interface Try { id: number; params: Record<string, unknown>; status: "waiting" | "running" | "passed" | "failed" | "error" | "skipped"; at?: string; ended?: string; results?: Record<string, number>; aim?: number | null; /** The simulations that left a picture. */ fields?: string[] }
/** Many sizes tried at once, without an agent. `best` is the one that was built. */
export interface Search { vary: Record<string, number[]>; aim: { name: string; want: "least" | "most" } | null; designs: Try[]; best?: number | null }
/** One pass through one stage of the loop. */
export interface Attempt {
  stage: StageName;
  attempt: number;
  status: "running" | "passed" | "failed" | "stopped";
  /** "agent" while an agent works, "service" while the simulation or tests are being run, "search" while many sizes are tried. */
  phase: "agent" | "service" | "search";
  search?: Search;
  at: string;
  ended?: string;
  worked?: boolean;
  rows?: Result[];
  /** The simulations of this attempt, each running on its own. */
  parts?: { step: string; title: string; status: string; count?: number; at?: string; ended?: string }[];
  changed?: Record<string, [unknown, unknown]>;
  moved?: string[];
  sent_to?: Partial<Record<StageName, Result[]>>;
}
export interface Agent {
  id: string;
  label: string;
  state: "ready" | "signed_out" | "unknown" | "missing" | "looking";
  install: string;
  command: string;
}
/** Who did a piece of work, as people know it: the model's name and the company that makes it. */
export interface By { label: string; maker?: string | null }
/** One model that one of the agents can use. `top` ones are listed before anything is searched for. */
export interface Model extends By { agent: string; id: string; from: string; default: boolean; top: boolean; /** Its reasoning levels, lightest first, and the usual one (empty: the agent does not say). */ efforts: string[]; effort: string; /** What it offers beside the level: "fast", "ultracode". */ modes: string[] }
/** Something the agent has to know before it can plan well. Its own pick comes first. */
export interface Question { text: string; options: string[] }
/** One question in Learn, and its answer. */
export interface Lesson { ask: string; answer?: string; status: "running" | "done" | "stopped" | "error"; by?: By; error?: string }
export interface Concept { name: string; idea: string }
export interface Run {
  id: string;
  agent: string;
  model?: string | null;
  effort?: string | null;
  by: By;
  fixes: number;
  signed_out?: boolean;
  /** The subscription is used up: the run goes on by itself then (seconds since 1970). */
  resumes_at?: number | null;
  exhausted?: boolean;
  infeasible?: string | null;
  answer?: string | null;
  thread: string;
  number: number;
  goal: string;
  message: string;
  /** The way of building it that this run took, when several are tried side by side. */
  concept?: Concept | null;
  attachments?: string[];
  title: string;
  status: Status;
  stage: string | null;
  stage_at?: string;
  created_at: string;
  error?: string;
  cost_usd?: number;
  steps: Step[];
  checks: Check[];
  params: Record<string, unknown>;
  /** It waits for answers, not for a yes to its plan. */
  asks?: boolean;
  /** The skills the agents opened, by stage. */
  skills?: Record<string, string[]>;
}
export interface Entry {
  stage: string;
  tool: string | null;
  text: string;
  turn?: number;
  parallel: boolean;
  by?: By;
}
export interface Evolved { name: string; what: string; source: string; target: string; error: string; control: string; passed: boolean; best: number | null; rounds: { n: number; why: string; error: string; control: string; passed: boolean; better: boolean; note: string }[] }
export interface BuildFrame { file: string; label: string; at: number }
export interface Detail extends Run {
  estimate: string;
  concepts: Concept[];
  questions: Question[];
  lessons: Lesson[];
  requirements: { id?: string; text?: string; source?: string }[];
  review: { text?: string; status?: string; reason?: string }[];
  findings: string[];
  loop: Attempt[];
  /** `fields`: the coloured result of every simulation by its step, and when it was last written. */
  runs: (Run & { loop: Attempt[]; activity: Entry[]; fields?: Record<string, number> })[];
  files: string[];
  /** When each 3D file and board drawing was last written. */
  versions: Record<string, number>;
  /** Recorded CAD/CAM/assembly build keyframes for real-time build replay. */
  build_history?: Record<string, BuildFrame[]>;
  changed: string[];
  sweep: Record<string, unknown>[];
  /** What each script computes with, and which numbers of the design it reads. */
  wiring?: Record<string, { tool: string; uses: string[]; evolved?: string[] }>;
  /** Solvers that improve themselves against a fixed reference, trial by trial. */
  evolved?: Evolved[];
  report: string;
}

export const RUNS_URL = API_BASE + "/api/goal-runs";
export const PRINTERS_URL = API_BASE + "/api/printers";
export const fileUrl = (run: string, name: string) => `${RUNS_URL}/${run}/files/${name.split("/").map(encodeURIComponent).join("/")}`;

/** "<= 1.5" -> [1.5]; "between 2 and 4" -> [2, 4]. Words such as "physical test" give no line. */
export { limits } from "@/lib/recording";
export const busy = (status: Status) => status === "queued" || status === "running";

const TONE: Record<string, string> = {
  verified: "text-pass", done: "text-pass", passed: "text-pass",
  partial: "text-warn", waiting: "text-warn", not_verified: "text-warn", needs_physical_test: "text-warn",
  failed: "text-fail", error: "text-fail", running: "text-ink",
};
export const tone = (status: string) => TONE[status] ?? "text-ink-3";
const upper = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
export const DOING: Record<string, string> = { design: "Designing", simulate: "Simulating", verify: "Verifying", audit: "Auditing" };
export const statusLabel = (run: Run) => (run.status === "waiting" ? (run.asks ? "Question" : "Approve") : run.status === "partial" ? "Partly verified" : run.signed_out ? "Signed out" : run.resumes_at ? "Paused" : DOING[run.stage ?? ""] ?? upper(run.stage ?? run.status));

export const checkState = (check: Check) => (check.pass === true ? "passed" : check.pass === null ? "needs_physical_test" : "failed");
export function checkSummary({ checks, status }: Run): { text: string; status: string } {
  const failed = checks.filter((c) => checkState(c) === "failed").length;
  if (failed) return { text: `Fails ${failed} check${failed > 1 ? "s" : ""}`, status: "failed" };
  if (!checks.length) return { text: "No checks yet", status: "queued" };
  // Passing checks are not enough: the independent audit can still reject the work.
  if (status === "failed") return { text: "Fails the audit", status: "failed" };
  if (busy(status)) return { text: "Passes, audit running", status: "queued" };
  const open = checks.filter((c) => c.pass === null).length;
  if (open) return { text: `Passes, ${open} untested`, status: "partial" };
  return status === "partial" ? { text: "Passes, audit has gaps", status: "partial" } : { text: "Passes", status: "verified" };
}

const count = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;
/** What the word for its state leaves out: what fails, what nothing here could test, and how often work was sent back. */
export function runNote({ status, checks, fixes }: Run): string {
  const failed = checks.filter((c) => checkState(c) === "failed").length, open = checks.filter((c) => c.pass === null).length;
  const why = busy(status) || !checks.length ? "" : failed ? `${failed} of ${count(checks.length, "check")} failed` : open ? `${open} untested`
    : status === "failed" ? "audit failed" : status === "partial" ? "audit has gaps" : count(checks.length, "check");
  return [why, fixes ? count(fixes, "fix", "fixes") : ""].filter(Boolean).join(", ");
}
/** A goal in one line: its runs and the fixes in all of them, and what is being worked on right now. */
export function goalNote(runs: Run[]): { count: string; doing: string } {
  const live = runs.filter((r) => busy(r.status)), fixes = runs.reduce((n, r) => n + r.fixes, 0);
  return { count: [count(runs.length, "run"), live.length > 1 ? `${live.length} at work` : "", fixes ? count(fixes, "fix", "fixes") : ""].filter(Boolean).join(", "),
    doing: [...new Set(live.flatMap((r) => r.steps.filter((s) => s.status === "running").map((s) => str(s.title))))].filter(Boolean).join(", ") };
}

/** A saved choice that survives a restart; storage can be blocked, and then it simply is not kept. */
export function useSaved(key: string) {
  const [value, setValue] = useState(() => { try { return localStorage.getItem(key) ?? ""; } catch { return ""; } });
  return [value, (next: string) => { setValue(next); try { localStorage.setItem(key, next); } catch { /* not kept */ } }] as const;
}

/** The same for a value with parts. */
export function useKept<T>(key: string, empty: T) {
  const [text, setText] = useSaved(key);
  let value = empty;
  try { if (text) value = JSON.parse(text) as T; } catch { /* unreadable: start again */ }
  return [value, (next: T) => setText(JSON.stringify(next))] as const;
}

/** The time, by the second while `on`. */
export function useNow(on: boolean) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => { if (!on) return; setNow(Date.now()); const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer); }, [on]);
  return now;
}

/** Poll a JSON endpoint; null until the first answer. When `watchRun` is set, WebSocket updates trigger an immediate refresh. */
export function usePoll<T>(url: string | null, ms: number, watchRun?: string | null) {
  const [state, setState] = useState<{ url: string; data: T } | null>(null);
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    if (!url) return;
    let timer: number | undefined;
    let inflight = false;
    let pending = false;
    const controller = new AbortController();
    const tick = async () => {
      if (inflight) { pending = true; return; }
      inflight = true;
      if (timer !== undefined) { window.clearTimeout(timer); timer = undefined; }
      try {
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok) throw new Error();
        setState({ url, data: (await response.json()) as T });
        setOffline(false);
      } catch {
        if (controller.signal.aborted) { inflight = false; return; }
        setOffline(true);
      }
      inflight = false;
      if (pending) {
        pending = false;
        void tick();
      } else {
        timer = window.setTimeout(() => void tick(), ms);
      }
    };
    void tick();
    let ws: WebSocket | null = null;
    if (watchRun !== undefined && typeof WebSocket !== "undefined") {
      try {
        const base = API_BASE ? new URL(API_BASE) : new URL(window.location.href);
        base.protocol = base.protocol === "https:" ? "wss:" : "ws:";
        base.pathname = "/ws/stream";
        base.search = "";
        ws = new WebSocket(base.toString());
        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(String(ev.data)) as { type?: string; run_id?: string };
            if (msg.type === "goal_run_update" && (!watchRun || msg.run_id === watchRun)) {
              void tick();
            }
          } catch { /* ignore non-JSON frames */ }
        };
      } catch { /* fallback to polling */ }
    }
    return () => { controller.abort(); if (timer !== undefined) window.clearTimeout(timer); ws?.close(); };
  }, [url, ms, watchRun]);
  return [state && state.url === url ? state.data : null, offline] as const;
}

export const post = <T,>(path: string, body: object = {}) => send<T>(RUNS_URL + path, body);

/** The agents on this machine. While `watch` is set, keeps looking, so a finished sign-in shows by itself. */
export function useAgents(watch: boolean) {
  const [agents, setAgents] = useState<Agent[] | null>(null);
  const load = useCallback((fresh: boolean) => fetch(`${API_BASE}/api/agents?fresh=${fresh}`)
    .then((r) => r.json()).then((d: { agents: Agent[] }) => setAgents(d.agents)).catch(() => {}), []);
  useEffect(() => {
    void load(false);
    if (!watch) return;
    const timer = window.setInterval(() => void load(true), 10_000);
    return () => window.clearInterval(timer);
  }, [load, watch]);
  return [agents, load] as const;
}
/** Every model of every ready agent, the short list first. Slow agents join when they have answered. */
export function useModels(agents: Agent[] | null) {
  const [found, setFound] = useState<Record<string, Model[]>>({});
  const ready = (agents ?? []).filter((a) => a.state === "ready").map((a) => a.id).join(" ");
  useEffect(() => {
    let gone = false;
    const ask = (id: string): Promise<void> => fetch(`${API_BASE}/api/agents/${id}/models`).then((r) => r.json())
      .then((d: { models: Model[] }) => setFound((old) => ({ ...old, [id]: d.models })))
      .catch(() => { if (!gone) window.setTimeout(() => void ask(id), 3000); }); // the service was away
    ready.split(" ").filter(Boolean).forEach((id) => void ask(id));
    return () => { gone = true; };
  }, [ready]);
  return useMemo(() => { const all = ready.split(" ").flatMap((id) => found[id] ?? []); return [...all.filter((m) => m.top), ...all.filter((m) => !m.top)]; }, [found, ready]);
}
/** One thing this computer computes with. */
export interface Tool { id: string; label: string; detail: string; full?: string; found: boolean; vendor?: string; backend?: string }
/** The app itself: its version (empty when it runs from its source) and where the goals are kept. */
export interface About { version: string; folder: string }
export interface BenchmarkEvidence {
  schema_version: 2;
  status: "unvalidated" | "incomplete";
  warnings: string[];
  historical_comparisons: number;
  screening?: null | {
    scope: string; counts: Record<string, number>; points: number;
    limits: Record<"lift" | "drag", number>;
    inside_screen: Record<"lift" | "drag" | "both", number>;
    comparisons: {angle: number; lift: number; drag: number}[];
    blockers: string[];
  };
  followup?: null | {
    scope: string;
    counts: Record<string, number>;
    comparisons: {
      angle: number; lift_pct: number; drag_pct: number;
      lift_gci_pct: number | null; drag_gci_pct: number | null;
      lift_gci_passed: boolean; drag_gci_passed: boolean; above_p0: number;
    }[];
    tmr: {
      counts: Record<string, number>;
      alpha0_cd_diff_pct: number; alpha10_cl_diff_pct: number; alpha10_cd_diff_pct: number;
      farfield_delta_lift_pct: number; farfield_delta_drag_pct: number;
      gregory_cp_mae_a0: number; gregory_cp_mae_a10: number;
    };
    transfer: {
      scale: number; limits: Record<"lift" | "drag", number>;
      retrospective_both: number; new_both: number; extension_both: number; failures: number;
      gregory_points: number; gregory_raw_inside: number; gregory_cal_inside: number;
    };
    uncertainty: { partial_only: boolean; max_grit_cd_spread: number; zero_alpha_cl_mean: number };
    handbook_counts: Record<"recorded" | "partial" | "open", number>;
    blockers: string[];
  };
  crosscheck: null | {runs: number; completed: number; both: number};
  campaign: null | {
    source: string;
    scope: string;
    converged: number;
    runs: number;
    gate_counts: Record<string, number>;
    residual_limit: number;
    residual_summary: Record<string, {min: number; max: number; passing: number}>;
    pressure_flags: number;
    max_static_to_inlet_total: number;
    grid_checks_passed: number;
    blockers: string[];
    cases: { alpha_deg: number; metrics: Record<"lift" | "drag", {relative_pct: number | null}> }[];
  };
  suites: {name: string; checks: {
    row: number; metric: string; citation: string; solver: string; reason: string;
    settled: boolean | null; measured: number; reference: number; reference_type: string;
    evidence_type: string; file_state: string;
  }[]}[];
}
export const bench = () => fetch(`${API_BASE}/api/bench`).then((r) => r.json()) as Promise<{
  bench: Tool[]; app: About; validation?: BenchmarkEvidence;
}>;
export const update = () => fetch(`${API_BASE}/api/update`).then((r) => r.json()).then((d: { update: { version: string; url: string } | null }) => d.update);
/** One of the engineering tools that install themselves. done and total are bytes; total is 0 while the size is not known. */
export interface Kit { id: string; title: string; /** What it is for. */ label: string; /** In full: the version, or everything in it. */ name: string; state: "waiting" | "working" | "ready" | "failed" | "unsupported"; done: number; total: number; note: string; /** Megabytes once installed. */ disk: number; /** The version its makers have, when it is newer than this one. */ newer?: string }
export const TOOLBOX_URL = `${API_BASE}/api/toolbox`;
/** Brings the newer versions in. Each one has to pass its test here before it replaces the old one. */
export const updateTools = () => fetch(`${TOOLBOX_URL}/update`, { method: "POST" });
/** "String World and Kelvin": the tools whose makers have something newer. */
export const newer = (tools: Kit[]) => new Intl.ListFormat("en").format(tools.filter((t) => t.newer).map((t) => t.title));
export const coming = (t: Kit) => t.state === "waiting" || t.state === "working";
/** How the installation is going, until it is over. */
export const installing = (tools: Kit[]) => tools.some(coming)
  ? `Setting up tools, ${tools.filter((t) => t.state === "ready").length} of ${tools.filter((t) => t.state !== "unsupported").length}` : "";
export const login = (agent: string) => send<{ opened: boolean }>(`${API_BASE}/api/agents/${agent}/login`, {});

export async function send<T>(url: string, body: object): Promise<T> {
  const response = await fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.message ?? "The request failed.");
  return data as T;
}
