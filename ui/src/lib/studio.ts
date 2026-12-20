import type {
  AuthProviderId,
  AuthProviderOption,
  BotDefinition,
  FidelityMode,
  RunRecord,
} from "@/types/simulation";

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "";

export const WS_URL: string = (() => {
  const fromEnv = import.meta.env.VITE_WS_URL as string | undefined;
  if (fromEnv) return fromEnv;
  if (import.meta.env.DEV) return "ws://localhost:8000/ws/stream";
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return protocol + "//" + window.location.host + "/ws/stream";
})();

export const AUTH_PROVIDERS: AuthProviderOption[] = [
  {
    id: "claude-pro-max-oauth",
    vendor: "Anthropic",
    label: "Claude Pro / Max",
    shortLabel: "Claude Pro/Max",
    mode: "subscription_oauth",
    description: "Use the Claude OAuth session already signed in on this machine.",
    authHint: "Claude Pro/Max OAuth session",
    accent: "#cf7747",
  },
  {
    id: "chatgpt-plus-pro-oauth",
    vendor: "OpenAI",
    label: "ChatGPT Plus / Pro",
    shortLabel: "ChatGPT Plus/Pro",
    mode: "subscription_oauth",
    description: "Use the local Codex or ChatGPT OAuth session.",
    authHint: "ChatGPT OAuth session",
    accent: "#7fb08a",
  },
  {
    id: "antigravity-agy",
    vendor: "Google Antigravity",
    label: "Antigravity subscription",
    shortLabel: "Antigravity",
    mode: "subscription_oauth",
    description: "Route through an authenticated Antigravity (AGY) session.",
    authHint: "AGY OAuth or CLI session",
    accent: "#c9a45a",
  },
  {
    id: "opencode-subscription",
    vendor: "OpenCode",
    label: "OpenCode subscription",
    shortLabel: "OpenCode",
    mode: "subscription_oauth",
    description: "Use the session created by opencode auth login.",
    authHint: "opencode auth login session",
    accent: "#9aa9c1",
  },
  {
    id: "anthropic-api-key",
    vendor: "Anthropic",
    label: "Anthropic API key",
    shortLabel: "Anthropic API",
    mode: "api_key",
    description: "Send requests to the Anthropic API with a server-side key.",
    authHint: "ANTHROPIC_API_KEY",
    envVar: "ANTHROPIC_API_KEY",
    baseUrlEnv: "ANTHROPIC_BASE_URL",
    defaultBaseUrl: "https://api.anthropic.com",
    accent: "#cf7747",
  },
  {
    id: "openai-api-key",
    vendor: "OpenAI",
    label: "OpenAI API key",
    shortLabel: "OpenAI API",
    mode: "api_key",
    description: "Use an OpenAI key or an OpenAI-compatible gateway.",
    authHint: "OPENAI_API_KEY",
    envVar: "OPENAI_API_KEY",
    baseUrlEnv: "OPENAI_BASE_URL",
    defaultBaseUrl: "https://api.openai.com/v1",
    accent: "#7fb08a",
  },
  {
    id: "antigravity-api-key",
    vendor: "Google Antigravity",
    label: "Antigravity API key",
    shortLabel: "Antigravity API",
    mode: "api_key",
    description: "Run AGY dispatch without an interactive sign-in.",
    authHint: "ANTIGRAVITY_API_KEY",
    envVar: "ANTIGRAVITY_API_KEY",
    baseUrlEnv: "ANTIGRAVITY_BASE_URL",
    accent: "#c9a45a",
  },
  {
    id: "deepseek-api-key",
    vendor: "DeepSeek",
    label: "DeepSeek API key",
    shortLabel: "DeepSeek",
    mode: "api_key",
    description: "Use DeepSeek chat or reasoner models through its OpenAI-compatible API.",
    authHint: "DEEPSEEK_API_KEY",
    envVar: "DEEPSEEK_API_KEY",
    baseUrlEnv: "DEEPSEEK_BASE_URL",
    defaultBaseUrl: "https://api.deepseek.com/v1",
    accent: "#7c9cb5",
  },
  {
    id: "opencode-api-key",
    vendor: "OpenCode",
    label: "OpenCode API key",
    shortLabel: "OpenCode API",
    mode: "api_key",
    description: "Use an OpenCode key with an optional custom endpoint.",
    authHint: "OPENCODE_API_KEY",
    envVar: "OPENCODE_API_KEY",
    baseUrlEnv: "OPENCODE_BASE_URL",
    accent: "#9aa9c1",
  },
  {
    id: "openrouter-api-key",
    vendor: "OpenRouter",
    label: "OpenRouter API key",
    shortLabel: "OpenRouter",
    mode: "api_key",
    description: "Choose OpenRouter-hosted models with one key.",
    authHint: "OPENROUTER_API_KEY",
    envVar: "OPENROUTER_API_KEY",
    baseUrlEnv: "OPENROUTER_BASE_URL",
    defaultBaseUrl: "https://openrouter.ai/api/v1",
    accent: "#b39b74",
  },
  {
    id: "fireworks-nexus-auto",
    vendor: "Fireworks",
    label: "Fireworks Nexus",
    shortLabel: "Fireworks Nexus",
    mode: "api_key",
    description: "Default automatic model routing through Fireworks Nexus.",
    authHint: "FIREWORKS_API_KEY",
    envVar: "FIREWORKS_API_KEY",
    baseUrlEnv: "FIREWORKS_BASE_URL",
    defaultBaseUrl: "https://api.fireworks.ai/inference/v1",
    accent: "#cf7747",
  },
  {
    id: "ollama-local",
    vendor: "Local",
    label: "Ollama",
    shortLabel: "Ollama",
    mode: "local_endpoint",
    description: "Use an Ollama server on this machine or your network.",
    authHint: "OLLAMA_BASE_URL",
    envVar: "OLLAMA_API_KEY",
    baseUrlEnv: "OLLAMA_BASE_URL",
    defaultBaseUrl: "http://localhost:11434/v1",
    accent: "#8fae87",
  },
  {
    id: "lmstudio-local",
    vendor: "Local",
    label: "LM Studio",
    shortLabel: "LM Studio",
    mode: "local_endpoint",
    description: "Use the OpenAI-compatible server exposed by LM Studio.",
    authHint: "LMSTUDIO_BASE_URL",
    envVar: "LMSTUDIO_API_KEY",
    baseUrlEnv: "LMSTUDIO_BASE_URL",
    defaultBaseUrl: "http://localhost:1234/v1",
    accent: "#8fae87",
  },
];

