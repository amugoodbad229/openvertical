import { useEffect, useState } from "react";
import { Download } from "@/lib/keyline";
import { API_BASE } from "@/lib/studio";

function useStudy<T>(folder: string) {
  const path = API_BASE + "/artifacts/" + folder + "/";
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch(path + "summary.json", { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error("Missing study");
        return res.json() as Promise<T>;
      })
      .then(setData)
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [path]);
  return { path, data, failed };
}

function Pending({ failed }: { failed: boolean }) {
  return <p role="status" className="p-6 text-sm text-ink-2">{failed ? "This saved study could not load." : "Loading saved study…"}</p>;
}

function Header({ title, note }: { title: string; note: string }) {
  return <header>
    <p className="ov-kicker mb-2">REFERENCE STUDY</p>
    <h1 className="text-2xl font-semibold tracking-tight text-ink">{title}</h1>
    <p className="mt-2 text-sm text-ink-2">{note}</p>
  </header>;
}

function ModeButtons<T extends string>({ choices, selected, choose }: { choices: readonly T[]; selected: T; choose: (s: T) => void }) {
  return <div role="group" aria-label="Study stages" className="flex flex-wrap gap-2">
    {choices.map((mode) => <button key={mode} type="button" aria-pressed={selected === mode} onClick={() => choose(mode)}
      className={"rounded border px-3 py-2 text-xs " + (selected === mode ? "border-line-strong bg-surface-3 text-ink" : "border-line text-ink-2 hover:bg-surface-2")}>{mode}</button>)}
  </div>;
}

interface Audit { violations: number; unconnected_items: number; exit_code: number }
interface Board {
  width_mm: number; height_mm: number; components: number; nets: string[]; tracks: number;
  before_route: Audit; after_route: Audit; open_trace_control: Audit; short_control: Audit;
  cutoff_hz: number; resistor_ohm: number; capacitor_nf: number;
}
const pcbModes = ["Circuit", "Placement", "Routed board", "Test suite"] as const;

function Circuit() {
  return <svg viewBox="0 0 710 290" role="img" aria-label="Two independent RC low-pass channels from input through one kilo-ohm, with 100 nanofarads to ground."
    className="w-full text-ink-2">
    {["A", "B"].map((channel, i) => {
      const y = 59 + i * 119;
      return <g key={channel} transform={`translate(0 ${y})`} fill="none" stroke="currentColor" strokeWidth="2">
        <circle cx="88" cy="0" r="4" /><path d="M92 0h110m108 0h256" /><circle cx="570" cy="0" r="4" />
        <rect x="202" y="-11" width="108" height="22" rx="2" />
        <circle cx="429" cy="0" r="4" fill="currentColor" /><path d="M429 0v30m-17 0h34m-34 10h34m-17 0v20m-11 0h22m-15 6h8m-6 6h4" />
        <g fill="currentColor" stroke="none" fontSize="15">
          <text x="42" y="-15">IN {channel}</text><text x="538" y="-15">OUT {channel}</text>
          <text x="224" y="-19">1 kΩ</text><text x="456" y="39">100 nF</text>
        </g>
      </g>;
    })}
  </svg>;
}

export function PcbFilterStudy() {
  const { path, data, failed } = useStudy<Board>("pcb_filter");
  const [mode, setMode] = useState<(typeof pcbModes)[number]>("Circuit");
  if (!data) return <Pending failed={failed} />;
  return <section className="flex-1 overflow-y-auto p-5 md:p-7">
    <div className="mx-auto max-w-5xl space-y-5">
      <Header title="Dual-channel sensor filter" note="Create a passive filter board, place the footprints, route the nets, and test known faults." />
      <ModeButtons choices={pcbModes} selected={mode} choose={setMode} />
      {mode === "Circuit" ? <figure className="rounded-lg border border-line bg-surface-1 p-4">
        <Circuit />
        <figcaption className="text-xs text-ink-3">Nominal single-pole cutoff: {(data.cutoff_hz / 1000).toFixed(2)} kHz per channel, calculated for an unloaded output.</figcaption>
      </figure> : null}
      {mode === "Placement" || mode === "Routed board" ? <figure className="rounded-lg border border-line bg-surface-1 p-4">
        <img src={path + (mode === "Placement" ? "placed.svg" : "routed.svg")} alt={mode === "Placement" ? "Unrouted PCB footprints" : "Routed PCB copper and footprints"}
          className="ov-study-view mx-auto block aspect-[4/3] max-h-[470px] w-full rounded object-contain p-4" />
        <figcaption className="mt-3 text-xs text-ink-3">{data.width_mm} × {data.height_mm} mm · {data.components} footprints · {data.nets.length} nets · {mode === "Placement" ? data.before_route.unconnected_items + " open connections" : data.tracks + " track segments"}</figcaption>
      </figure> : null}
      {mode === "Test suite" ? <div className="overflow-x-auto rounded-lg border border-line bg-surface-1 p-4">
        <table className="w-full min-w-100 text-left text-xs">
          <thead><tr className="border-b border-line text-ink-3"><th className="p-3">Case</th><th>Rule violations</th><th>Open connections</th></tr></thead>
          <tbody>
            {([[ "Placement only", data.before_route],["Routed board",data.after_route],["Removed output trace",data.open_trace_control],["Copper bridge",data.short_control]] as const).map(([label, audit]) => (
              <tr key={label} className="border-b border-line last:border-0"><td className="p-3">{label}</td><td>{audit.violations}</td><td>{audit.unconnected_items}</td></tr>
            ))}
          </tbody>
        </table>
        <p className="mt-3 text-xs text-ink-3">Known faults were introduced in disposable copies. The routed design is not a fabrication or bench-test sign-off.</p>
      </div> : null}
      <div className="flex flex-wrap items-center gap-5 text-xs">
        <a href={path + "dual_rc_project.zip"} download className="inline-flex items-center gap-1.5 underline"><Download className="size-3.5" /> Download PCB project</a>
        <a href={path + "kelvin_drc.json"} download className="underline">Design-rule report</a>
        <a href={path + "short_drc.json"} download className="underline">Short-circuit test report</a>
      </div>
    </div>
  </section>;
}

