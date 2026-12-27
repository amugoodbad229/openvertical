import { useEffect, useState } from "react";
import { Download } from "@/lib/keyline";
import { API_BASE } from "@/lib/studio";

const path = API_BASE + "/artifacts/grille_study/";

interface FlowCase {
  depth_mm: number;
  chord_pct: number;
  file: string;
  mesh_change_pct: number;
  fine: { pressure_drop_pa: number; cells: number; converged: boolean };
}
interface GrilleReport {
  cases: FlowCase[];
  inlet_m_s: number;
  open_area_pct: number;
  cell_opening_mm: number;
  pressure_drop_reduction_pct: number;
}

export function GrilleStudy() {
  const [report, setReport] = useState<GrilleReport | null>(null);
  const [error, setError] = useState(false);
  const [selected, setSelected] = useState(50);
  const [figure, setFigure] = useState<"Air speed" | "CAD geometry">("Air speed");

  useEffect(() => {
    const abort = new AbortController();
    fetch(path + "study.json", { signal: abort.signal })
      .then((response) => {
        if (!response.ok) throw new Error("No saved run");
        return response.json() as Promise<GrilleReport>;
      })
      .then(setReport)
      .catch(() => { if (!abort.signal.aborted) setError(true); });
    return () => abort.abort();
  }, []);

  const active = report?.cases.find((item) => item.chord_pct === selected);
  if (!report || !active) {
    return <div role="status" className="p-6 text-sm text-ink-2">
      {error ? "The grille results could not load. Check the local service and reload." : "Loading grille results…"}
    </div>;
  }
  const scaleMax = Math.max(...report.cases.map((v) => v.fine.pressure_drop_pa));
  const change = report.pressure_drop_reduction_pct;
  return (
    <section className="min-h-0 flex-1 overflow-y-auto p-4 md:p-7" aria-labelledby="grille-study-title">
      <div className="mx-auto max-w-6xl space-y-5">
        <header>
          <p className="mb-1 text-[11px] font-medium text-ink-3">Reference study · Airflow</p>
          <h1 id="grille-study-title" className="text-2xl font-semibold tracking-tight text-ink">Ventilation grille at 50% chord</h1>
          <p className="mt-1 text-sm text-ink-2">Halve the grille depth in the direction of flow. Keep the openings and inlet speed the same.</p>
        </header>
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_16rem]">
          <section className="rounded-lg border border-line bg-surface-1 p-4" aria-labelledby="grille-pressure">
            <h2 id="grille-pressure" className="font-semibold text-ink">Pressure drop</h2>
            <p className="mt-1 text-xs text-ink-3">
              {Math.abs(change).toFixed(1)}% {change >= 0 ? "lower" : "higher"} at half depth in this case.
            </p>
            <div className="mt-4 space-y-3" role="group" aria-label="Select a grille depth">
              {report.cases.map((item) => (
                <button key={item.chord_pct} type="button" onClick={() => setSelected(item.chord_pct)}
                  aria-pressed={item.chord_pct === selected}
                  className={"block w-full rounded-md border px-3 py-2 text-left text-xs " +
                    (item.chord_pct === selected ? "border-line-strong bg-surface-2 text-ink" : "border-line text-ink-2 hover:bg-surface-2")}>
                  <span className="flex justify-between gap-2">
                    <span>{item.chord_pct}% chord · {item.depth_mm} mm</span>
                    <span className="ov-num">{item.fine.pressure_drop_pa.toFixed(4)} Pa</span>
                  </span>
                  <span className="mt-2 block h-1.5 rounded-full bg-surface-3" aria-hidden="true">
                    <span className="block h-full rounded-full bg-ink-2" style={{ width: `${item.fine.pressure_drop_pa / scaleMax * 100}%` }} />
                  </span>
                </button>
              ))}
            </div>
          </section>
          <aside className="rounded-lg border border-line bg-surface-1 p-4 text-xs">
            <h2 className="text-sm font-semibold text-ink">{active.chord_pct}% chord · {active.depth_mm} mm</h2>
            <dl className="mt-3 space-y-2 text-ink-2">
              <div className="flex justify-between gap-2"><dt>Fluid cells</dt><dd className="ov-num">{active.fine.cells.toLocaleString()}</dd></div>
              <div className="flex justify-between gap-2"><dt>Mesh change in drop</dt><dd className="ov-num">{active.mesh_change_pct.toFixed(1)}%</dd></div>
              <div className="flex justify-between gap-2"><dt>Convergence</dt><dd>{active.fine.converged ? "Target met" : "Not met"}</dd></div>
            </dl>
            <a download href={path + active.file} className="mt-4 inline-flex items-center gap-1.5 text-ink underline underline-offset-2">
              <Download className="size-3.5" /> Download STEP
            </a>
          </aside>
        </div>
        <figure className="overflow-hidden rounded-lg border border-line bg-surface-1">
          <div className="flex gap-2 border-b border-line p-2" role="group" aria-label="Comparison view">
            {(["Air speed", "CAD geometry"] as const).map((name) => (
              <button key={name} type="button" aria-pressed={figure === name} onClick={() => setFigure(name)}
                className={"rounded px-3 py-2 text-xs " + (figure === name ? "bg-surface-3 text-ink" : "text-ink-3 hover:bg-surface-2")}>
                {name}
              </button>
            ))}
          </div>
          <img src={path + (figure === "Air speed" ? "velocity.png" : "cad.png")}
            alt={figure === "Air speed" ? "Midplane air speed through full-depth and half-depth openings on the same color scale"
              : "Isometric views of the full-depth and half-depth three-by-three grilles"}
            className="ov-study-view block w-full" />
          <figcaption className="px-4 pb-3 text-xs text-ink-3">
            {figure === "Air speed"
              ? `One repeated cell, midplane view. Fixed ${report.inlet_m_s.toFixed(2)} m/s inlet and ${report.open_area_pct.toFixed(0)}% open area.`
              : `Both grilles have the same ${report.cell_opening_mm} mm square openings. Only the depth changes.`}
          </figcaption>
        </figure>
        <p className="text-xs text-ink-3">Steady laminar simulation of a stationary grille. It does not include installation edges, turbulence, or bench validation.</p>
      </div>
    </section>
  );
}
