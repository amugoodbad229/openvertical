import {
  ChevronDown,
  Cpu,
  Download,
  ShieldCheck,
  Wifi,
  WifiOff,
} from "@/lib/keyline";
import { BrandMark } from "@/components/BrandMark";
import { API_BASE, precisionLabel, providerModeShort } from "@/lib/studio";
import type { AuthProviderOption, GpuSystemInfo, RunRecord } from "@/types/simulation";

interface TopNavBarProps {
  studyLabel?: string;
  system: GpuSystemInfo | null;
  systemError: string | null;
  provider: AuthProviderOption;
  onOpenProviders: () => void;
  verificationSummary: { total: number; passed: number; failed: number; status: string } | null;
  onOpenVerification: () => void;
  runs: RunRecord[];
  activeRunId: string | null;
  wsConnected: boolean;
}

export function TopNavBar({
  studyLabel = "ESC cooling duct",
  system,
  systemError,
  provider,
  onOpenProviders,
  verificationSummary,
  onOpenVerification,
  runs,
  activeRunId,
  wsConnected,
}: TopNavBarProps) {
  const exportRun =
    runs.find((run) => run.run_id === activeRunId) ??
    runs.find((run) => run.is_pareto_optimal) ??
    runs[runs.length - 1];

  const handleExport = () => {
    if (!exportRun) return;
    window.location.assign(API_BASE + "/api/export/" + exportRun.run_id);
  };

  return (
    <header className="relative z-30 flex h-12 shrink-0 items-center justify-between gap-4 border-b border-line bg-ground/82 px-3.5 backdrop-blur-md">
      <div className="flex min-w-0 items-center gap-2.5">
        <BrandMark className="size-7 shrink-0" />
        <span className="text-[14px] font-semibold tracking-[-0.01em] text-ink">OpenVertical</span>
        <span className="hidden h-4 w-px bg-line md:block" />
        <span className="hidden truncate text-[11.5px] text-ink-3 md:block">
          {studyLabel}
        </span>
      </div>

      <div className="hidden min-w-0 flex-1 items-center justify-center lg:flex">
        <div className="flex min-w-0 items-center gap-2 text-[11.5px] text-ink-3">
          <Cpu className="size-3.5 shrink-0 text-ink-4" />
          {system ? (
            <span className="truncate">
              <span className="text-ink-2">{system.gpu_name}</span>
              <span className="mx-2 text-line-strong">/</span>
              <span className="ov-num text-ink-2">
                {system.vram_free_gb.toFixed(1)} of {system.vram_total_gb.toFixed(1)} GB free
              </span>
              <span className="mx-2 hidden text-line-strong 2xl:inline">/</span>
              <span className="hidden 2xl:inline">{precisionLabel(system.precision)}</span>
            </span>
          ) : systemError ? (
            <span className="truncate text-fail">GPU telemetry unavailable</span>
          ) : (
            <span>Reading GPU</span>
          )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <span
          className="mr-1 hidden items-center gap-1.5 text-[11px] text-ink-3 xl:flex"
          title="WebSocket connection to the local backend"
        >
          {wsConnected ? (
            <Wifi className="size-3.5 text-pass" />
          ) : (
            <WifiOff className="size-3.5 text-warn" />
          )}
          {wsConnected ? "Live" : "Reconnecting"}
        </span>

        <button
          type="button"
          onClick={onOpenVerification}
          className="flex h-8 items-center gap-1.5 rounded-md px-2.5 text-[11.5px] text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
          aria-label="View verification"
          title="Open the engineering verification report"
        >
          <ShieldCheck
            className={
              "size-3.5 " +
              (verificationSummary?.status === "PASS"
                ? "text-pass"
                : verificationSummary
                  ? "text-fail"
                  : "text-ink-4")
            }
          />
          <span className="hidden sm:inline">{verificationSummary
            ? verificationSummary.passed + "/" + verificationSummary.total + " checks"
            : "Verification"}</span>
        </button>

        <button
          type="button"
          onClick={onOpenProviders}
          className="flex h-8 items-center gap-2 rounded-md px-2.5 text-left transition-colors hover:bg-surface-2"
          aria-label="Change provider"
          title="Switch provider and credentials"
        >
          <span className="size-1.5 rounded-full" style={{ backgroundColor: provider.accent }} />
          <span className="hidden flex-col leading-none sm:flex">
            <span className="text-[9.5px] text-ink-4">Provider</span>
            <span className="mt-1 text-[11.5px] font-medium text-ink-2">
              {provider.shortLabel}
              <span className="text-ink-4"> · {providerModeShort(provider.mode)}</span>
            </span>
          </span>
          <ChevronDown className="size-3.5 text-ink-4" />
        </button>

        <button
          type="button"
          onClick={handleExport}
          disabled={!exportRun}
          aria-label="Export run"
          className="flex h-8 items-center gap-1.5 rounded-md border border-line-strong bg-surface-1 px-2.5 text-[11.5px] font-medium text-ink transition-colors hover:border-copper/60 hover:bg-surface-2 disabled:opacity-40"
        >
          <Download className="size-3.5 text-copper" />
          <span className="hidden sm:inline">Export</span>
          {exportRun && <span className="ov-num hidden text-ink-3 md:inline">{exportRun.run_id}</span>}
        </button>
      </div>
    </header>
  );
}
