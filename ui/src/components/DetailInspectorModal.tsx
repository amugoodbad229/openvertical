import { Component, Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { Canvas } from "@react-three/fiber";
import { Center, OrbitControls, useGLTF } from "@react-three/drei";
import * as THREE from "three";
import {
  Box,
  Check,
  Download,
  ExternalLink,
  Loader2,
  Rotate3d,
  Star,
  X,
} from "@/lib/keyline";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { API_BASE, fidelityLabel, formatDof, formatMetric } from "@/lib/studio";
import type { AssemblyManifest, RunAudit, RunoutReport, RunRecord } from "@/types/simulation";

interface DetailInspectorModalProps {
  run: RunRecord | null;
  onOpenChange: (open: boolean) => void;
}

type InspectorTab = "summary" | "checks" | "manufacturing" | "physics" | "changes";

const TABS: Array<{ id: InspectorTab; label: string }> = [
  { id: "summary", label: "Summary" },
  { id: "checks", label: "Checks" },
  { id: "manufacturing", label: "Manufacturing" },
  { id: "physics", label: "Physics" },
  { id: "changes", label: "Changes" },
];

function GlbModel({ url }: { url: string }) {
  const { scene } = useGLTF(url);
  const model = useMemo(() => {
    const clone = scene.clone(true);
    clone.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;
      const upgrade = (material: THREE.Material) => {
        const next = material.clone() as THREE.MeshStandardMaterial;
        next.vertexColors = true;
        if ("metalness" in next) next.metalness = 0.1;
        if ("roughness" in next) next.roughness = 0.56;
        next.side = THREE.DoubleSide;
        next.needsUpdate = true;
        return next;
      };
      if (Array.isArray(mesh.material)) {
        mesh.material = mesh.material.map(upgrade);
      } else if (mesh.material) {
        mesh.material = upgrade(mesh.material);
      }
    });
    return clone;
  }, [scene]);

  return (
    <Center>
      <primitive object={model} />
    </Center>
  );
}

class ViewerErrorBoundary extends Component<{ children: ReactNode }, { error: string | null }> {
  state: { error: string | null } = { error: null };

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error.message : "Failed to load GLB" };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex h-full w-full flex-col items-center justify-center gap-2 px-6 text-center">
          <Box className="size-7 text-fail" />
          <p className="text-[12px] font-medium text-ink">Could not load model_colored.glb</p>
          <p className="max-w-sm font-mono text-[10px] text-ink-4">{this.state.error}</p>
        </div>
      );
    }
    return this.props.children;
  }
}

function GlbViewer({ url }: { url: string }) {
  return (
    <div className="ov-viewer-bg relative min-h-[300px] flex-1 overflow-hidden rounded-lg border border-line">
      <ViewerErrorBoundary key={url}>
        <Canvas
          camera={{ position: [62, 50, 76], fov: 34, near: 0.1, far: 2000 }}
          dpr={[1, 2]}
          gl={{ antialias: true }}
          style={{ width: "100%", height: "100%" }}
        >
          <color attach="background" args={["#14130f"]} />
          <ambientLight intensity={0.9} />
          <hemisphereLight args={["#f4eee2", "#14130f", 1.05]} />
          <directionalLight position={[45, 70, 55]} intensity={2.2} color="#fff3df" />
          <directionalLight position={[-50, -30, -35]} intensity={0.7} color="#7c9cb5" />
          <Suspense fallback={null}>
            <GlbModel url={url} />
          </Suspense>
          <OrbitControls
            makeDefault
            enableDamping
            dampingFactor={0.08}
            autoRotate
            autoRotateSpeed={0.45}
            minDistance={22}
            maxDistance={240}
          />
        </Canvas>
      </ViewerErrorBoundary>

      <div className="pointer-events-none absolute left-3 top-3 flex flex-col gap-0.5">
        <span className="text-[10.5px] font-medium text-ink-2">Thermal and stress field</span>
        <span className="font-mono text-[9.5px] text-ink-4">model_colored.glb · vertex colors</span>
      </div>
      <div className="pointer-events-none absolute right-3 top-3 flex items-center gap-1.5 rounded bg-ground/55 px-2 py-1 text-[9.5px] text-ink-3 backdrop-blur-md">
        <Rotate3d className="size-3 text-copper" /> Drag to orbit · Scroll to zoom
      </div>

      <div className="pointer-events-none absolute inset-x-3 bottom-3 rounded-md border border-line bg-ground/78 px-3 py-2 backdrop-blur-md">
        <div className="mb-1 flex items-center justify-between text-[9.5px] text-ink-3">
          <span>Scalar field on part.stl</span>
          <span className="ov-num text-ink-4">turbo colormap</span>
        </div>
        <div
          className="h-1.5 w-full rounded-full"
          style={{
            background:
              "linear-gradient(90deg, #30123b 0%, #4662d7 14%, #36aaf9 28%, #1ae4b6 42%, #72fe5e 56%, #c8ef34 68%, #faba39 79%, #f66b19 89%, #ca2a04 96%, #7a0403 100%)",
          }}
        />
        <div className="mt-1 flex items-center justify-between text-[9px] text-ink-4">
          <span>Cooler</span>
          <span>Hotter</span>
        </div>
      </div>
    </div>
  );
}

