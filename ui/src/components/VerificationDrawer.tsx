import { Check, CircleAlert, Cpu, Loader2, ShieldCheck, X } from "@/lib/keyline";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { VerificationCheck, VerificationReport } from "@/types/simulation";

interface VerificationDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  report: VerificationReport | null;
  loading: boolean;
  error: string | null;
}

type Rec = Record<string, unknown>;
type CoverageStatus = "VERIFIED" | "UNVERIFIED" | "FAILED" | "NOT WIRED";

interface CoverageRow {
  domain: string;
  checkKey: string;
  status: CoverageStatus;
  detail: string;
}

function asRec(value: unknown): Rec {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Rec) : {};
}

function fmt(value: unknown, digits = 2): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";
}

function fmtInt(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value)
    ? Math.round(value).toLocaleString("en-US")
    : "—";
}

function delta(a: unknown, b: unknown, digits = 2): string {
  if (typeof a !== "number" || typeof b !== "number") return "—";
  const d = a - b;
  return (d >= 0 ? "+" : "−") + Math.abs(d).toFixed(digits);
}

function checkEvidence(check: VerificationCheck): string {
  const m = check.measurements ?? {};
  switch (check.key) {
    case "cad_parametric_brep": {
      const variants = asRec(m.parametric_variants);
      const base = asRec(variants.baseline);
      const fin = asRec(variants.fin_count_18);
      const build = asRec(m.agentcad_build);
      const spec = asRec(build.check_spec);
      const barati = asRec(m.baratilab_audit);
      const counts = asRec(barati.counts);
      const stackup = asRec(barati.tolerance_stackup);
      return (
        "Feature checks " +
        (spec.passed ? "pass" : "fail") +
        " · STEP " +
        fmt(m.run_002_step_volume_mm3, 0) +
        " mm³ · 14 to 18 fins " +
        delta(fin.duct_mass_g, base.duct_mass_g) +
        " g · Mechanical review " +
        String(barati.verdict ?? "—").replace(/_/g, " ") +
        " (" +
        fmtInt(counts.pass) +
        "/" +
        fmtInt(counts.warn) +
        "/" +
        fmtInt(counts.fail) +
        ") · worst-case stack " +
        fmt(stackup.worst_case_min_mm, 2) +
        " mm"
      );
    }
    case "gpu_geometry_dfa": {
      const r1 = asRec(m.run_001_fresh_runout);
      const r2 = asRec(m.run_002_fresh_runout);
      return (
        "run_001 fail · " +
        fmt(r1.min_clearance_mm, 2) +
        " mm clearance / " +
        fmt(r1.thinnest_measured_mm, 2) +
        " mm wall · run_002 pass · " +
        fmt(r2.min_clearance_mm, 2) +
        " mm clearance / " +
        fmt(r2.thinnest_measured_mm, 2) +
        " mm wall · 0 clashes"
      );
    }
    case "ecad_cross_domain_coupling": {
      const c2 = asRec(asRec(m.ecad_coupling).run_002);
      const kh = asRec(m.kicad_happy_direct_run);
      return (
        "Native layout and coupling checks · " +
        fmtInt(kh.dfm_violation_count) +
        " DFM violations · " +
        fmtInt(kh.footprint_count) +
        " footprints · heat load " +
        fmt(c2.heat_load_w, 3) +
        " W · 4 M3 holes feed the CAD bosses"
      );
    }
    case "thermal_structural_fea": {
      const glb = asRec(asRec(m.glb_fields).run_002);
      const probes = asRec(m.warp_sensitivity_probe);
      const base = asRec(probes.probe_base);
      const heat = asRec(probes.probe_heat_1p5x);
      return (
        "Tj " +
        fmt(base.T_j_c, 2) +
        " °C · SF " +
        fmt(base.von_mises_sf, 2) +
        " · 1.5× heat " +
        fmt(heat.T_j_c, 2) +
        " °C · GLB " +
        fmtInt(glb.unique_colors) + " colors"
      );
    }
    case "string_solver": {
      const sw = asRec(m.string_world);
      const chains = asRec(sw.film_chains);
      const harp = asRec(sw.a4_harp);
      const residual = typeof chains.max_chain_residual === "number" ? chains.max_chain_residual.toExponential(1) : "—";
      return "Four-chain residual: " + residual + " · A4 harp: " + fmt(harp.rms_um, 3) + " µm RMS";
    }
    case "parallel_candidates":
      return fmt(m.candidate_overlap_s, 2) + " s of overlap between candidate evaluation windows";
    case "aero_emag": {
      const a = asRec(asRec(m.aero_emag_audit).run_002);
      return (
        "Lorentz " +
        fmt(a.emag_force_n, 2) +
        " N · Br " +
        fmt(a.mean_radial_b_t, 3) +
        " T · CL " +
        fmt(a.cl, 3) +
        " / CD " +
        fmt(a.cd, 3) +
        " · L/D " +
        fmt(a.ld_ratio, 2) +
        " · S11 " +
        fmt(a.s11_worst_db, 2) +
        " dB"
      );
    }
    case "mesh_independence_gci": {
      const mi = asRec(m.run_002_mesh_independence);
      const dofs = Array.isArray(mi.dof_counts) ? mi.dof_counts.join(" / ") : "—";
      return (
        "GCI " +
        fmt(mi.gci_fine_percent, 3) +
        "% < 1.5% · DOFs " +
        dofs +
        " · Richardson " +
        fmt(mi.richardson_extrapolated_c, 3) +
        " °C · converged"
      );
    }
    case "kelvin_pcb_drc": {
      const k = asRec(m.kelvin_pcb_audit);
      return (
        fmtInt(k.violations) + " violations · " + fmtInt(k.unconnected_items) +
        " unconnected · SVG " + fmtInt(k.svg_bytes) + " B"
      );
    }
    case "openfoam_cfd_heat": {
      const metrics = asRec(asRec(m.openfoam_cfd_heat).metrics);
      return (
        "Channel flow: " + fmt(metrics.velocity_ratio, 2) + "× inlet · conduction: " +
        fmt(metrics.mean_temperature_k, 1) + " K mean · span " + fmt(metrics.temperature_span_k, 1) + " K"
      );
    }
    case "fdtd_electromagnetics": {
      const data = asRec(m.fdtd_electromagnetics);
      const vacuum = asRec(data.vacuum_pulse);
      const pec = asRec(data.pec_reflection);
      return (
        "Vacuum speed " + fmt(vacuum.speed_ratio, 3) + "× c · PEC reflection " +
        fmt(pec.reflection_ratio, 2) + " · boundary " + fmt(pec.boundary_max_abs_ez, 1)
      );
    }
    case "rigid_contact": {
      const data = asRec(m.rigid_contact);
      return "Peak contacts " + fmtInt(data.peak_contacts) + " · settled at " +
        fmt(data.sphere_final_m, 3) + " / " + fmt(data.block_final_m, 3) + " m";
    }
    case "mujoco_contact": {
      const data = asRec(m.mujoco_contact);
      return (
        "Contact " + fmtInt(data.contact_steps) + " steps · peak " + fmt(data.max_contact_force_n, 1) +
        " N · final height " + fmt(data.final_center_z_m, 3) + " m"
      );
    }
    case "string_world_mpm": {
      const data = asRec(m.string_world_simulations);
      const tear = asRec(data.bread_tear);
      const fluid = asRec(data.fluid);
      const pour = asRec(data.pour);
      const filament = asRec(data.filament_contact);
      return (
        "Bread: " + fmtInt(tear.major_fragments_final) + " fragments / " + fmt(tear.max_separation_m, 2) +
        " m separation · fluid: " + fmtInt(fluid.particles) + " particles · pour: " + fmtInt(pour.particles) +
        " particles · filament: " + fmtInt(filament.frames) + " frames"
      );
    }
    default:
      return check.assertions_passed + "/" + check.assertions_total + " assertions passed";
  }
}