interface Sand {
  particles: number; frame_count: number; simulation_s: number; grid_axis: number;
  width_90_initial_m: number; width_90_final_m: number;
  height_p95_initial_m: number; height_p95_final_m: number;
}
const sandModes = ["Replay", "Initial and final"] as const;

export function GranularStudy() {
  const { path, data, failed } = useStudy<Sand>("granular_study");
  const [mode, setMode] = useState<(typeof sandModes)[number]>("Replay");
  if (!data) return <Pending failed={failed} />;
  return <section className="flex-1 overflow-y-auto p-5 md:p-7">
    <div className="mx-auto max-w-5xl space-y-5">
      <Header title="Dry sand column collapse" note="A frictional granular material spreads under gravity and settles on a fixed floor. These points are continuum samples, not individual grains." />
      <ModeButtons choices={sandModes} selected={mode} choose={setMode} />
      {mode === "Replay" ?
        <video controls loop muted playsInline preload="metadata" poster={path + "initial.png"} src={path + "replay.mp4"}
          aria-label="Slowed replay of a simulated dry sand column collapse" className="ov-study-view block w-full rounded-lg border border-line" /> :
        <div className="grid gap-3 sm:grid-cols-2">
          <img src={path + "initial.png"} alt="Initial vertical sand column" className="w-full rounded-lg border border-line" />
          <img src={path + "final.png"} alt="Final spread of the granular pile" className="w-full rounded-lg border border-line" />
        </div>}
      <dl className="grid gap-3 rounded-lg border border-line bg-surface-1 p-4 text-xs sm:grid-cols-3">
        <div><dt className="text-ink-3">Samples and grid</dt><dd className="mt-1 text-sm">{data.particles.toLocaleString()} · {data.grid_axis}³</dd></div>
        <div><dt className="text-ink-3">Middle-90% width</dt><dd className="mt-1 text-sm">{(data.width_90_initial_m * 100).toFixed(1)} → {(data.width_90_final_m * 100).toFixed(1)} cm</dd></div>
        <div><dt className="text-ink-3">95th-percentile height above floor</dt><dd className="mt-1 text-sm">{(data.height_p95_initial_m * 100).toFixed(1)} → {(data.height_p95_final_m * 100).toFixed(1)} cm</dd></div>
      </dl>
      <p className="text-xs text-ink-3">{data.simulation_s.toFixed(3)} s of simulated time. Slowed playback, not a bench experiment.</p>
    </div>
  </section>;
}

interface Contact { peak_contacts: number; sphere_final_m: number; block_final_m: number; trace: number[][] }
export function RigidContactStudy() {
  const { data, failed } = useStudy<Contact>("newton_contact");
  if (!data) return <Pending failed={failed} />;
  return <section className="flex-1 overflow-y-auto p-5 md:p-7">
    <div className="mx-auto max-w-4xl space-y-5">
      <Header title="Rigid-body contact" note="Drop a sphere and a block onto a plane. Check whether the two bodies settle at their expected heights." />
      <figure className="ov-study-view rounded-lg border border-line p-4">
        <svg viewBox="0 0 680 280" role="img" aria-label="Sphere and block center height decrease over time and settle above the floor" className="w-full text-ink-2">
          {[0,.2,.4,.6].map((h) => <g key={h}><line x1="60" x2="660" y1={236-h*298} y2={236-h*298} stroke="currentColor" opacity=".16" /><text x="15" y={240-h*298} fill="currentColor" fontSize="13">{h.toFixed(1)} m</text></g>)}
          <text x="60" y="258" fill="currentColor" fontSize="13">0 s</text><text x="636" y="258" fill="currentColor" fontSize="13">2 s</text>
          {[1,2].map((j) => <polyline key={j} points={data.trace.map((row) => `${60+300*row[0]},${236-298*row[j]}`).join(" ")}
            fill="none" stroke={j === 1 ? "var(--chart-line-primary)" : "var(--chart-line-secondary)"}
            strokeDasharray={j === 2 ? "6 4" : undefined} strokeWidth="2.5" />)}
        </svg>
        <figcaption className="text-xs text-ink-3">Sphere (solid): {(100*data.sphere_final_m).toFixed(1)} cm · Block (dashed): {(100*data.block_final_m).toFixed(1)} cm · Peak contact points: {data.peak_contacts}</figcaption>
      </figure>
    </div>
  </section>;
}