export const DEFAULT_PROVIDER_ID: AuthProviderId = "fireworks-nexus-auto";

export function providerModeLabel(mode: AuthProviderOption["mode"]): string {
  if (mode === "subscription_oauth") return "Subscription OAuth";
  if (mode === "api_key") return "API key";
  return "Local endpoint";
}

export function providerModeShort(mode: AuthProviderOption["mode"]): string {
  if (mode === "subscription_oauth") return "OAuth";
  if (mode === "api_key") return "API key";
  return "Local";
}

export const BOTS: BotDefinition[] = [
  {
    id: "lead-architect",
    name: "Lead engineer",
    role: "Sets the requirements, keeps the manifest consistent and chooses the next design change.",
    color: "#cf7747",
  },
  {
    id: "cad-structural",
    name: "CAD and structures",
    role: "Builds the B-Rep part, checks clearances and wall thickness, then runs stress and modal checks.",
    color: "#7c9cb5",
  },
  {
    id: "ecad-emag",
    name: "ECAD and magnetics",
    role: "Audits the PCB, checks design rules and loss estimates, then passes magnetic loads to the model.",
    color: "#c9a45a",
  },
  {
    id: "gpu-cfd",
    name: "GPU solver and checks",
    role: "Runs the thermal grids, mesh study and final constraint checks.",
    color: "#8fae87",
  },
];

