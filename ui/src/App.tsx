import { useCallback, useEffect, useMemo, useState } from "react";
import { DetailInspectorModal } from "@/components/DetailInspectorModal";
import { MountingTabStudy } from "@/components/MountingTabStudy";
import { MissionSidebar } from "@/components/MissionSidebar";
import { RunQueue } from "@/components/RunQueue";
import { ChartScatter, Layers, GitBranch, Waves } from "@/lib/keyline";
import { SimulationCanvas } from "@/components/SimulationCanvas";
import { StringLab } from "@/components/StringLab";
import { SubscriptionModal } from "@/components/SubscriptionModal";
import { TopNavBar } from "@/components/TopNavBar";
import { TradeoffDock } from "@/components/TradeoffDock";
import { VerificationDrawer } from "@/components/VerificationDrawer";
import { WorkflowStrip } from "@/components/WorkflowStrip";
import {
  API_BASE,
  AUTH_PROVIDERS,
  DEFAULT_PROVIDER_ID,
  WS_URL,
  getProvider,
} from "@/lib/studio";
import type {
  AuthProviderId,
  GpuSystemInfo,
  LedgerUpdateMessage,
  MissionStatus,
  MissionStatusMessage,
  ProviderListResponse,
  ProviderRoutingInfo,
  RunRecord,
  VerificationReport,
} from "@/types/simulation";

const PROVIDER_STORAGE_KEY = "openvertical.provider";

function readStoredProvider(): AuthProviderId {
  try {
    const stored = window.localStorage.getItem(PROVIDER_STORAGE_KEY);
    if (stored && AUTH_PROVIDERS.some((provider) => provider.id === stored)) {
      return stored as AuthProviderId;
    }
  } catch {
    /* storage unavailable */
  }
  return DEFAULT_PROVIDER_ID;
}

