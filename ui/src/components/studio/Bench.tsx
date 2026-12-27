import { useEffect, useRef, useState, type ComponentType, type ReactNode } from "react";
import { Team } from "@/components/studio/Team";
import { bench, login, update, type About, type Agent, type BenchmarkEvidence, type By, type Kit, type Tool } from "@/lib/api";
import { playBar, playToy, themeFor } from "@/lib/clikit";
import { CardChip, ChevronLeft, ChevronRight, CircleAlert, Check, Cpu, Laptop, Loader2, Monitor, X } from "@/lib/keyline";

const PARTS: Tool[] = [["os", "System"], ["cpu", "Processor"], ["gpu", "Graphics"], ["ram", "Memory"]].map(([id, label]) => ({ id, label, detail: "", found: false }));
const small = "rounded-lg px-[11px] py-1.5 text-xs font-medium ";
const ICONS: Record<string, ComponentType<{ size?: number; className?: string }>> = { os: Laptop, cpu: Cpu, gpu: Monitor, ram: CardChip };

/** An agent's own logo. The desktop app draws the same files. */
export function Logo({ id, className }: { id: string; className: string }) {
  return <img src={`/agents/${id}.svg`} alt="" className={"shrink-0 object-contain " + className} />;
}

const OWN: Record<string, string> = { claude: "anthropic", codex: "openai", agy: "google", dsh: "deepseek" };
/** The logo of the company that makes the model, or of the agent when the company is not known. */
export function Maker({ by, agent, className }: { by: By; agent: string; className: string }) {
  const maker = by.maker ?? OWN[agent];
  return maker ? <img src={`/makers/${maker}.svg`} alt="" className={"shrink-0 object-contain " + className} /> : <Logo id={agent} className={className} />;
}

/** The agents that worked here, stacked left-to-right with the latest bright and on top to the right. Under the pointer they step aside. */
export function Crew({ ids, compact = false }: { ids: string[]; compact?: boolean }) {
  const ordered = [...ids].reverse();
  return <span className={(compact ? "ov-crew-sm" : "ov-crew") + " flex shrink-0 items-center"}>{ordered.map((id, i) => {
    const { label } = LOOKING.find((a) => a.id === id) ?? { label: id };
    const latest = i === ordered.length - 1;
    return <img key={id} src={`/agents/${id}.svg`} alt={label} title={label} style={{ zIndex: i + 1 }}
      className={(compact ? "size-4 " : "size-[22px] ") + "shrink-0 object-contain " + (latest ? "opacity-100" : "opacity-55")} />;
  })}</span>;
}

const LOOKING: Agent[] = Object.entries({ claude: "Claude Code", codex: "Codex", opencode: "OpenCode", pi: "Pi", agy: "Antigravity", dsh: "DeepSeek" })
  .map(([id, label]) => ({ id, label, state: "looking", install: "", command: "" }));

/** One part of the screen: its name on the left, its rows on the right. */
function Band({ name, children }: { name: string; children: ReactNode }) {
  return <section className="grid gap-x-8 border-t border-line py-2 sm:grid-cols-[120px_minmax(0,1fr)]"><h2 className="text-[13px] leading-9 text-ink-3">{name}</h2><ul className="min-w-0">{children}</ul></section>;
}
const row = "flex h-9 items-center gap-3 text-sm";
const spinner = <Loader2 size={14} className="animate-spin text-ink-3" />;
const Done = ({ name }: { name: string }) => <span role="img" aria-label={name} className="ov-land flex size-[18px] items-center justify-center rounded-full bg-pass/15 text-pass"><Check size={11} /></span>;

function AgentRow({ agent }: { agent: Agent }) {
  const [note, setNote] = useState("");
  const { id, label, state } = agent, missing = state === "missing";
  const signIn = () => login(id)
    .then((r) => setNote(r.opened ? "Finish signing in in the new window." : `Run "${agent.command}" in a terminal to sign in.`))
    .catch((e: Error) => setNote(e.message));
  return <li>
    <div className={row + (missing ? " text-ink-4" : "")}><Logo id={id} className={"size-5 " + (missing ? "opacity-40 grayscale" : "")} /><span className="flex-1 font-medium">{label}</span>
      {state === "looking" ? spinner : state === "ready" ? <Done name={`${label} is ready`} />
        : missing ? <a className={small + "border border-line-strong text-ink-2 hover:bg-surface-3"} href={agent.install} target="_blank" rel="noreferrer" aria-label={`Install ${label}`}>Install</a>
          : <button type="button" className={small + "bg-ink text-ground hover:bg-ink-2"} aria-label={`Sign in to ${label}`} onClick={() => void signIn()}>Sign in</button>}</div>
    {note && state !== "ready" && <p role="status" className="pb-2 pl-8 text-xs text-ink-3">{note}</p>}
  </li>;
}