export interface PresetMission {
  id: string;
  title: string;
  subtitle: string;
  goal: string;
  fidelity: FidelityMode;
}

export const PRESET_MISSIONS: PresetMission[] = [
  {
    id: "esc-duct",
    title: "Drone ESC cooling duct",
    subtitle: "Duct, PCB and stator",
    goal: "Design a cooling duct and stator actuator around the 38 x 38 mm ESC board. Use the board audit to place the mounting bosses and estimate heat load, couple the stator force into the structural and thermal checks, and require a three-grid GCI below 1.5 percent.",
    fidelity: "tier2_gpu_mesh_study",
  },
  {
    id: "pcb-audit",
    title: "PCB mounting and DRC",
    subtitle: "Holes and trace limits",
    goal: "Audit the ESC power board. Confirm the four M3 mounting holes drive the enclosure bosses, check trace ampacity for 2 oz copper, and produce a clean board SVG with a manifest diff.",
    fidelity: "tier1_fast",
  },
  {
    id: "gci-study",
    title: "Thermal mesh study",
    subtitle: "Three grids and GCI",
    goal: "Run a three-grid h-refinement study on the fin-array junction temperature. Compute the Richardson extrapolated GCI and promote the design only if it stays below 1.5 percent.",
    fidelity: "tier2_gpu_mesh_study",
  },
  {
    id: "pareto-mutation",
    title: "Pareto mutation",
    subtitle: "Baseline to passing design",
    goal: "Revise the baseline duct by increasing fin count and height, widening the power traces and adding wall thickness. Re-run geometry, thermal and structural checks and report the best passing design.",
    fidelity: "tier2_gpu_mesh_study",
  },
];

export function getProvider(id: AuthProviderId): AuthProviderOption {
  return (
    AUTH_PROVIDERS.find((provider) => provider.id === id) ??
    AUTH_PROVIDERS.find((provider) => provider.id === DEFAULT_PROVIDER_ID) ??
    AUTH_PROVIDERS[0]
  );
}

export function fidelityLabel(fidelity: string): string {
  if (fidelity === "tier1_fast") return "Fast";
  if (fidelity === "tier2_gpu_mesh_study") return "Full mesh study";
  return fidelity;
}

export function precisionLabel(precision: string): string {
  if (precision === "fp16_mixed") return "FP16 mixed";
  if (precision === "fp32") return "FP32";
  return precision;
}

export function sortRuns(runs: RunRecord[]): RunRecord[] {
  return [...runs].sort((a, b) => a.run_id.localeCompare(b.run_id));
}

export function runColor(run: RunRecord, index = 0): string {
  if (run.is_pareto_optimal) return "var(--chart-positive)";
  if (run.status === "FAIL") return "var(--chart-negative)";
  const palette = ["var(--chart-2)", "var(--chart-4)", "var(--chart-3)", "var(--chart-5)"];
  return palette[index % palette.length] ?? "var(--chart-2)";
}

export function formatMetric(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return "—";
  return value.toFixed(digits);
}

export function formatDof(value: number): string {
  return new Intl.NumberFormat("en-US").format(Math.round(value));
}

export function clampScore(value: number): number {
  return Math.max(0, Math.min(100, value));
}

export function runRadarValues(run: RunRecord): Record<string, number> {
  const m = run.metrics;
  return {
    thermal: clampScore(((55 - m.max_junction_temp_c) / 55) * 100),
    structure: clampScore((m.von_mises_sf / 2.5) * 100),
    modal: clampScore((m.first_natural_freq_hz / 220) * 100),
    magnetic: clampScore((m.lorentz_pull_n / 18) * 100),
    mass: clampScore(((120 - m.total_mass_g) / 120) * 100),
    gci: clampScore(((1.5 - m.gci_fine_percent) / 1.5) * 100),
  };
}