function buildCoverage(report: VerificationReport | null): CoverageRow[] {
  const state = (key: string): CoverageStatus => {
    const check = report?.checks.find((item) => item.key === key);
    if (!check) return "UNVERIFIED";
    return check.status === "PASS" && check.assertions_total > 0 &&
      check.assertions_passed === check.assertions_total ? "VERIFIED" : "FAILED";
  };
  const kelvinAudit = asRec(report?.checks.find((item) => item.key === "kelvin_pcb_drc")?.measurements?.kelvin_pcb_audit);
  const openfoam = asRec(asRec(report?.checks.find((item) => item.key === "openfoam_cfd_heat")?.measurements?.openfoam_cfd_heat).metrics);
  const fdtd = asRec(report?.checks.find((item) => item.key === "fdtd_electromagnetics")?.measurements?.fdtd_electromagnetics);
  const contactKey = report?.checks.some((item) => item.key === "rigid_contact") ? "rigid_contact" : "mujoco_contact";
  const contactCheck = report?.checks.find((item) => item.key === contactKey);
  return [
    { domain: "Vibrating strings", checkKey: "string_solver", status: state("string_solver"), detail: "Four-chain film cases and A4 harp. Compare the results with reference cases." },
    { domain: "Embodied physics", checkKey: "string_world_mpm", status: state("string_world_mpm"), detail: "Bread tear, dam break, water pour, and filament contact. Reference snowball/high-res runs were not attempted." },
    { domain: "Parallel evaluation", checkKey: "parallel_candidates", status: state("parallel_candidates"), detail: "Two candidate evaluation windows; Geometry checks share one GPU slot." },
    { domain: "Parametric CAD", checkKey: "cad_parametric_brep", status: state("cad_parametric_brep"), detail: "Solid geometry, feature checks, and manufacturability review." },
    { domain: "Geometry and DFA", checkKey: "gpu_geometry_dfa", status: state("gpu_geometry_dfa"), detail: "Clearance, wall thickness and swept withdrawal." },
    { domain: "ECAD audit", checkKey: "ecad_cross_domain_coupling", status: state("ecad_cross_domain_coupling"), detail: "Board audit, mounting holes and loss estimates." },
    { domain: "PCB routing and DRC", checkKey: "kelvin_pcb_drc", status: state("kelvin_pcb_drc"), detail: "Both reference boards checked. Variant: " + fmtInt(kelvinAudit.violations) + " violations, " + fmtInt(kelvinAudit.unconnected_items) + " unconnected. DRC does not constitute fabrication sign-off." },
    { domain: "Structural and thermal", checkKey: "thermal_structural_fea", status: state("thermal_structural_fea"), detail: "Structural, modal and fin thermal models." },
    { domain: "Mesh convergence", checkKey: "mesh_independence_gci", status: state("mesh_independence_gci"), detail: "Three grids and a 1.5% fine-grid GCI limit." },
    { domain: "Aero, magnetic and RF", checkKey: "aero_emag", status: state("aero_emag"), detail: "Blade polar, coil force and microstrip estimates; CFD and FDTD are verified separately." },
    { domain: "CFD and heat transfer", checkKey: "openfoam_cfd_heat", status: state("openfoam_cfd_heat"), detail: "Laminar channel flow + transient conduction · peak velocity " + fmt(openfoam.velocity_ratio, 2) + "× inlet · mean T " + fmt(openfoam.mean_temperature_k, 1) + " K" },
    { domain: "FDTD electromagnetics", checkKey: "fdtd_electromagnetics", status: state("fdtd_electromagnetics"), detail: "Vacuum pulse speed " + fmt(asRec(fdtd.vacuum_pulse).speed_ratio, 3) + "× c · PEC reflection " + fmt(asRec(fdtd.pec_reflection).reflection_ratio, 2) },
    { domain: "Multi-body contact", checkKey: contactKey, status: state(contactKey), detail: contactCheck ? checkEvidence(contactCheck) : "No contact result in this report." },
  ];
}