/** One tool of the toolbox. A line under its name fills while it arrives. */
function ToolCell({ tool: t }: { tool: Kit }) {
  const known = t.done < t.total; // when all of it has arrived it is still unpacked
  const part = t.state === "ready" ? 1 : t.state === "working" && known ? t.done / t.total : 0;
  return <li className="h-12" title={t.note ? `${t.name}: ${t.note}` : t.name}>
    <div className={"flex h-10 items-center gap-1.5 text-[13px] " + (t.state === "ready" ? "" : "text-ink-3")}><span className="min-w-0 flex-1 leading-tight"><span className="block truncate">{t.title}</span><span className="block truncate text-[11px] text-ink-4">{t.label}</span></span>
      {t.state === "ready" ? <Done name={`${t.title} is ready`} /> : t.state === "failed" ? <CircleAlert size={14} className="text-warn" /> : t.state === "unsupported" ? <X size={14} className="text-ink-4" />
        : t.state === "working" && (known ? <span className="font-mono text-[11px]">{Math.round(part * 100)}%</span> : spinner)}</div>
    <div className="h-0.5 overflow-hidden rounded-full bg-surface-3">{t.state === "working" && !known ? <div className="ov-sweep h-full" />
      : <div className={"h-full transition-[width] duration-500 " + (t.state === "ready" ? "bg-pass/70" : "bg-copper")} style={{ width: `${part * 100}%` }} />}</div>
  </li>;
}

/** Compact one-by-one OpenVertical x cli-kit animated showcase for the Toolbox band. */
function ToolboxStage({ kit, onExpand }: { kit: Kit[]; onExpand: () => void }) {
  const [pick, setPick] = useState<number | null>(null);
  const [slot, setSlot] = useState(0);
  const toyRef = useRef<HTMLCanvasElement>(null);
  const barRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    if (pick !== null || kit.length <= 1) return;
    const id = window.setInterval(() => setSlot((n) => (n + 1) % kit.length), 3600);
    return () => window.clearInterval(id);
  }, [pick, kit.length]);

  const workingIdx = kit.findIndex((t) => t.state === "working");
  const idx = kit.length ? (pick !== null ? pick % kit.length : workingIdx >= 0 ? workingIdx : slot % kit.length) : 0;
  const t = kit[idx];
  const known = t ? t.done < t.total : false;
  const part = t && t.state === "working" && known ? t.done / t.total : null;

  useEffect(() => (toyRef.current && t ? playToy(toyRef.current, t.id, t.state === "working") : undefined), [t?.id, t?.state]);
  useEffect(() => (barRef.current && t ? playBar(barRef.current, t.id, t.state, part) : undefined), [t?.id, t?.state, part]);

  if (!t) return <li className={row}>{spinner}</li>;
  const theme = themeFor(t.id);
  const readyCount = kit.filter((x) => x.state === "ready").length;
  const disk = (kit.reduce((sum, x) => sum + x.disk, 0) / 1000).toFixed(1);
  return <>
    <li className="rounded-xl border border-line bg-surface-1 p-3">
      <div className="flex items-center gap-2">
        {t.state === "ready" ? <Done name={`${t.title} is ready`} /> : t.state === "failed" ? <CircleAlert size={14} className="text-warn" /> : spinner}
        <div className="min-w-0 flex-1 leading-tight">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm font-semibold">{t.title}</span>
            <span className="truncate font-mono text-[10.5px] text-ink-4">{theme.tag}</span>
          </div>
          <span className="block truncate text-[11.5px] text-ink-3">{t.label}</span>
        </div>
        <span className="font-mono text-[11px] text-ink-4">{String(idx + 1).padStart(2, "0")}/{String(kit.length).padStart(2, "0")}</span>
        <button type="button" aria-label="Previous tool" onClick={() => setPick((idx + kit.length - 1) % kit.length)} className="flex size-[22px] items-center justify-center rounded-md bg-surface-2 text-ink-2 hover:bg-surface-3"><ChevronLeft size={11} /></button>
        <button type="button" aria-label="Next tool" onClick={() => setPick((idx + 1) % kit.length)} className="flex size-[22px] items-center justify-center rounded-md bg-surface-2 text-ink-2 hover:bg-surface-3"><ChevronRight size={11} /></button>
      </div>
      <div className="mt-2.5 flex flex-wrap items-center gap-3.5">
        <div className="rounded-lg border border-line bg-ground px-2 py-1.5">
          <canvas ref={toyRef} className="block h-[46px] w-[264px]" />
        </div>
        <div className="min-w-[160px] flex-1">
          <div className="mb-1.5 flex items-center justify-between font-mono text-[11px]">
            <span className={t.state === "ready" ? "text-pass" : t.state === "working" ? "text-copper" : "text-ink-3"}>
              {t.state === "ready" ? "Ready" : t.state === "working" ? (part !== null ? `${Math.round(part * 100)}%` : "Installing") : t.state}
            </span>
            <span className="text-[10px] text-ink-4">{t.state === "working" ? "cli-kit live" : "verified"}</span>
          </div>
          <canvas ref={barRef} className="block h-3 w-full" />
        </div>
      </div>
    </li>
    <li className="flex items-center gap-2.5 pt-2">
      <div className="flex flex-1 items-center gap-1">
        {kit.map((item, i) => {
          const on = i === idx;
          return <button key={item.id} type="button" title={`${item.title}: ${item.label}`} onClick={() => setPick(i)}
            className="h-1.5 rounded-full transition-all duration-200"
            style={{ width: on ? 22 : 8, backgroundColor: on ? (item.state === "working" ? "#e08456" : themeFor(item.id).accent) : item.state === "ready" ? "rgba(74,222,128,0.45)" : "rgba(255,255,255,0.12)" }} />;
        })}
      </div>
      <span className="text-[11.5px] text-ink-4">{readyCount}/{kit.length} ready · {disk} GB</span>
      <button type="button" onClick={onExpand} className="rounded-md px-2 py-0.5 text-[11.5px] text-ink-3 hover:bg-surface-2">All {kit.length}</button>
    </li>
  </>;
}

