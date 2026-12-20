import { Component, Suspense, useEffect, useState, type ReactNode } from "react";
import { Canvas } from "@react-three/fiber";
import { Bounds, Center, OrbitControls, useGLTF } from "@react-three/drei";
import { Download } from "@/lib/keyline";
import { API_BASE } from "@/lib/studio";

const root = API_BASE + "/artifacts/mounting_tab/";
const modes = ["CAD", "Structural FEA", "Airflow", "Magnetic field"] as const;
type Mode = (typeof modes)[number];
interface Report {
  geometry: { volume_mm3: number; step_sha256: string };
  fea: { tetrahedra: number; tip_mm: number; p95_stress_mpa: number; mesh_change_pct: number; reaction_n: number; load_n: number };
  airflow: { cells: number; peak_m_s: number; inlet_m_s: number; continuity_global: number; converged: boolean };
  magnetics: { probe_mt: number; dipole_delta_pct: number; polarization_t: number };
}

class CadFallback extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed
      ? <p className="p-6 text-sm text-ink-2">3D preview unavailable. Download the STEP file to inspect the part.</p>
      : this.props.children;
  }
}

function Part() {
  const { scene } = useGLTF(root + "mounting_tab.glb");
  return <primitive object={scene} />;
}

export function MountingTabStudy() {
  const [mode, setMode] = useState<Mode>("CAD");
  const [report, setReport] = useState<Report | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    fetch(root + "study.json", { signal: abort.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Study not available");
        return response.json() as Promise<Report>;
      })
      .then(setReport)
      .catch(() => { if (!abort.signal.aborted) setFailed(true); });
    return () => abort.abort();
  }, []);

  if (!report) {
    return <div role="status" className="p-6 text-sm text-ink-2">
      {failed ? "No saved mounting-tab study. Run the reference study from the README to generate it." : "Loading the mounting-tab study…"}
    </div>;
  }

  const checks = {
    CAD: {
      file: null, alt: "",
      setup: "One B-rep solid, 50 × 18 × 16 mm overall. The exported STEP was reopened and checked against the preview mesh.",
      values: [["Solid volume", report.geometry.volume_mm3.toFixed(0) + " mm³"], ["STEP fingerprint", report.geometry.step_sha256.slice(0, 12)]],
    },
    "Structural FEA": {
      file: "fea.png", alt: "Von Mises stress across the mounting tab under a downward load",
      setup: "Aluminum, linear elasticity. Left face fixed; a downward load is distributed over the right face. Read the deflection and mesh change rather than using the sharp-corner stress to size the part.",
      values: [["Load / reaction", report.fea.load_n + " / " + report.fea.reaction_n.toFixed(2) + " N"], ["Loaded-face deflection", report.fea.tip_mm.toFixed(3) + " mm"], ["Mesh change in deflection", report.fea.mesh_change_pct.toFixed(1) + "%"], ["Tetrahedra", report.fea.tetrahedra.toLocaleString()]],
    },
    Airflow: {
      file: "airflow.png", alt: "OpenFOAM velocity field as air flows around the mounting-tab section",
      setup: "OpenFOAM solves laminar flow around the 2D STEP section in a channel. No-slip walls and tab; fixed inlet speed and outlet pressure. This does not capture 3D end effects.",
      values: [["Inlet speed", report.airflow.inlet_m_s.toFixed(3) + " m/s"], ["Peak speed", report.airflow.peak_m_s.toFixed(3) + " m/s"], ["Fluid cells", report.airflow.cells.toLocaleString()], ["Solver convergence", report.airflow.converged ? "Residual target met" : "Iteration limit reached"]],
    },
    "Magnetic field": {
      file: "magnetics.png", alt: "Magnetic flux density around the mounting tab, with the field probe marked",
      setup: "Separate material case: the same solid is uniformly magnetized along +Y. This is a DC field calculation, not an aluminum response, coil test, or RF prediction.",
      values: [["Field at marked probe", report.magnetics.probe_mt.toFixed(2) + " mT"], ["Prescribed polarization", report.magnetics.polarization_t.toFixed(2) + " T"], ["Far-field dipole difference", report.magnetics.dipole_delta_pct.toFixed(1) + "%"]],
    },
  }[mode];

  return (
    <section className="min-h-0 flex-1 overflow-y-auto p-4 md:p-7" aria-labelledby="mounting-tab-title">
      <div className="mx-auto max-w-6xl space-y-5">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="mb-1 text-[11px] font-medium text-ink-3">Reference study · Saved simulation</p>
            <h1 id="mounting-tab-title" className="text-2xl font-semibold tracking-tight text-ink">Mounting tab</h1>
            <p className="mt-1 text-sm text-ink-2">One CAD part. Three analyses you can inspect.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {["step", "stl"].map((format) => <a key={format} download href={root + "mounting_tab." + format}
              className="inline-flex items-center gap-1.5 rounded border border-line-strong px-3 py-2 text-xs text-ink hover:bg-surface-2">
              <Download className="size-3.5" /> {format.toUpperCase()}
            </a>)}
          </div>
        </header>
        <div className="flex flex-wrap gap-1 rounded-lg border border-line bg-surface-1 p-1" role="group" aria-label="Mounting-tab analysis">
          {modes.map((name) => <button key={name} type="button" aria-pressed={mode === name} onClick={() => setMode(name)}
            className={"rounded-md px-3 py-2 text-xs font-medium " + (mode === name ? "bg-surface-3 text-ink" : "text-ink-3 hover:bg-surface-2")}>{name}</button>)}
        </div>
        <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_16rem]">
          <div className="relative min-h-72 overflow-hidden rounded-lg border border-line bg-[#151619]">
            {checks.file ? <img className="mx-auto w-full max-w-4xl" src={root + checks.file} alt={checks.alt} />
              : <div className="h-[20rem] md:h-[28rem]">
                <CadFallback>
                  <Canvas camera={{ position: [55, 38, 52], fov: 40 }} fallback={<p className="p-6 text-sm">WebGL is unavailable. Use the STEP download.</p>} dpr={[1, 2]}>
                    <ambientLight intensity={1.4} />
                    <directionalLight position={[15, 40, 25]} intensity={2.1} />
                    <Suspense fallback={null}>
                      <Bounds fit clip observe margin={1.3}><Center><Part /></Center></Bounds>
                    </Suspense>
                    <OrbitControls makeDefault />
                  </Canvas>
                </CadFallback>
                <p className="pointer-events-none absolute bottom-4 left-4 text-xs text-white/70">Drag to orbit · Scroll to zoom</p>
              </div>}
          </div>
          <aside className="rounded-lg border border-line bg-surface-1 p-4">
            <h2 className="text-sm font-semibold text-ink">{mode}</h2>
            <p className="mt-2 text-xs leading-relaxed text-ink-2">{checks.setup}</p>
            <dl className="mt-4 space-y-3 border-t border-line pt-4">
              {checks.values.map(([name, value]) => <div key={name}><dt className="text-[11px] text-ink-3">{name}</dt><dd className="ov-num text-sm text-ink">{value}</dd></div>)}
            </dl>
            <a href={root + "study.json"} download className="mt-4 inline-block text-xs underline text-ink-2">Download results</a>
          </aside>
        </div>
        <p className="text-xs text-ink-3">Simulated reference case. No part was manufactured or tested on a bench.</p>
      </div>
    </section>
  );
}