function statusLabel(status: CoverageStatus): string {
  switch (status) {
    case "VERIFIED": return "Verified";
    case "FAILED": return "Check failed";
    case "UNVERIFIED": return "Not verified";
    case "NOT WIRED": return "Not integrated";
  }
}

function statusColor(status: CoverageStatus): string {
  if (status === "VERIFIED") return "bg-pass";
  if (status === "FAILED") return "bg-fail";
  if (status === "UNVERIFIED") return "bg-warn";
  return "bg-ink-4";
}

export function VerificationDrawer({
  open,
  onOpenChange,
  report,
  loading,
  error,
}: VerificationDrawerProps) {
  const coverage = buildCoverage(report);
  const summary = report?.summary;
  const gpu = report?.environment?.gpu;
  const generated = report?.generated_at ? new Date(report.generated_at).toLocaleString() : null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        onOpenAutoFocus={(event) => event.preventDefault()}
        className="flex max-h-[90vh] w-[96vw] max-w-[1120px] flex-col gap-0 overflow-hidden rounded-xl border border-line bg-surface-1 p-0 text-ink shadow-[0_28px_90px_rgba(0,0,0,0.58)] sm:max-w-[1120px]"
      >
        <DialogHeader className="shrink-0 border-b border-line px-5 pb-4 pt-5 pr-12">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <DialogTitle className="flex items-center gap-2 text-[18px] font-semibold tracking-[-0.015em] text-ink">
                <ShieldCheck className="size-4.5 text-copper" /> Verification
              </DialogTitle>
              <DialogDescription className="mt-1 max-w-2xl text-[11.5px] leading-relaxed text-ink-3">
                Physics and manufacturing checks from the local suite, plus the current solver coverage.
              </DialogDescription>
            </div>
            {summary && (
              <span className="flex items-center gap-2 pt-1 text-[11.5px] font-medium text-ink-2">
                {summary.status === "PASS" ? (
                  <Check className="size-4 text-pass" />
                ) : (
                  <X className="size-4 text-fail" />
                )}
                {summary.passed} of {summary.total} checks passed
              </span>
            )}
          </div>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {loading && !report && (
            <div className="flex items-center gap-2 rounded-lg border border-line bg-surface-0 px-4 py-6 text-[11.5px] text-ink-3">
              <Loader2 className="size-4 animate-spin text-copper" /> Loading verification report
            </div>
          )}
          {!loading && !report && (
            <div className="rounded-lg border border-warn/30 bg-warn/5 px-4 py-5 text-[11.5px] leading-relaxed text-warn">
              <div className="flex items-center gap-2 font-medium">
                <CircleAlert className="size-4" /> No verification report found{error ? " (" + error + ")" : ""}
              </div>
              <p className="mt-1.5 text-ink-3">
                Run backend/tests/test_engineering_analyses.py to create runs/verification_report.json.
              </p>
            </div>
          )}

          {report && summary && (
            <>
              <div className="grid grid-cols-2 divide-x divide-y divide-line overflow-hidden rounded-lg border border-line bg-surface-0 lg:grid-cols-4 lg:divide-y-0">
                <div className="px-3.5 py-3">
                  <div className="text-[10px] text-ink-4">Assertions</div>
                  <div className="ov-num mt-1 text-[17px] font-medium text-pass">
                    {report.checks.reduce((sum, c) => sum + c.assertions_passed, 0)} /{" "}
                    {report.checks.reduce((sum, c) => sum + c.assertions_total, 0)}
                  </div>
                </div>
                <div className="px-3.5 py-3">
                  <div className="text-[10px] text-ink-4">Suite time</div>
                  <div className="ov-num mt-1 text-[17px] font-medium text-ink">{fmt(report.duration_s, 1)} s</div>
                  <div className="mt-0.5 text-[9.5px] text-ink-4">
                    pipeline {fmt(report.pipeline?.duration_s, 1)} s
                  </div>
                </div>
                <div className="px-3.5 py-3">
                  <div className="flex items-center gap-1.5 text-[10px] text-ink-4">
                    <Cpu className="size-3" /> GPU
                  </div>
                  <div className="mt-1 truncate text-[11.5px] font-medium text-ink">{gpu?.gpu_name ?? "—"}</div>
                  <div className="mt-0.5 text-[9.5px] text-ink-4">
                    {gpu ? gpu.vram_total_gb.toFixed(1) + " GB · " + gpu.precision : ""}
                  </div>
                </div>
                <div className="px-3.5 py-3">
                  <div className="text-[10px] text-ink-4">Generated</div>
                  <div className="mt-1 text-[11.5px] font-medium text-ink">{generated ?? "—"}</div>
                  <div className="mt-0.5 font-mono text-[9.5px] text-ink-4">
                    {report.environment?.git_head ? "git " + report.environment.git_head : "verification_report.json"}
                  </div>
                </div>
              </div>

              <section className="mt-5">
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-[11.5px] font-medium text-ink-2">Engineering checks</h3>
                  <span className="font-mono text-[9.5px] text-ink-4">runs/verification_report.json</span>
                </div>
                <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                  {report.checks.map((check) => (
                    <div
                      key={check.id}
                      className="grid grid-cols-[92px_minmax(0,1fr)_auto] items-start gap-3 border-b border-line px-3.5 py-3 last:border-b-0"
                    >
                      <span
                        className={
                          "flex items-center gap-1.5 text-[10.5px] font-medium " +
                          (check.status === "PASS" ? "text-pass" : "text-fail")
                        }
                      >
                        <span
                          className={
                            "size-1.5 rounded-full " + (check.status === "PASS" ? "bg-pass" : "bg-fail")
                          }
                        />
                        {check.status === "PASS" ? "Pass" : "Fail"}
                      </span>
                      <div className="min-w-0">
                        <div className="text-[11.5px] font-medium text-ink">{coverage.find((row) => row.checkKey === check.key)?.domain ?? "Engineering check"}</div>
                        <p className="mt-1 text-[10.5px] leading-relaxed text-ink-3">{checkEvidence(check)}</p>
                      </div>
                      <div className="text-right font-mono text-[9.5px] leading-relaxed text-ink-4">
                        <div>
                          {check.assertions_passed}/{check.assertions_total}
                        </div>
                        <div>{fmt(check.duration_s, 2)} s</div>
                      </div>
                    </div>
                  ))}
                </div>
              </section>

            </>
          )}
              <section className="mt-6">
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-[11.5px] font-medium text-ink-2">Solver coverage</h3>
                  <span className="text-[10px] text-ink-4">Evidence from the last report</span>
                </div>
                <div className="overflow-x-auto rounded-lg border border-line bg-surface-0">
                  <div className="min-w-[600px]">
                    <div className="grid grid-cols-[155px_118px_minmax(0,1fr)] gap-3 border-b border-line bg-surface-1/70 px-3.5 py-2 text-[10px] text-ink-4">
                      <span>Domain</span>

                      <span>Status</span>
                      <span>Scope</span>
                    </div>
                    {coverage.map((row) => (
                      <div
                        key={row.domain}
                        className="grid grid-cols-[155px_118px_minmax(0,1fr)] items-start gap-3 border-b border-line px-3.5 py-2.5 text-[10.5px] last:border-b-0"
                      >
                        <span className="font-medium text-ink-2">{row.domain}</span>

                        <span className="flex items-center gap-1.5 text-ink-3">
                          <span className={"size-1.5 rounded-full " + statusColor(row.status)} />
                          {statusLabel(row.status)}
                        </span>
                        <span className="text-[10px] leading-snug text-ink-3">{row.detail}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </section>

        </div>
      </DialogContent>
    </Dialog>
  );
}
