/**
 * TypeScript contracts mirroring the OpenVertical FastAPI gateway
 * (backend/server.py) and runs/ledger.json.
 */

export type RunStatus = "PASS" | "FAIL";

export type FidelityMode = "tier1_fast" | "tier2_gpu_mesh_study";

export type AuthProviderId =
  | "claude-pro-max-oauth"
  | "chatgpt-plus-pro-oauth"
  | "antigravity-agy"
  | "opencode-subscription"
  | "anthropic-api-key"
  | "openai-api-key"
  | "antigravity-api-key"
  | "deepseek-api-key"
  | "opencode-api-key"
  | "openrouter-api-key"
  | "fireworks-nexus-auto"
  | "ollama-local"
  | "lmstudio-local";

export type AuthMode = "subscription_oauth" | "api_key" | "local_endpoint";

export interface ProviderRoutingInfo {
  id: string;
  vendor: string;
  label: string;
  short_label: string;
  mode: AuthMode;
  description: string;
  auth_hint: string;
  accent: string;
  env_var: string | null;
  base_url_env: string | null;
  default_base_url: string | null;
  base_url: string | null;
  configured: boolean;
  credential_source: string;
  missing: string[];
  api_key_present: boolean;
  warning: string | null;
}

export interface ProviderListResponse {
  default_provider: string;
  providers: ProviderRoutingInfo[];
}

export interface RunMetrics {
  min_clearance_mm: number;
  min_wall_mm: number;
  disassembly_passed: boolean;
  max_junction_temp_c: number;
  pressure_drop_pa: number;
  drc_errors: number;
  von_mises_sf: number;
  first_natural_freq_hz: number;
  lorentz_pull_n: number;
  total_mass_g: number;
  gci_fine_percent: number;
}

export interface MeshIndependence {
  discretization_levels: string[];
  dof_counts: number[];
  qoi_name: string;
  qoi_values: number[];
  observed_order_p: number;
  gci_fine_percent: number;
  converged: boolean;
}

export interface RunArtifacts {
  step: string;
  glb_heatmap: string;
  runout_report: string;
  pcb_file: string;
  pcb_svg: string;
  audit_json: string;
}

export interface CanvasPosition {
  x: number;
  y: number;
}

export interface RunRecord {
  run_id: string;
  parent_id: string | null;
  mutation_label: string;
  status: RunStatus;
  is_pareto_optimal: boolean;
  fidelity: FidelityMode | string;
  canvas_position: CanvasPosition;
  metrics: RunMetrics;
  mesh_independence: MeshIndependence;
  artifacts: RunArtifacts;
}

export interface GpuSystemInfo {
  gpu_name: string;
  vram_total_gb: number;
  vram_free_gb: number;
  discretization_levels: string[];
  dof_schedule: number[];
  precision: string;
}

export interface CoupledInterfaces {
  pcb_mounting_holes_mm: number[][];
  ecad_to_thermal_heat_load_w: number;
  emag_to_structural_force_n: number;
  cfd_to_shell_pressure_pa: number;
}

export type ConstraintOp = "<" | "<=" | ">" | ">=" | "==";

export interface ConstraintRule {
  metric: string;
  op: ConstraintOp;
  target: number;
  unit: string;
}

export interface AssemblyManifest {
  project_name: string;
  run_id: string;
  parent_run_id: string | null;
  mutation_summary: string;
  fidelity: FidelityMode | string;
  active_domains: string[];
  parameters: Record<string, number>;
  coupled_interfaces: CoupledInterfaces;
  constraints: ConstraintRule[];
}

export interface RunoutSummary {
  static_passed: boolean;
  min_clearance_mm: number;
  max_overlap_mm3: number;
  wall_passed: boolean;
  min_wall_mm: number;
  disassembly_passed: boolean;
  certified_travel_mm: number | null;
}