export default function App() {
  const [view, setView] = useState<"Workbench" | "CAD Study" | "STRING" | "Data" | "Workflow">("Workbench");
  const [system, setSystem] = useState<GpuSystemInfo | null>(null);
  const [systemError, setSystemError] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [wsConnected, setWsConnected] = useState(false);
  const [providerId, setProviderId] = useState<AuthProviderId>(readStoredProvider);
  const [providersOpen, setProvidersOpen] = useState(false);
  const [inspectedRunId, setInspectedRunId] = useState<string | null>(null);
  const [missionStatus, setMissionStatus] = useState<MissionStatus | null>(null);
  const [providerStatus, setProviderStatus] = useState<Record<string, ProviderRoutingInfo>>({});
  const [verificationOpen, setVerificationOpen] = useState(false);
  const [verificationReport, setVerificationReport] = useState<VerificationReport | null>(null);
  const [verificationLoading, setVerificationLoading] = useState(false);
  const [verificationError, setVerificationError] = useState<string | null>(null);

  const provider = useMemo(() => getProvider(providerId), [providerId]);

  // GPU / VRAM telemetry.
  useEffect(() => {
    let cancelled = false;
    fetch(`${API_BASE}/api/system`)
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return (await response.json()) as GpuSystemInfo;
      })
      .then((data) => {
        if (cancelled) return;
        setSystem(data);
        setSystemError(null);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setSystemError(error instanceof Error ? error.message : "unreachable");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Initial ledger fetch + low-frequency fallback sync.
  useEffect(() => {
    let cancelled = false;
    const loadRuns = () => {
      fetch(`${API_BASE}/api/runs`)
        .then(async (response) => {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          return (await response.json()) as RunRecord[];
        })
        .then((data) => {
          if (!cancelled && Array.isArray(data)) {
            setRuns((prev) => (JSON.stringify(prev) === JSON.stringify(data) ? prev : data));
          }
        })
        .catch(() => {
          /* WebSocket or next poll will retry */
        });
    };
    loadRuns();
    const timer = window.setInterval(loadRuns, 12_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  // Restore the current/latest mission state after a page reload.
  useEffect(() => {
    let cancelled = false;
    fetch(`${API_BASE}/api/missions/current`)
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return (await response.json()) as { mission: MissionStatus | null };
      })
      .then((data) => {
        if (!cancelled && data?.mission) setMissionStatus(data.mission);
      })
      .catch(() => {
        /* optional endpoint */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Server-side provider credential/endpoint status for the BYOS/BYOK modal.
  useEffect(() => {
    let cancelled = false;
    fetch(`${API_BASE}/api/providers`)
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return (await response.json()) as ProviderListResponse;
      })
      .then((data) => {
        if (cancelled || !Array.isArray(data.providers)) return;
        const map: Record<string, ProviderRoutingInfo> = {};
        for (const provider of data.providers) map[provider.id] = provider;
        setProviderStatus(map);
      })
      .catch(() => {
        /* provider status is optional; static registry still works */
      });
    return () => {
      cancelled = true;
    };
  }, [providersOpen]);

  // Phase 6 engineering verification report (runs/verification_report.json via /artifacts).
  useEffect(() => {
    let cancelled = false;
    setVerificationLoading(true);
    fetch(API_BASE + "/artifacts/verification_report.json")
      .then(async (response) => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return (await response.json()) as VerificationReport;
      })
      .then((data) => {
        if (cancelled) return;
        setVerificationReport(data);
        setVerificationError(null);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setVerificationReport(null);
        setVerificationError(error instanceof Error ? error.message : "unreachable");
      })
      .finally(() => {
        if (!cancelled) setVerificationLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [verificationOpen]);

  // Live WebSocket stream: ws://localhost:8000/ws/stream (dev) or same-origin /ws/stream.
  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;
    let retryTimer: number | undefined;

    const connect = () => {
      if (disposed) return;
      try {
        socket = new WebSocket(WS_URL);
      } catch {
        retryTimer = window.setTimeout(connect, 2500);
        return;
      }
      socket.onopen = () => {
        if (!disposed) setWsConnected(true);
      };
      socket.onmessage = (event) => {
        if (disposed) return;
        try {
          const message = JSON.parse(String(event.data)) as
            | LedgerUpdateMessage
            | MissionStatusMessage;
          if (message.type === "ledger_update" && Array.isArray(message.runs)) {
            const nextRuns = message.runs;
            setRuns((prev) => (JSON.stringify(prev) === JSON.stringify(nextRuns) ? prev : nextRuns));
          } else if (message.type === "mission_status" && message.mission) {
            setMissionStatus(message.mission);
          }
        } catch {
          /* ignore malformed frames */
        }
      };
      socket.onclose = () => {
        if (disposed) return;
        setWsConnected(false);
        retryTimer = window.setTimeout(connect, 2000);
      };
      socket.onerror = () => {
        socket?.close();
      };
    };

    connect();
    return () => {
      disposed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      socket?.close();
    };
  }, []);

  const handleSelectProvider = useCallback((id: AuthProviderId) => {
    setProviderId(id);
    try {
      window.localStorage.setItem(PROVIDER_STORAGE_KEY, id);
    } catch {
      /* storage unavailable */
    }
  }, []);

  const handleInspectRun = useCallback((run: RunRecord) => {
    setInspectedRunId(run.run_id);
  }, []);

  const inspectedRun = useMemo(
    () => runs.find((run) => run.run_id === inspectedRunId) ?? null,
    [runs, inspectedRunId],
  );

  const activeRunId = useMemo(() => {
    if (inspectedRunId) return inspectedRunId;
    const pareto = runs.find((run) => run.is_pareto_optimal);
    if (pareto) return pareto.run_id;
    return runs.length > 0 ? runs[runs.length - 1].run_id : null;
  }, [inspectedRunId, runs]);

  return (
    <div className="ov-shell flex flex-col bg-ground text-ink">
      <div className="relative z-10 flex h-full min-h-0 flex-col">
        <TopNavBar
          studyLabel={view === "CAD Study" ? "Mounting tab" : undefined}
          system={system}
          systemError={systemError}
          provider={provider}
          onOpenProviders={() => setProvidersOpen(true)}
          verificationSummary={verificationReport?.summary ?? null}
          onOpenVerification={() => setVerificationOpen(true)}
          runs={runs}
          activeRunId={activeRunId}
          wsConnected={wsConnected}
        />

        <div className={"ov-grid min-h-0 flex-1" + (view === "STRING" || view === "CAD Study" ? " ov-grid-string" : "")}>
          <MissionSidebar provider={provider} missionStatus={missionStatus}
            onAccepted={(response) => setMissionStatus((previous) => {
              if (previous?.mission_id === response.mission_id || !response.mission_id) return previous;
              return {
                mission_id: response.mission_id, goal: response.goal, fidelity: response.fidelity,
                provider: response.provider, status: "RUNNING", stage: "queued", progress: 2,
                message: "Waiting for solver updates", active_run_id: null,
                runs: { run_001: "QUEUED", run_002: "QUEUED" }, pareto_run: null,
                execution: response.execution ?? "local_orchestrator", started_at: new Date().toISOString(), finished_at: null,
              };
            })} />
          <main className="ov-center flex min-h-0 min-w-0 flex-col">
            <nav className="ov-pane-header justify-start gap-1 p-1.5 overflow-x-auto" aria-label="Study views">
              {([["Workbench", Layers], ["CAD Study", Layers], ["STRING", Waves], ["Data", ChartScatter], ["Workflow", GitBranch]] as const).map(([label, Icon]) => (
                <button key={label} type="button" aria-pressed={view === label} onClick={() => setView(label)}
                  className={"flex h-7 shrink-0 items-center gap-1.5 rounded px-2.5 text-[11px] " +
                    (view === label ? "bg-surface-3 text-ink" : "text-ink-3 hover:bg-surface-2")}>
                  <Icon className="size-3.5" />{label}
                </button>
              ))}
            </nav>
            {view === "Workbench" && <SimulationCanvas runs={missionStatus?.status === "RUNNING" ? runs.filter((run) => missionStatus.runs[run.run_id] === run.status) : runs} activeRunId={activeRunId}
              onInspectRun={handleInspectRun} wsConnected={wsConnected} missionStatus={missionStatus} />}
            {view === "CAD Study" && <MountingTabStudy />}
            {view === "STRING" && <StringLab onOpenVerification={() => setVerificationOpen(true)} />}
            {view === "Data" && <div className="min-h-0 flex-1 overflow-y-auto">
              <TradeoffDock runs={runs} activeRunId={activeRunId} onInspectRun={handleInspectRun} />
            </div>}
            {view === "Workflow" && <WorkflowStrip runs={runs} missionStatus={missionStatus}
              onOpenVerification={() => setVerificationOpen(true)} verificationSummary={verificationReport?.summary ?? null} />}
          </main>
          {view !== "STRING" && view !== "CAD Study" && <RunQueue runs={runs} mission={missionStatus} selected={activeRunId} onInspect={handleInspectRun} />}
        </div>
      </div>

      <SubscriptionModal
        open={providersOpen}
        onOpenChange={setProvidersOpen}
        providerId={providerId}
        onSelectProvider={handleSelectProvider}
        providerStatus={providerStatus}
      />

      <VerificationDrawer
        open={verificationOpen}
        onOpenChange={setVerificationOpen}
        report={verificationReport}
        loading={verificationLoading}
        error={verificationError}
      />

      <DetailInspectorModal
        run={inspectedRun}
        onOpenChange={(open) => {
          if (!open) setInspectedRunId(null);
        }}
      />
    </div>
  );
}