function Evidence({ data }: { data?: BenchmarkEvidence }) {
  if (data?.schema_version !== 2) return <li className="py-2 text-xs text-ink-3">Evidence unavailable</li>;
  const study = data.campaign;
  const screening = data.screening;
  const followup = data.followup;
  const percent = (n: number | null) => n == null ? "—" : (n > 0 ? "+" : "") + n.toFixed(2) + "%";
  const gciText = (v: number | null, ok: boolean) => v == null ? "—" : `${v.toFixed(2)}%${ok ? "" : " !"}`;
  return <li className="py-2 text-xs leading-relaxed text-ink-2">
    <details>
      <summary className="cursor-pointer text-[13px] text-ink">
        {data.status === "incomplete" ? "Incomplete evidence" : "Experimental validation pending"}
      </summary>
      <p className="my-2">No industrial certification. These saved checks apply only to the stated conditions.</p>
      {data.warnings.map(w => <p key={w} role="alert" className="text-warn">{w}</p>)}
      {followup && <section className="my-3 border-b border-line pb-3">
        <h3 className="font-medium text-ink">NACA 0012 · Verification, code check &amp; uncertainty follow-up</h3>
        <p className="my-1">Low-Mach SU2 · Mach 0.30 · Re 6 million · 5 angles × 3 grids</p>
        <p>{followup.counts.converged}/{followup.counts.cases} cases passed all numerical gates.
          {" "}{followup.counts.pressure_flags}/{followup.counts.cases} pressure overshoots above p₀.
          {" "}{followup.counts.mesh_studies_passed}/{followup.counts.mesh_studies_total} GCI checks ≤ 1.5%.</p>
        <details className="my-2">
          <summary className="cursor-pointer">Finest-grid error &amp; 3-grid GCI by angle</summary>
          <table className="mt-1 w-full text-right tabular-nums">
            <thead><tr><th className="text-left">Angle</th><th>Lift err</th><th>Lift GCI</th><th>Drag err</th><th>Drag GCI</th></tr></thead>
            <tbody>{followup.comparisons.map(p => <tr key={p.angle} className="border-t border-line">
              <td className="py-1 text-left">{p.angle}°</td>
              <td>{percent(p.lift_pct)}</td><td>{gciText(p.lift_gci_pct, p.lift_gci_passed)}</td>
              <td>{percent(p.drag_pct)}</td><td>{gciText(p.drag_gci_pct, p.drag_gci_passed)}</td>
            </tr>)}</tbody>
          </table>
        </details>
        <p className="font-medium text-ink">NASA TMR 2DN00 code verification · Mach 0.15 · 500c</p>
        <p>{followup.tmr.counts.converged}/{followup.tmr.counts.cases} converged.
          {" "}α=0° CD {percent(followup.tmr.alpha0_cd_diff_pct)} vs CFL3D;
          {" "}α=10° CL {percent(followup.tmr.alpha10_cl_diff_pct)}, CD {percent(followup.tmr.alpha10_cd_diff_pct)} vs Diskin et al.
          {" "}Gregory Cp MAE {followup.tmr.gregory_cp_mae_a0.toFixed(3)} (0°) / {followup.tmr.gregory_cp_mae_a10.toFixed(3)} (10°).</p>
        <p className="mt-1 font-medium text-ink">XFOIL transfer &amp; out-of-facility falsification</p>
        <p>Ladson (×{followup.transfer.scale.toFixed(4)} lift only): {followup.transfer.retrospective_both}/15 retrospective,
          {" "}{followup.transfer.new_both}/38 new, {followup.transfer.extension_both}/12 extension ({followup.transfer.failures} failures).
          {" "}Gregory &amp; O&apos;Reilly NPL tunnel: {followup.transfer.gregory_raw_inside}/{followup.transfer.gregory_points} raw vs
          {" "}{followup.transfer.gregory_cal_inside}/{followup.transfer.gregory_points} Ladson-scaled (facility-specific).</p>
        <p className="mt-1 text-ink-3">NASA-STD-7009B inventory: {followup.handbook_counts.recorded} recorded,
          {" "}{followup.handbook_counts.partial} partial, {followup.handbook_counts.open} open.
          {" "}Partial RSS uncertainty only (max cross-grit ΔCD {followup.uncertainty.max_grit_cd_spread.toFixed(5)}).</p>
        <details className="mt-1">
          <summary className="cursor-pointer">Remaining blockers</summary>
          <ul className="list-disc pl-4 text-ink-3">{followup.blockers.map(b => <li key={b}>{b}</li>)}</ul>
        </details>
      </section>}
      {screening && <section className="my-3 border-b border-line pb-3">
        <h3 className="font-medium text-ink">NACA 0012 · Baseline screening (retained)</h3>
        <p className="my-1">Revised SU2 · Mach 0.30 · Re 6 million</p>
        <p>{screening.counts.equations}/{screening.counts.angles} angles met all equation limits on the first grid.
          {" "}{screening.counts.stationarity}/{screening.counts.angles} had stable forces.
          {" "}{screening.counts.pressure_flags} had pressure warnings.</p>
        <p>{screening.counts.mesh_studies}/2 mesh checks passed at 2.06°. Other angles used one grid.</p>
        <details className="my-2">
          <summary className="cursor-pointer">First-grid error against the tunnel</summary>
          <table className="mt-1 w-full text-right tabular-nums">
            <thead><tr><th className="text-left">Angle</th><th>Lift</th><th>Drag</th></tr></thead>
            <tbody>{screening.comparisons.map(p => <tr key={p.angle} className="border-t border-line">
              <td className="py-1 text-left">{p.angle}°</td><td>{percent(p.lift)}</td><td>{percent(p.drag)}</td>
            </tr>)}</tbody>
          </table>
        </details>
        <p className="font-medium text-ink">XFOIL · Mach 0.15 · NASA Table XI</p>
        <p>Within provisional absolute limits, {screening.inside_screen.lift}/{screening.points} for lift
          {" "}(±{screening.limits.lift}) and {screening.inside_screen.drag}/{screening.points} for drag
          {" "}(±{screening.limits.drag}).</p>
        <details className="mt-1">
          <summary className="cursor-pointer">Limits on use</summary>
          <ul className="list-disc pl-4 text-ink-3">{screening.blockers.map(b => <li key={b}>{b}</li>)}</ul>
        </details>
      </section>}
      {study && <>
        <h3 className="mt-3 font-medium text-ink">Original baseline · {study.cases.length} angles · {study.runs} GPU runs</h3>
        <p>{study.source}</p>
        <p className="mt-1">{study.converged}/{study.runs} passed the numerical checks. {study.gate_counts.force_stationarity}/{study.runs} had stable forces. {study.grid_checks_passed}/{study.cases.length * 2} mesh checks passed.</p>
        <details className="my-2">
          <summary className="cursor-pointer">{study.gate_counts.equations}/{study.runs} met all five equation limits</summary>
          <table className="my-2 w-full text-right tabular-nums">
            <caption className="pb-1 text-left text-ink-3">Peak residual relative to iteration 50 · target below {study.residual_limit}</caption>
            <thead><tr><th className="text-left">Equation</th><th>Minimum</th><th>Maximum</th><th>Met</th></tr></thead>
            <tbody>{Object.entries(study.residual_summary).map(([key, item]) => <tr key={key} className="border-t border-line">
              <td className="py-1 text-left">{key === "sa" ? "SA turbulence" : key.replace("_", " ")}</td>
              <td>{item.min.toPrecision(3)}</td><td>{item.max.toPrecision(3)}</td><td>{item.passing}</td>
            </tr>)}</tbody>
          </table>
          <p>In {study.pressure_flags} final states, static pressure exceeded inlet total pressure.
            {" "}Largest excess {Math.max(0, (study.max_static_to_inlet_total - 1) * 100).toFixed(3)}%.
            {" "}This flags cells for inspection.</p>
        </details>
        <table className="my-2 w-full text-right tabular-nums">
          <caption className="pb-1 text-left text-ink-3">Finest grid relative to the wind tunnel · diagnostic only</caption>
          <thead><tr><th className="text-left">Angle</th><th>Lift</th><th>Drag</th></tr></thead>
          <tbody>{study.cases.map(p => <tr key={p.alpha_deg} className="border-t border-line">
            <td className="py-1 text-left">{p.alpha_deg}°</td>
            <td>{percent(p.metrics.lift.relative_pct)}</td><td>{percent(p.metrics.drag.relative_pct)}</td>
          </tr>)}</tbody>
        </table>
        {data.crosscheck && <p className="my-2">
          SU2 completed {data.crosscheck.completed}/{data.crosscheck.runs} runs on the same grids.
          {" "}{data.crosscheck.both}/{data.crosscheck.runs} met both its force and residual checks.
          Each solver uses a separate monitor.
        </p>}
        <ul className="mb-3 list-disc pl-4 text-ink-3">{study.blockers.map(b => <li key={b}>{b}</li>)}</ul>
      </>}
      <p className="mb-1 font-medium text-ink">{data.historical_comparisons} historical comparisons · unscored</p>
      {data.suites.map(group => <details key={group.name} className="border-t border-line py-1">
        <summary className="cursor-pointer">{group.name}</summary>
        {group.checks.map(c => <article key={c.row} className="my-2 break-words pl-3">
          <h4 className="font-medium text-ink">{c.metric}</h4>
          <p>{c.solver} · {Number(c.measured.toPrecision(6))} vs {c.reference} · {c.settled === null ? "settlement unknown" : c.settled ? "settled" : "unsettled"}</p>
          <p>{c.reason}</p>
          <p className="text-ink-3">{c.citation} · {c.reference_type} · {c.evidence_type} · {c.file_state}</p>
        </article>)}
      </details>)}
    </details>
  </li>;
}