export interface RunoutReport {
  run_id: string;
  tool: string;
  version: string;
  device: string;
  exit_codes: {
    check: number;
    wall: number;
    swept: number;
  };
  checks: {
    static_clearance: Record<string, unknown>;
    wall_thickness: Record<string, unknown>;
    disassembly_sweep: Record<string, unknown>;
  };
  summary: RunoutSummary;
}

export interface LedgerUpdateMessage {
  type: "ledger_update";
  runs: RunRecord[];
}

export interface MissionResponse {
  status: string;
  mission_id?: string;
  execution?: string;
  message?: string;
  goal: string;
  fidelity: string;
  provider: string;
  provider_label?: string;
  provider_mode?: AuthMode;
  provider_configured?: boolean;
  provider_warning?: string | null;
}

export type MissionRunPhase = "RUNNING" | "COMPLETED" | "FAILED";

export interface MissionStatus {
  mission_id: string;
  goal: string;
  fidelity: string;
  provider: string;
  provider_routing?: ProviderRoutingInfo | null;
  status: MissionRunPhase;
  stage: string;
  progress: number;
  message: string;
  active_run_id: string | null;
  runs: Record<string, RunStatus | "QUEUED" | "RUNNING" | "ERROR">;
  tasks?: Record<string, {
    status: "queued" | "running" | "completed" | "failed" | "blocked";
    depends_on: string[];
    started_at?: string;
    finished_at?: string;
  }>;
  pareto_run: string | null;
  execution: string;
  started_at: string;
  finished_at: string | null;
}

export interface MissionStatusMessage {
  type: "mission_status";
  mission: MissionStatus;
}

export interface AuthProviderOption {
  id: AuthProviderId;
  vendor: string;
  label: string;
  shortLabel: string;
  mode: AuthMode;
  description: string;
  authHint: string;
  envVar?: string;
  baseUrlEnv?: string;
  defaultBaseUrl?: string;
  accent: string;
}

export interface BotDefinition {
  id: string;
  name: string;
  role: string;
  color: string;
}

export type BotStatus = "queued" | "active" | "complete" | "blocked";

/* ------------------------------------------------------------------ */
/* Run audit.json (physics + ECAD evidence produced by the pipeline)  */
/* ------------------------------------------------------------------ */

export interface AuditEmag {
  emag_force_n: number;
  emag_force_vector_n: number[];
  mean_radial_b_t: number;
  mean_b_magnitude_t: number;
  coil_radius_mm: number;
  turns: number;
  current_a: number;
  magpylib_version?: string;
}

export interface AuditAero {
  pressure_drop_pa: number;
  fan_pressure_rise_pa: number;
  fan_margin_pa: number;
  cl: number;
  cd: number;
  cm: number;
  ld_ratio: number;
  analysis_confidence: number;
  reynolds: number;
  mach: number;
  air_density_kg_m3: number;
  airfoil: string;
  alpha_deg: number;
  neuralfoil_version?: string;
}

export interface AuditRf {
  z0_ohm: number;
  effective_er: number;
  trace_inductance_nh: number;
  trace_resistance_ohm: number;
  s11_worst_db: number;
  s11_10mhz_db: number;
  return_loss_ok: boolean;
}

export interface AuditWarpStructural {
  area_mm2: number;
  inertia_mm4: number;
  von_mises_mpa: number;
  von_mises_sf: number;
  sigma_bending_max_mpa: number;
  sigma_hoop_mpa: number;
  first_natural_freq_hz: number;
  duct_mass_g: number;
  pcb_mass_g: number;
  total_mass_g: number;
  device: string;
}

export interface AuditThermalGrid {
  level: string;
  n_cells: number;
  dof_count: number;
  T_j: number;
  T_base: number;
}