function MetricCell({
  label,
  value,
  unit,
  ok,
  className = "",
}: {
  label: string;
  value: string;
  unit?: string;
  ok?: boolean;
  className?: string;
}) {
  return (
    <div className={"border-line px-3 py-2.5 " + className}>
      <div className="text-[10px] text-ink-4">{label}</div>
      <div
        className={
          "ov-num mt-1 text-[15px] font-medium leading-none " +
          (ok === false ? "text-fail" : "text-ink")
        }
      >
        {value}
        {unit && <span className="ml-1 font-sans text-[9.5px] font-normal text-ink-4">{unit}</span>}
      </div>
    </div>
  );
}

function StatRow({
  label,
  value,
  sub,
  tone = "text-ink",
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: string;
}) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-3 py-2.5 last:border-b-0">
      <span className="text-[11px] text-ink-3">{label}</span>
      <span className="min-w-0 text-right">
        <span className={"ov-num block text-[11px] font-medium " + tone}>{value}</span>
        {sub && <span className="mt-0.5 block text-[9.5px] leading-snug text-ink-4">{sub}</span>}
      </span>
    </div>
  );
}

function Section({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-3">
        <h3 className="text-[11.5px] font-medium text-ink-2">{title}</h3>
        {aside && <div className="text-[10px] text-ink-4">{aside}</div>}
      </div>
      {children}
    </section>
  );
}

function EmptyNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-dashed border-line px-3 py-4 text-center text-[10.5px] text-ink-4">
      {children}
    </p>
  );
}

interface DiffRow {
  key: string;
  label: string;
  before?: number;
  after?: number;
  changed: boolean;
}

function buildDiffRows(manifest: AssemblyManifest | null, parent: AssemblyManifest | null): DiffRow[] {
  if (!manifest) return [];
  const keys = new Set<string>([...Object.keys(parent?.parameters ?? {}), ...Object.keys(manifest.parameters)]);
  return Array.from(keys).map((key) => {
    const before = parent?.parameters[key];
    const after = manifest.parameters[key];
    return {
      key,
      label: key.replace(/_/g, " "),
      before,
      after,
      changed: before !== undefined && after !== undefined && before !== after,
    };
  });
}

function formatDiffValue(value: number | undefined): string {
  if (value === undefined) return "—";
  return Number.isInteger(value) ? value.toString() : value.toFixed(3).replace(/0+$/, "").replace(/\.$/, "");
}

function evalConstraint(op: string, value: number, target: number): boolean {
  if (op === ">=") return value >= target - 1e-9;
  if (op === ">") return value > target;
  if (op === "<=") return value <= target + 1e-9;
  if (op === "<") return value < target;
  if (op === "==") return Math.abs(value - target) <= 1e-9;
  return false;
}

function formatConstraintValue(metric: string, value: number | boolean | undefined): string {
  if (typeof value === "boolean") return value ? "Pass" : "Fail";
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (metric === "drc_errors") return String(Math.round(value));
  if (metric.includes("clearance") || metric.includes("wall")) return value.toFixed(2);
  if (metric.includes("temp") || metric.includes("mass")) return value.toFixed(1);
  if (metric.includes("freq")) return Math.round(value).toLocaleString("en-US");
  if (metric.includes("sf")) return value.toFixed(1);
  if (metric.includes("gci")) return value.toFixed(3);
  if (metric.includes("lorentz")) return value.toFixed(2);
  return String(value);
}

function formatConstraintTarget(metric: string, target: number): string {
  if (metric === "drc_errors") return String(Math.round(target));
  if (metric.includes("clearance") || metric.includes("wall")) return target.toFixed(2);
  if (metric.includes("gci")) return target.toFixed(1);
  if (metric.includes("freq") || metric.includes("temp") || metric.includes("mass")) return target.toFixed(0);
  return String(target);
}

function prettyMetric(metric: string): string {
  const map: Record<string, string> = {
    min_clearance_mm: "Static clearance",
    min_wall_mm: "Wall thickness",
    disassembly_passed: "Swept withdrawal",
    max_junction_temp_c: "Junction temperature",
    pressure_drop_pa: "Pressure drop",
    drc_errors: "DRC errors",
    von_mises_sf: "Safety factor",
    first_natural_freq_hz: "First mode",
    lorentz_pull_n: "Lorentz force",
    total_mass_g: "Total mass",
    gci_fine_percent: "Fine GCI",
  };
  return map[metric] ?? metric.replace(/_/g, " ");
}