/** Who does the engineering and what this computer computes with. Every start opens here, and later it holds the settings. */
export function Bench({ offline, tools: kit, progress, agents, goals, first, onClose }: { offline: boolean; tools: Kit[]; progress: string; agents: Agent[] | null; goals: boolean; first: boolean; onClose: () => void }) {
  const [tools, setTools] = useState<Tool[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [about, setAbout] = useState<About>(), [newer, setNewer] = useState<Awaited<ReturnType<typeof update>>>(null);
  const [evidence, setEvidence] = useState<BenchmarkEvidence>();
  useEffect(() => { void bench().then((d) => { setTools(d.bench); setAbout(d.app); setEvidence(d.validation); }).catch(() => {}); void update().then(setNewer).catch(() => {}); }, []);
  const failed = kit.find((t) => t.state === "failed");
  const ready = agents?.filter((a) => a.state === "ready").length ?? 0;
  const [bright, muted] = !agents ? ["Meet your team.", offline ? "Waiting for the service." : "Finding your agents."]
    : ready ? ["Your team is ready.", `${ready} agent${ready > 1 ? "s" : ""} connected.`] : ["Connect an agent.", "Use your own subscription."];
  return (
    <div role="dialog" aria-modal="true" aria-label={first ? "Your bench" : "Settings"} className="ov-fade-in fixed inset-0 z-50 flex overflow-y-auto bg-ground p-6">
      <div className="m-auto w-full max-w-[672px]">
        {first ? <><Team scene={ready ? "found" : "looking"} size={60} />
          <h1 role="status" className="mb-4 mt-5 text-center text-2xl font-semibold tracking-tight">{bright} <span className="text-ink-4">{muted}</span></h1></>
          : <h1 className="mb-4 text-2xl font-semibold tracking-tight">Settings</h1>}
        <Band name="Agents"><li><ul className="grid gap-x-6 sm:grid-cols-2">{[...(agents ?? LOOKING)].sort((a, b) => Number(a.state === "missing") - Number(b.state === "missing")).map((a) => <AgentRow key={a.id} agent={a} />)}</ul></li></Band>
        <Band name="This computer"><li className="flex h-9 items-center gap-2.5 overflow-hidden text-[12.5px]">
          {(tools.length ? tools.filter((t) => ICONS[t.id]) : PARTS).map((t, idx) => {
            const Mark = ICONS[t.id];
            const shrink = t.id === "cpu" || t.id === "gpu";
            return <span key={t.id} title={t.full || `${t.label}: ${t.detail}`} className={"flex items-center gap-1.5 " + (shrink ? "min-w-0 shrink" : "shrink-0")}>
              {idx > 0 && <span aria-hidden className="mr-1 h-3 w-px shrink-0 bg-line" />}
              <Mark size={14} className="shrink-0 text-ink-3" />
              {!t.detail ? spinner : <span className={"truncate " + (t.id === "gpu" && t.found ? "text-ink" : "text-ink-2")}>{t.detail}</span>}
            </span>;
          })}
        </li></Band>
        <Band name="Toolbox">
          {expanded ? <>
            <div className="grid gap-x-6 sm:grid-cols-2">{kit.length ? kit.map((t) => <ToolCell key={t.id} tool={t} />) : <li className={row}>{spinner}</li>}</div>
            {!!kit.length && <li className="flex items-center justify-between pb-1 pt-1 text-xs text-ink-4">
              <span>{(kit.reduce((sum, t) => sum + t.disk, 0) / 1000).toFixed(1)} GB on disk. Removed on uninstall.</span>
              <button type="button" onClick={() => setExpanded(false)} className="rounded-md px-2 py-0.5 text-[11.5px] text-ink-3 hover:bg-surface-2">Animated view</button>
            </li>}
          </> : <ToolboxStage kit={kit} onExpand={() => setExpanded(true)} />}
          {failed && <p role="alert" className="pb-1 pt-2 text-xs text-warn">{failed.title} could not be set up: {failed.note} Retrying every five minutes.</p>}
        </Band>
        {!first && <Band name="Benchmarks"><Evidence data={evidence} /></Band>}
        {!first && about && <Band name="OpenVertical">
          <li className={row}><span className="flex-1">Version</span>{newer ? <a className={small + "bg-ink text-ground hover:bg-ink-2"} href={newer.url} target="_blank" rel="noreferrer">Get {newer.version}</a> : <span className="text-[13px] text-ink-3">{about.version || "From source"}</span>}</li>
          <li className={row}><span className="flex-1">Your goals</span><span className="min-w-0 truncate text-[13px] text-ink-3" title={about.folder}>{about.folder}</span></li>
        </Band>}
        <div className="flex items-center gap-2 border-t border-line pt-5">
          <p role="status" className="flex flex-1 items-center gap-2.5 text-xs text-ink-3">{progress && <>{spinner}{progress}</>}</p>
          {/* Results stay readable without an agent. With no goals yet there would be nothing to see. */}
          {!ready && goals && <button type="button" onClick={onClose} className="h-9 rounded-full px-4 text-xs font-medium text-ink-2 hover:bg-surface-3">View goals</button>}
          <button type="button" autoFocus disabled={!ready} onClick={onClose} className="h-9 rounded-full bg-ink px-[22px] text-xs font-medium text-ground hover:bg-ink-2 disabled:opacity-35">{first ? "Start" : "Done"}</button>
        </div>
      </div>
    </div>
  );
}