export interface RunAudit {
  run_id: string;
  drc_errors: number;
  erc_errors?: number;
  ecad_engine?: string;
  kelvin_cli_available?: boolean;
  checks?: Array<{ name: string; passed: boolean }>;
  violations?: unknown[];
  ecad_thermal?: {
    trace_resistance_ohm: number;
    trace_joule_loss_w: number;
    mosfet_cond_loss_w: number;
    switching_loss_w: number;
    heat_load_w: number;
  };
  kicad_happy?: {
    available?: boolean;
    engine?: string;
    fallback_used?: boolean;
    statistics?: {
      footprint_count?: number;
      routed_nets?: number;
      unrouted_net_count?: number;
      net_count?: number;
    };
    dfm_summary?: { violation_count?: number };
    design_rule_compliance?: { compliant?: boolean };
    connectivity?: { routed_nets?: number; unrouted_count?: number; total_nets_with_pads?: number };
  };
  emag_aero_rf?: {
    emag: AuditEmag;
    aero: AuditAero;
    rf: AuditRf;
  };
  warp_physics?: {
    structural: AuditWarpStructural;
    thermal_grids: AuditThermalGrid[];
    device?: string;
  };
  mounting_holes_mm?: number[][];
  cad_engine?: string;
  agentcad?: {
    engine: string;
    version?: string;
    version_number?: number;
    check_spec_passed: boolean;
    check_spec_features?: Array<{ name: string; type?: string; passed: boolean }>;
    mesh_watertight?: boolean;
    mesh_manifold?: boolean;
    delivery_ready?: boolean;
  };
  cad_skills?: {
    skill_pack: string;
    verdict: string;
    counts: { pass: number; warn: number; fail: number };
    checks: Array<{
      id: string;
      process: string;
      feature: string;
      rule: string;
      measured: string;
      limit: string;
      status: "pass" | "warn" | "fail";
      impact: string;
      fix: string;
      source: string;
    }>;
    dfam_fdm?: {
      status: string;
      actionable_overhangs?: number;
      actionable_area_mm2?: number;
      note?: string;
    };
    tolerance_stackup?: {
      status: string;
      nominal_gap_mm?: number;
      worst_case_min_mm?: number;
      rss_min_mm?: number;
      mc_reject_ppm?: number;
      worst_case_ok?: boolean;
      rss_ok?: boolean;
    };
    fmea?: {
      status: string;
      n_modes?: number;
      n_high_ap?: number;
      n_flagged?: number;
      top5?: Array<{ item: string; failure_mode: string; RPN: number; AP: string }>;
    };
  };
  string_world?: {
    engine: string;
    status: string;
    scope_note?: string;
    exercises?: {
      film_chains?: {
        status: string;
        verified: boolean;
        trials?: number;
        report_url?: string;
        audio?: string;
        report_bytes?: number;
        audio_bytes?: number;
        best?: {
          method?: string;
          substeps?: string | number;
          max_chain_residual?: number;
          feedback?: string;
          chain_checks?: Array<Record<string, unknown>>;
        };
      };
      a4_harp?: {
        status: string;
        verified: boolean;
        trials?: number;
        target_um?: number;
        report_url?: string;
        report_bytes?: number;
        best?: {
          method?: string;
          substeps?: number;
          rms_um?: number;
          control_rms_um?: number;
          source_sha256?: string;
        };
      };
    };
  };
}

/* ------------------------------------------------------------------ */
/* Phase 6 verification report (runs/verification_report.json)        */
/* ------------------------------------------------------------------ */

export interface VerificationCheck {
  id: number;
  key: string;
  name: string;
  status: "PASS" | "FAIL";
  duration_s: number;
  assertions_total: number;
  assertions_passed: number;
  measurements: Record<string, unknown>;
  error: string | null;
}

export interface VerificationReport {
  report_version: string;
  suite: string;
  generated_at: string;
  duration_s: number;
  environment?: {
    gpu?: GpuSystemInfo;
    tools_available?: Record<string, boolean>;
    python_version?: string;
    git_head?: string | null;
  };
  pipeline?: {
    regenerated?: boolean;
    duration_s?: number;
    runs?: Record<string, { status: string; is_pareto_optimal?: boolean }>;
  };
  checks: VerificationCheck[];
  summary: { total: number; passed: number; failed: number; status: "PASS" | "FAIL" };
}