export function DetailInspectorModal({ run, onOpenChange }: DetailInspectorModalProps) {
  const [manifest, setManifest] = useState<AssemblyManifest | null>(null);
  const [parentManifest, setParentManifest] = useState<AssemblyManifest | null>(null);
  const [runout, setRunout] = useState<RunoutReport | null>(null);
  const [audit, setAudit] = useState<RunAudit | null>(null);
  const [loadingData, setLoadingData] = useState(false);
  const [tab, setTab] = useState<InspectorTab>("summary");

  useEffect(() => {
    setTab("summary");
    if (!run) return;
    let cancelled = false;
    setLoadingData(true);
    setManifest(null);
    setParentManifest(null);
    setRunout(null);
    setAudit(null);

    const base = API_BASE + "/artifacts/" + run.run_id;
    const parentReq = run.parent_id
      ? fetch(API_BASE + "/artifacts/" + run.parent_id + "/assembly_manifest.json")
          .then((res) => (res.ok ? (res.json() as Promise<AssemblyManifest>) : null))
          .catch(() => null)
      : Promise.resolve(null);

    Promise.all([
      fetch(base + "/assembly_manifest.json")
        .then((res) => (res.ok ? (res.json() as Promise<AssemblyManifest>) : null))
        .catch(() => null),
      fetch(base + "/runout_report.json")
        .then((res) => (res.ok ? (res.json() as Promise<RunoutReport>) : null))
        .catch(() => null),
      parentReq,
    ]).then(([m, ro, pm]) => {
      if (cancelled) return;
      setManifest(m);
      setRunout(ro);
      setParentManifest(pm);
      setLoadingData(false);
    });

    fetch(base + "/audit.json")
      .then((res) => (res.ok ? (res.json() as Promise<RunAudit>) : null))
      .then((data) => {
        if (!cancelled) setAudit(data);
      })
      .catch(() => {
        /* optional */
      });

    return () => {
      cancelled = true;
    };
  }, [run]);

  const diffRows = useMemo(() => buildDiffRows(manifest, parentManifest), [manifest, parentManifest]);

  if (!run) return null;

  const m = run.metrics;
  const pass = run.status === "PASS";
  const ro = runout?.summary;
  const metricBag = m as unknown as Record<string, number | boolean | undefined>;
  const gateResults = manifest
    ? manifest.constraints.map((rule) => {
        const raw = metricBag[rule.metric];
        const ok = typeof raw === "number" ? evalConstraint(rule.op, raw, rule.target) : false;
        return {
          metric: rule.metric,
          op: rule.op,
          target: formatConstraintTarget(rule.metric, rule.target),
          display: formatConstraintValue(rule.metric, raw),
          ok,
        };
      })
    : [];
  const aero = audit?.emag_aero_rf?.aero;
  const emag = audit?.emag_aero_rf?.emag;
  const rf = audit?.emag_aero_rf?.rf;
  const ecad = audit?.ecad_thermal;
  const struct = audit?.warp_physics?.structural;
  const thermalGrids = audit?.warp_physics?.thermal_grids ?? [];
  const agentcad = audit?.agentcad;
  const cadSkills = audit?.cad_skills;
  const stringWorld = audit?.string_world;
  const glbUrl = API_BASE + run.artifacts.glb_heatmap;
  const pcbSvgUrl = API_BASE + run.artifacts.pcb_svg;
  const exportUrl = API_BASE + "/api/export/" + run.run_id;
  const failedGates = gateResults.filter((row) => !row.ok);

  return (
    <Dialog open={Boolean(run)} onOpenChange={onOpenChange}>
      <DialogContent
        onOpenAutoFocus={(event) => event.preventDefault()}
        className="flex h-[90vh] max-h-[900px] w-[96vw] max-w-[1340px] flex-col gap-0 overflow-hidden rounded-xl border border-line bg-surface-1 p-0 text-ink shadow-[0_28px_90px_rgba(0,0,0,0.62)] sm:max-w-[1340px]"
      >
        <DialogHeader className="shrink-0 border-b border-line px-5 py-4 pr-12">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <DialogTitle className="ov-num text-[18px] font-medium tracking-[-0.015em] text-ink">
                  {run.run_id}
                </DialogTitle>
                <span className={"flex items-center gap-1.5 text-[11.5px] font-medium " + (pass ? "text-pass" : "text-fail")}>
                  <span className={"size-1.5 rounded-full " + (pass ? "bg-pass" : "bg-fail")} />
                  {pass ? "Pass" : "Fail"}
                </span>
                {run.is_pareto_optimal && (
                  <span className="flex items-center gap-1 text-[11px] text-copper-2">
                    <Star className="size-3 fill-copper text-copper" /> Best result
                  </span>
                )}
                <span className="text-[10.5px] text-ink-4">{fidelityLabel(run.fidelity)}</span>
                <span className="text-[10.5px] text-ink-4">GCI {run.metrics.gci_fine_percent}%</span>
              </div>
              <DialogDescription className="mt-1 max-w-3xl text-[11.5px] leading-relaxed text-ink-3">
                {run.mutation_label}
              </DialogDescription>
            </div>
            <a
              href={exportUrl}
              download
              className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border border-line-strong bg-surface-0 px-3 text-[11.5px] font-medium text-ink transition-colors hover:border-copper/60 hover:bg-surface-2"
            >
              <Download className="size-3.5 text-copper" /> Export bundle
            </a>
          </div>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[minmax(0,1.12fr)_minmax(0,0.88fr)] lg:overflow-hidden">
          <div className="flex min-h-[430px] flex-col gap-3 border-b border-line p-4 lg:min-h-0 lg:border-b-0 lg:border-r">
            <GlbViewer url={glbUrl} />
            <div className="shrink-0 overflow-hidden rounded-lg border border-line bg-surface-0">
              <div className="flex h-8 items-center justify-between border-b border-line px-3">
                <span className="text-[10.5px] font-medium text-ink-2">Board layout</span>
                <a
                  href={pcbSvgUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-[10px] text-ink-3 transition-colors hover:text-copper"
                >
                  Open SVG <ExternalLink className="size-2.5" />
                </a>
              </div>
              <a
                href={pcbSvgUrl}
                target="_blank"
                rel="noreferrer"
                className="flex h-[112px] items-center justify-center bg-[#14130f] px-3"
              >
                <img
                  src={pcbSvgUrl}
                  alt={"PCB layout for " + run.run_id}
                  className="max-h-[100px] max-w-full object-contain"
                />
              </a>
            </div>
          </div>

          <div className="flex min-h-0 flex-col">
            <div className="flex shrink-0 items-center gap-5 overflow-x-auto border-b border-line px-4 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
              {TABS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={
                    "-mb-px h-9 shrink-0 border-b-2 text-[11.5px] outline-none transition-colors focus-visible:bg-surface-2 focus-visible:text-ink " +
                    (tab === item.id
                      ? "border-copper font-medium text-ink"
                      : "border-transparent text-ink-4 hover:text-ink-2")
                  }
                >
                  {item.label}
                </button>
              ))}
            </div>

            <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
              {loadingData && !manifest && !audit && (
                <div className="flex items-center gap-2 text-[11px] text-ink-3">
                  <Loader2 className="size-3.5 animate-spin text-copper" /> Loading artifacts
                </div>
              )}

              {tab === "summary" && (
                <>
                  <Section title="Key measurements" aside={run.is_pareto_optimal ? "Pareto design" : undefined}>
                    <div className="grid grid-cols-3 overflow-hidden rounded-lg border border-line bg-surface-0">
                      <MetricCell
                        label="Junction"
                        value={formatMetric(m.max_junction_temp_c, 2)}
                        unit="°C"
                        ok={m.max_junction_temp_c < 55}
                        className="border-b border-r"
                      />
                      <MetricCell
                        label="Min wall"
                        value={formatMetric(m.min_wall_mm, 2)}
                        unit="mm"
                        ok={m.min_wall_mm >= 1.2}
                        className="border-b border-r"
                      />
                      <MetricCell
                        label="Clearance"
                        value={formatMetric(m.min_clearance_mm, 2)}
                        unit="mm"
                        ok={m.min_clearance_mm >= 0.05}
                        className="border-b"
                      />
                      <MetricCell
                        label="Safety factor"
                        value={formatMetric(m.von_mises_sf, 1)}
                        unit="×"
                        ok={m.von_mises_sf >= 2.5}
                        className="border-r"
                      />
                      <MetricCell
                        label="First mode"
                        value={formatDof(m.first_natural_freq_hz)}
                        unit="Hz"
                        ok={m.first_natural_freq_hz >= 220}
                        className="border-r"
                      />
                      <MetricCell
                        label="Mass"
                        value={formatMetric(m.total_mass_g, 1)}
                        unit="g"
                        ok={m.total_mass_g <= 120}
                      />
                    </div>
                  </Section>

                  <Section
                    title="Constraint gates"
                    aside={gateResults.length > 0 ? gateResults.filter((row) => row.ok).length + " of " + gateResults.length + " pass" : undefined}
                  >
                    {gateResults.length === 0 ? (
                      <EmptyNote>Manifest constraints are not available.</EmptyNote>
                    ) : (
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        {gateResults.map((row) => (
                          <div
                            key={row.metric}
                            className="flex items-center justify-between gap-4 border-b border-line px-3 py-2 last:border-b-0"
                          >
                            <span className="flex min-w-0 items-center gap-2 text-[11px] text-ink-2">
                              {row.ok ? (
                                <Check className="size-3 shrink-0 text-pass" />
                              ) : (
                                <X className="size-3 shrink-0 text-fail" />
                              )}
                              <span className="truncate">{prettyMetric(row.metric)}</span>
                            </span>
                            <span className="flex shrink-0 items-baseline gap-2 text-right">
                              <span className={"ov-num text-[11px] font-medium " + (row.ok ? "text-ink" : "text-fail")}>
                                {row.display}
                              </span>
                              <span className="font-mono text-[9.5px] text-ink-4">
                                {row.op} {row.target}
                              </span>
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </Section>

                  <Section title="Geometry and assembly checks" aside={runout?.device ?? undefined}>
                    <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                      <StatRow
                        label="Static clearance"
                        value={formatMetric(m.min_clearance_mm, 2) + " mm"}
                        sub={"Overlap " + formatMetric(ro?.max_overlap_mm3 ?? 0, 4) + " mm³"}
                        tone={m.min_clearance_mm >= 0.05 ? "text-ink" : "text-fail"}
                      />
                      <StatRow
                        label="Wall thickness"
                        value={formatMetric(m.min_wall_mm, 2) + " mm"}
                        sub="Measured along inward normals"
                        tone={m.min_wall_mm >= 1.2 ? "text-ink" : "text-fail"}
                      />
                      <StatRow
                        label="Swept withdrawal"
                        value={m.disassembly_passed ? "Pass" : "Blocked"}
                        sub={
                          "Travel " +
                          (ro?.certified_travel_mm ? ro.certified_travel_mm.toFixed(1) + " mm" : "60 mm")
                        }
                        tone={m.disassembly_passed ? "text-ink" : "text-fail"}
                      />
                      <StatRow
                        label="Lorentz force / duct pressure"
                        value={formatMetric(m.lorentz_pull_n, 2) + " N / " + formatMetric(m.pressure_drop_pa, 1) + " Pa"}
                      />
                    </div>
                  </Section>

                  {manifest && (
                    <Section title="Coupled interfaces" aside={"run " + manifest.run_id}>
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        <StatRow
                          label="PCB mounting holes"
                          value={String(manifest.coupled_interfaces.pcb_mounting_holes_mm.length)}
                          sub={manifest.coupled_interfaces.pcb_mounting_holes_mm
                            .map((hole) => "(" + hole.join(", ") + ")")
                            .join(" ")}
                        />
                        <StatRow
                          label="ECAD heat load"
                          value={manifest.coupled_interfaces.ecad_to_thermal_heat_load_w.toFixed(3) + " W"}
                        />
                        <StatRow
                          label="Stator magnetic force"
                          value={manifest.coupled_interfaces.emag_to_structural_force_n.toFixed(2) + " N"}
                        />
                        <StatRow
                          label="Shell pressure"
                          value={manifest.coupled_interfaces.cfd_to_shell_pressure_pa.toFixed(1) + " Pa"}
                        />
                      </div>
                    </Section>
                  )}
                </>
              )}

              {tab === "checks" && (
                <>
                  <Section title="Runout checks" aside={runout?.device ?? "GPU"}>
                    <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                      <StatRow
                        label="Static clearance and clash volume"
                        value={formatMetric(m.min_clearance_mm, 2) + " mm"}
                        sub={"Max overlap " + formatMetric(ro?.max_overlap_mm3 ?? 0, 4) + " mm³ · " + (ro?.static_passed ?? m.min_clearance_mm >= 0.05 ? "pass" : "fail")}
                        tone={m.min_clearance_mm >= 0.05 ? "text-ink" : "text-fail"}
                      />
                      <StatRow
                        label="Inward-normal wall thickness"
                        value={formatMetric(m.min_wall_mm, 2) + " mm"}
                        sub={"Limit 1.2 mm · " + (ro?.wall_passed ?? m.min_wall_mm >= 1.2 ? "pass" : "fail")}
                        tone={m.min_wall_mm >= 1.2 ? "text-ink" : "text-fail"}
                      />
                      <StatRow
                        label="Swept disassembly proof"
                        value={m.disassembly_passed ? "Pass" : "Blocked"}
                        sub={"Certified travel " + (ro?.certified_travel_mm ?? 60).toFixed(1) + " mm"}
                        tone={m.disassembly_passed ? "text-ink" : "text-fail"}
                      />
                    </div>
                  </Section>

                  <Section title="ECAD audit" aside={audit?.ecad_engine ?? (audit?.kicad_happy?.engine || "kicad-happy")}>
                    <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                      <StatRow
                        label="DRC errors"
                        value={String(m.drc_errors)}
                        sub={audit?.kicad_happy?.design_rule_compliance?.compliant ? "Design rules compliant" : "Checked on the generated board"}
                        tone={m.drc_errors === 0 ? "text-ink" : "text-fail"}
                      />
                      <StatRow
                        label="DFM violations"
                        value={String(audit?.kicad_happy?.dfm_summary?.violation_count ?? 0)}
                      />
                      <StatRow
                        label="Board contents"
                        value={
                          String(audit?.kicad_happy?.statistics?.footprint_count ?? "—") +
                          " footprints / " +
                          String(audit?.kicad_happy?.connectivity?.routed_nets ?? "—") +
                          " routed nets"
                        }
                        sub={
                          "Unrouted " +
                          String(audit?.kicad_happy?.connectivity?.unrouted_count ?? audit?.kicad_happy?.statistics?.unrouted_net_count ?? 0)
                        }
                      />
                      <StatRow
                        label="Mounting hole pattern"
                        value={String(manifest?.coupled_interfaces.pcb_mounting_holes_mm.length ?? audit?.mounting_holes_mm?.length ?? 0) + " holes"}
                        sub={(manifest?.coupled_interfaces.pcb_mounting_holes_mm ?? audit?.mounting_holes_mm ?? [])
                          .map((hole) => "(" + hole.join(", ") + ")")
                          .join(" ")}
                      />
                    </div>
                  </Section>

                  <Section
                    title="Mesh independence"
                    aside={(run.mesh_independence.converged ? "Converged" : "Refining") + " · GCI " + run.mesh_independence.gci_fine_percent + "%"}
                  >
                    <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                      <div className="grid grid-cols-[1fr_1.2fr_1fr] gap-2 border-b border-line bg-surface-1/70 px-3 py-2 text-[10px] text-ink-4">
                        <span>Grid</span>
                        <span>Degrees of freedom</span>
                        <span className="text-right">Temperature</span>
                      </div>
                      {run.mesh_independence.discretization_levels.map((level, index) => (
                        <div
                          key={level}
                          className="grid grid-cols-[1fr_1.2fr_1fr] gap-2 border-b border-line px-3 py-2 text-[11px] last:border-b-0"
                        >
                          <span className="capitalize text-ink-2">{level}</span>
                          <span className="ov-num text-ink-3">
                            {formatDof(run.mesh_independence.dof_counts[index] ?? 0)}
                          </span>
                          <span className="ov-num text-right font-medium text-ink">
                            {run.mesh_independence.qoi_values[index]?.toFixed(3)} °C
                          </span>
                        </div>
                      ))}
                      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-3 py-2 text-[10px] text-ink-4">
                        <span>Observed order p = {run.mesh_independence.observed_order_p.toFixed(2)}</span>
                        <span>QoI: {run.mesh_independence.qoi_name}</span>
                      </div>
                    </div>
                  </Section>
                </>
              )}

              {tab === "manufacturing" && (
                <>
                  {!agentcad && !cadSkills ? (
                    <EmptyNote>Manufacturing audit data is not available for this run.</EmptyNote>
                  ) : (
                    <>
                      {agentcad && (
                        <Section title="AgentCAD build" aside={agentcad.engine + (agentcad.version ? " " + agentcad.version : "")}>
                          <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                            <StatRow
                              label="Check-spec probes"
                              value={(agentcad.check_spec_features ?? []).filter((f) => f.passed).length + " of " + (agentcad.check_spec_features ?? []).length + " pass"}
                              tone={agentcad.check_spec_passed ? "text-ink" : "text-fail"}
                            />
                            <StatRow
                              label="Mesh quality"
                              value={(agentcad.mesh_watertight ? "Watertight" : "Not watertight") + " / " + (agentcad.mesh_manifold ? "manifold" : "not manifold")}
                              tone={agentcad.mesh_watertight ? "text-ink" : "text-fail"}
                            />
                            <StatRow
                              label="Delivery status"
                              value={agentcad.delivery_ready ? "Ready" : "Needs revision"}
                              tone={agentcad.delivery_ready ? "text-ink" : "text-fail"}
                            />
                          </div>
                          {(agentcad.check_spec_features ?? []).length > 0 && (
                            <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5">
                              {(agentcad.check_spec_features ?? []).map((feature) => (
                                <span key={feature.name} className="flex items-center gap-1.5 text-[10px] text-ink-3">
                                  {feature.passed ? (
                                    <Check className="size-3 text-pass" />
                                  ) : (
                                    <X className="size-3 text-fail" />
                                  )}
                                  {feature.name}
                                </span>
                              ))}
                            </div>
                          )}
                        </Section>
                      )}

                      {cadSkills && (
                        <Section title="BaratiLab mechanical review" aside={cadSkills.verdict.replace(/_/g, " ")}>
                          <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                            <StatRow
                              label="Rule results"
                              value={cadSkills.counts.pass + " pass / " + cadSkills.counts.warn + " warn / " + cadSkills.counts.fail + " fail"}
                              sub={cadSkills.skill_pack}
                              tone={cadSkills.counts.fail > 0 ? "text-fail" : cadSkills.counts.warn > 0 ? "text-warn" : "text-ink"}
                            />
                            {cadSkills.dfam_fdm && (
                              <StatRow
                                label="FDM overhangs"
                                value={String(cadSkills.dfam_fdm.actionable_overhangs ?? 0) + " actionable"}
                                sub={Math.round(cadSkills.dfam_fdm.actionable_area_mm2 ?? 0).toLocaleString("en-US") + " mm² · +Z orientation"}
                              />
                            )}
                            {cadSkills.tolerance_stackup && (
                              <StatRow
                                label="Tolerance stackup"
                                value={"Worst " + (cadSkills.tolerance_stackup.worst_case_min_mm ?? 0).toFixed(2) + " mm / RSS " + (cadSkills.tolerance_stackup.rss_min_mm ?? 0).toFixed(3) + " mm"}
                                sub={(cadSkills.tolerance_stackup.mc_reject_ppm ?? 0).toFixed(1) + " ppm reject"}
                                tone={cadSkills.tolerance_stackup.worst_case_ok ? "text-ink" : "text-warn"}
                              />
                            )}
                            {cadSkills.fmea && (
                              <StatRow
                                label="FMEA"
                                value={String(cadSkills.fmea.n_modes ?? 0) + " modes / " + String(cadSkills.fmea.n_flagged ?? 0) + " flagged"}
                                sub={String(cadSkills.fmea.n_high_ap ?? 0) + " high action priority"}
                              />
                            )}
                          </div>

                          <div className="mt-2 overflow-hidden rounded-lg border border-line bg-surface-0">
                            {cadSkills.checks.filter((check) => check.status !== "pass").length === 0 ? (
                              <div className="px-3 py-2.5 text-[10.5px] text-ink-3">
                                All {cadSkills.checks.length} manufacturing rules pass.
                              </div>
                            ) : (
                              cadSkills.checks
                                .filter((check) => check.status !== "pass")
                                .map((check) => (
                                  <div key={check.id} className="border-b border-line px-3 py-2.5 last:border-b-0">
                                    <div className="flex items-center justify-between gap-2">
                                      <span className="flex items-center gap-1.5 text-[10.5px] font-medium text-ink-2">
                                        {check.status === "fail" ? (
                                          <X className="size-3 text-fail" />
                                        ) : (
                                          <span className="size-1.5 rounded-full bg-warn" />
                                        )}
                                        {check.feature}
                                      </span>
                                      <span className="font-mono text-[9px] text-ink-4">{check.process}</span>
                                    </div>
                                    <p className="mt-1 text-[10px] leading-relaxed text-ink-3">
                                      {check.measured} · limit {check.limit}
                                    </p>
                                    <p className="mt-0.5 text-[10px] leading-relaxed text-warn">Fix: {check.fix}</p>
                                  </div>
                                ))
                            )}
                          </div>

                          {cadSkills.fmea?.top5 && cadSkills.fmea.top5.length > 0 && (
                            <div className="mt-2 overflow-hidden rounded-lg border border-line bg-surface-0">
                              {cadSkills.fmea.top5.map((item, index) => (
                                <div
                                  key={item.item + index}
                                  className="flex items-center justify-between gap-3 border-b border-line px-3 py-2 text-[10px] last:border-b-0"
                                >
                                  <span className="min-w-0 truncate text-ink-3">
                                    {item.item} · {item.failure_mode}
                                  </span>
                                  <span className="ov-num shrink-0 text-ink-4">RPN {item.RPN} / {item.AP}</span>
                                </div>
                              ))}
                            </div>
                          )}
                        </Section>
                      )}
                    </>
                  )}
                </>
              )}

              {tab === "physics" && (
                <>
                  {aero && emag && rf && (
                    <Section title="Aero, magnetics and RF" aside="NeuralFoil · Magpylib · scikit-rf">
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        <StatRow
                          label="Lift and drag"
                          value={aero.cl.toFixed(3) + " / " + aero.cd.toFixed(3)}
                          sub={"L/D " + aero.ld_ratio.toFixed(2) + " · " + aero.airfoil.toUpperCase() + " at " + aero.alpha_deg.toFixed(0) + "°"}
                        />
                        <StatRow
                          label="Polar confidence"
                          value={(aero.analysis_confidence * 100).toFixed(1) + "%"}
                          sub={"Re " + Math.round(aero.reynolds).toLocaleString("en-US") + " · Mach " + aero.mach.toFixed(3)}
                        />
                        <StatRow
                          label="Lorentz force"
                          value={emag.emag_force_n.toFixed(2) + " N"}
                          sub={"Br " + emag.mean_radial_b_t.toFixed(3) + " T · " + emag.turns.toFixed(0) + " turns / " + emag.current_a.toFixed(1) + " A"}
                        />
                        <StatRow
                          label="Duct pressure and fan margin"
                          value={aero.pressure_drop_pa.toFixed(1) + " / +" + aero.fan_margin_pa.toFixed(1) + " Pa"}
                          sub={"Fan rise " + aero.fan_pressure_rise_pa.toFixed(1) + " Pa"}
                          tone={aero.fan_margin_pa > 0 ? "text-ink" : "text-fail"}
                        />
                        <StatRow
                          label="RF return loss"
                          value={rf.s11_worst_db.toFixed(2) + " dB"}
                          sub={"Limit −15 dB · " + (rf.return_loss_ok ? "pass" : "fail")}
                          tone={rf.return_loss_ok ? "text-ink" : "text-fail"}
                        />
                        <StatRow
                          label="Microstrip impedance"
                          value={rf.z0_ohm.toFixed(1) + " Ω"}
                          sub={"εr " + rf.effective_er.toFixed(2) + " · L " + rf.trace_inductance_nh.toFixed(2) + " nH"}
                        />
                        {ecad && (
                          <StatRow
                            label="ECAD heat load"
                            value={ecad.heat_load_w.toFixed(2) + " W"}
                            sub={"MOSFET " + ecad.mosfet_cond_loss_w.toFixed(2) + " · switching " + ecad.switching_loss_w.toFixed(2) + " · trace " + ecad.trace_joule_loss_w.toFixed(2) + " W"}
                          />
                        )}
                      </div>
                    </Section>
                  )}

                  {struct && (
                    <Section title="Structural and modal" aside={struct.device}>
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        <StatRow
                          label="Von Mises stress"
                          value={struct.von_mises_mpa.toFixed(3) + " MPa"}
                          sub={"Yield 276 MPa · hoop " + struct.sigma_hoop_mpa.toFixed(4) + " MPa"}
                        />
                        <StatRow
                          label="Safety factor"
                          value={struct.von_mises_sf.toFixed(1) + "×"}
                          sub="Limit 2.5"
                          tone={struct.von_mises_sf >= 2.5 ? "text-ink" : "text-fail"}
                        />
                        <StatRow
                          label="First natural mode"
                          value={Math.round(struct.first_natural_freq_hz).toLocaleString("en-US") + " Hz"}
                          sub="Limit 220 Hz"
                          tone={struct.first_natural_freq_hz >= 220 ? "text-ink" : "text-fail"}
                        />
                        <StatRow
                          label="Section and inertia"
                          value={struct.area_mm2.toFixed(1) + " mm² / " + Math.round(struct.inertia_mm4).toLocaleString("en-US") + " mm⁴"}
                          sub={"Duct " + struct.duct_mass_g.toFixed(1) + " g · PCB " + struct.pcb_mass_g.toFixed(1) + " g"}
                        />
                      </div>
                    </Section>
                  )}

                  {thermalGrids.length > 0 && (
                    <Section title="Thermal grids" aside={audit?.warp_physics?.device}>
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        <div className="grid grid-cols-[1fr_1fr_1fr_1fr] gap-2 border-b border-line bg-surface-1/70 px-3 py-2 text-[10px] text-ink-4">
                          <span>Level</span>
                          <span>Cells</span>
                          <span>DOFs</span>
                          <span className="text-right">Tj</span>
                        </div>
                        {thermalGrids.map((grid) => (
                          <div
                            key={grid.level}
                            className="grid grid-cols-[1fr_1fr_1fr_1fr] gap-2 border-b border-line px-3 py-2 text-[11px] last:border-b-0"
                          >
                            <span className="capitalize text-ink-2">{grid.level}</span>
                            <span className="ov-num text-ink-3">{formatDof(grid.n_cells)}</span>
                            <span className="ov-num text-ink-3">{formatDof(grid.dof_count)}</span>
                            <span className="ov-num text-right font-medium text-ink">{grid.T_j.toFixed(2)} °C</span>
                          </div>
                        ))}
                      </div>
                    </Section>
                  )}

                  {stringWorld && (
                    <Section
                      title="STRING solver"
                      aside={
                        <span className="flex flex-wrap gap-3">
                          {([
                            ["Four-chain report", stringWorld.exercises?.film_chains?.report_url],
                            ["A4 harp report", stringWorld.exercises?.a4_harp?.report_url],
                          ] as const).map(([label, url]) => url && (
                            <a key={label} href={API_BASE + url} target="_blank" rel="noreferrer"
                              className="inline-flex items-center gap-1 text-copper hover:text-copper-2">
                              {label} <ExternalLink className="size-2.5" />
                            </a>
                          ))}
                        </span>
                      }
                    >
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        <StatRow
                          label="Four-chain checks"
                          value={
                            String(stringWorld.exercises?.film_chains?.best?.chain_checks?.length ?? 0) +
                            " cases / " +
                            String(stringWorld.exercises?.film_chains?.trials ?? "—") +
                            " trials"
                          }
                          sub={
                            "Max residual " +
                            (stringWorld.exercises?.film_chains?.best?.max_chain_residual?.toExponential(2) ?? "—")
                          }
                          tone={stringWorld.exercises?.film_chains?.status === "passed" ? "text-ink" : "text-fail"}
                        />
                        <StatRow
                          label="A4 harp solver"
                          value={(stringWorld.exercises?.a4_harp?.best?.rms_um?.toFixed(3) ?? "—") + " µm RMS"}
                          sub={
                            "Target " +
                            (stringWorld.exercises?.a4_harp?.target_um ?? 1).toFixed(1) +
                            " µm · " +
                            String(stringWorld.exercises?.a4_harp?.best?.method ?? "—") +
                            " · " +
                            String(stringWorld.exercises?.a4_harp?.best?.substeps ?? "—") +
                            " substeps"
                          }
                          tone={(stringWorld.exercises?.a4_harp?.best?.rms_um ?? 9) < 1 ? "text-ink" : "text-warn"}
                        />
                        <StatRow
                          label="Artifacts"
                          value="report.html + WAV"
                          sub={
                            "Chains " +
                            Math.round((stringWorld.exercises?.film_chains?.report_bytes ?? 0) / 1024) +
                            " KB · audio " +
                            Math.round((stringWorld.exercises?.film_chains?.audio_bytes ?? 0) / 1024) +
                            " KB"
                          }
                        />
                      </div>
                      {stringWorld.scope_note && (
                        <p className="mt-2 text-[10px] leading-relaxed text-ink-4">{stringWorld.scope_note}</p>
                      )}
                    </Section>
                  )}

                  {!aero && !struct && thermalGrids.length === 0 && !stringWorld && (
                    <EmptyNote>Physics audit data is not available for this run.</EmptyNote>
                  )}
                </>
              )}

              {tab === "changes" && (
                <>
                  <Section
                    title="Assembly manifest diff"
                    aside={run.parent_id ? run.parent_id + " to " + run.run_id : "baseline"}
                  >
                    {loadingData ? (
                      <div className="flex items-center gap-2 py-3 text-[11px] text-ink-3">
                        <Loader2 className="size-3.5 animate-spin text-copper" /> Loading manifests
                      </div>
                    ) : diffRows.length === 0 ? (
                      <EmptyNote>Manifest parameters are not available.</EmptyNote>
                    ) : (
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        <div className="grid grid-cols-[1.25fr_0.8fr_0.8fr_0.65fr] gap-2 border-b border-line bg-surface-1/70 px-3 py-2 text-[10px] text-ink-4">
                          <span>Parameter</span>
                          <span>Parent</span>
                          <span>Current</span>
                          <span className="text-right">Change</span>
                        </div>
                        {diffRows.map((row) => {
                          const d = row.before !== undefined && row.after !== undefined ? row.after - row.before : undefined;
                          return (
                            <div
                              key={row.key}
                              className={
                                "grid grid-cols-[1.25fr_0.8fr_0.8fr_0.65fr] gap-2 border-b border-line px-3 py-2 text-[11px] last:border-b-0 " +
                                (row.changed ? "bg-copper/5" : "")
                              }
                            >
                              <span className="truncate capitalize text-ink-2">{row.label}</span>
                              <span className="ov-num text-ink-4">{formatDiffValue(row.before)}</span>
                              <span className={"ov-num font-medium " + (row.changed ? "text-copper-2" : "text-ink-2")}>
                                {formatDiffValue(row.after)}
                              </span>
                              <span className={"ov-num text-right " + (row.changed ? "text-copper" : "text-ink-4")}>
                                {d === undefined ? "—" : (d > 0 ? "+" : "") + formatDiffValue(d)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </Section>

                  {manifest && (
                    <Section title="Coupled interfaces" aside={manifest.run_id}>
                      <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                        <StatRow
                          label="PCB mounting holes"
                          value={String(manifest.coupled_interfaces.pcb_mounting_holes_mm.length) + " holes"}
                          sub={manifest.coupled_interfaces.pcb_mounting_holes_mm
                            .map((hole) => "(" + hole.join(", ") + ")")
                            .join(" ")}
                        />
                        <StatRow
                          label="ECAD heat load"
                          value={manifest.coupled_interfaces.ecad_to_thermal_heat_load_w.toFixed(3) + " W"}
                        />
                        <StatRow
                          label="Stator magnetic force"
                          value={manifest.coupled_interfaces.emag_to_structural_force_n.toFixed(2) + " N"}
                        />
                        <StatRow
                          label="Shell pressure"
                          value={manifest.coupled_interfaces.cfd_to_shell_pressure_pa.toFixed(1) + " Pa"}
                        />
                        <StatRow
                          label="Active domains"
                          value={manifest.active_domains.join(", ")}
                        />
                      </div>
                    </Section>
                  )}

                  {failedGates.length > 0 && (
                    <Section title="Open constraints" aside={failedGates.length + " remaining"}>
                      <div className="overflow-hidden rounded-lg border border-fail/30 bg-fail/5">
                        {failedGates.map((row) => (
                          <div
                            key={row.metric}
                            className="flex items-center justify-between gap-3 border-b border-fail/15 px-3 py-2 text-[11px] last:border-b-0"
                          >
                            <span className="text-fail">{prettyMetric(row.metric)}</span>
                            <span className="ov-num text-fail">
                              {row.display} / {row.op} {row.target}
                            </span>
                          </div>
                        ))}
                      </div>
                    </Section>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
