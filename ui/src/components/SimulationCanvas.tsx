import { useEffect, useMemo, useRef, useState } from "react";
import { createMarks, type GpuCanvas as GpuCanvasHandle } from "gpucanvas";
import { CanvasNode, GpuCanvas, useGpuCanvas } from "gpucanvas/react";
import {
  ArrowUpRight,
  Maximize2,
  Star,
  Wifi,
  WifiOff,
} from "@/lib/keyline";
import { BOTS, fidelityLabel, sortRuns } from "@/lib/studio";
import type { MissionStatus, RunRecord } from "@/types/simulation";

const CARD_W = 392;
const CARD_H = 288;
const CARD_GAP = 148;

interface SimulationCanvasProps {
  runs: RunRecord[];
  activeRunId: string | null;
  onInspectRun: (run: RunRecord) => void;
  wsConnected: boolean;
  missionStatus?: MissionStatus | null;
}

function cardPosition(run: RunRecord, index: number): { x: number; y: number } {
  const pos = run.canvas_position;
  if (pos && Number.isFinite(pos.x) && Number.isFinite(pos.y) && pos.x >= 0 && pos.y >= 0) {
    return { x: pos.x, y: pos.y };
  }
  return { x: 80 + index * (CARD_W + 64), y: 80 };
}

function computePositions(runs: RunRecord[]): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  const placed: Array<{ x: number; y: number }> = [];
  runs.forEach((run, index) => {
    const base = cardPosition(run, index);
    let x = base.x;
    const y = base.y;
    for (const p of placed) {
      const sameRow = Math.abs(p.y - y) < CARD_H * 0.75;
      const tooTight = x < p.x + CARD_W + CARD_GAP && x + CARD_W + CARD_GAP > p.x;
      if (sameRow && tooTight) x = p.x + CARD_W + CARD_GAP;
    }
    const pos = { x, y };
    positions.set(run.run_id, pos);
    placed.push(pos);
  });
  return positions;
}

function RunCard({
  run,
  parent,
  active,
  onInspect,
}: {
  run: RunRecord;
  parent: RunRecord | null;
  active: boolean;
  onInspect: (run: RunRecord) => void;
}) {
  const m = run.metrics;
  const pass = run.status === "PASS";
  const gates = [
    { label: "Junction", ok: m.max_junction_temp_c < 55 },
    { label: "Wall", ok: m.min_wall_mm >= 1.2 },
    { label: "Clearance", ok: m.min_clearance_mm >= 0.05 },
    { label: "DRC", ok: m.drc_errors === 0 },
    { label: "Safety factor", ok: m.von_mises_sf >= 2.5 },
    { label: "Mode", ok: m.first_natural_freq_hz >= 220 },
    { label: "Lorentz", ok: m.lorentz_pull_n >= 18 },
    { label: "Mass", ok: m.total_mass_g <= 120 },
    { label: "GCI", ok: m.gci_fine_percent < 1.5 && run.mesh_independence.converged },
  ];
  const failedGates = gates.filter((gate) => !gate.ok);
  const delta = parent
    ? {
        tj: m.max_junction_temp_c - parent.metrics.max_junction_temp_c,
        sf: m.von_mises_sf - parent.metrics.von_mises_sf,
        mass: m.total_mass_g - parent.metrics.total_mass_g,
      }
    : null;

  const borderColor = active
    ? "var(--primary)"
    : run.is_pareto_optimal
      ? "rgba(207, 119, 71, 0.58)"
      : pass
        ? "var(--border)"
        : "rgba(217, 119, 106, 0.5)";
  const shadow = run.is_pareto_optimal
    ? "0 0 0 1px rgba(207,119,71,0.18), 0 18px 44px rgba(0,0,0,0.34)"
    : "0 14px 36px rgba(0,0,0,0.26)";

  const metrics = [
    {
      label: "Junction",
      value: m.max_junction_temp_c.toFixed(1),
      unit: "°C",
      ok: m.max_junction_temp_c < 55,
    },
    {
      label: "Wall",
      value: m.min_wall_mm.toFixed(2),
      unit: "mm",
      ok: m.min_wall_mm >= 1.2,
    },
    {
      label: "Clearance",
      value: m.min_clearance_mm.toFixed(2),
      unit: "mm",
      ok: m.min_clearance_mm >= 0.05,
    },
    {
      label: "GCI",
      value: m.gci_fine_percent.toFixed(3),
      unit: "%",
      ok: m.gci_fine_percent < 1.5,
    },
    {
      label: "Safety factor",
      value: m.von_mises_sf.toFixed(1),
      unit: "×",
      ok: m.von_mises_sf >= 2.5,
    },
    {
      label: "Mass",
      value: m.total_mass_g.toFixed(1),
      unit: "g",
      ok: m.total_mass_g <= 120,
    },
  ];

  return (
    <button
      type="button"
      onClick={() => onInspect(run)}
      aria-label={"Inspect " + run.run_id + " — " + run.status}
      className="group relative flex h-full w-full cursor-pointer flex-col rounded-xl px-4 pb-3 pt-3.5 text-left outline-none transition-[transform,border-color,box-shadow] duration-150 hover:-translate-y-0.5"
      style={{
        background: "var(--card)",
        border: "1px solid " + borderColor,
        boxShadow: shadow,
        color: "var(--foreground)",
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-baseline gap-2.5">
            <span className="ov-num text-[15px] font-medium tracking-[-0.01em] text-ink">
              {run.run_id}
            </span>
            <span className="text-[10px] text-ink-4">{fidelityLabel(run.fidelity)}</span>
          </div>
          <p className="mt-1 line-clamp-2 max-w-[280px] text-[11px] leading-snug text-ink-3">
            {run.mutation_label}
          </p>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          <span
            className={
              "flex items-center gap-1.5 text-[11px] font-medium " + (pass ? "text-pass" : "text-fail")
            }
          >
            <span
              className="size-1.5 rounded-full"
              style={{ backgroundColor: pass ? "var(--chart-positive)" : "var(--chart-negative)" }}
            />
            {pass ? "Pass" : "Fail"}
          </span>
          {run.is_pareto_optimal && (
            <span className="flex items-center gap-1 text-[10px] text-copper-2">
              <Star className="size-3 fill-copper text-copper" /> Best result
            </span>
          )}
          <span className="text-[9.5px] text-ink-4">
            {failedGates.length === 0 ? "9 of 9 gates" : failedGates.length + " failed gates"}
          </span>
        </div>
      </div>

      {delta && parent && (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[9.5px]">
          <span className="text-ink-4">vs {parent.run_id}</span>
          <span className={delta.tj <= 0 ? "text-pass" : "text-fail"}>
            Tj {delta.tj > 0 ? "+" : ""}
            {delta.tj.toFixed(1)} °C
          </span>
          <span className={delta.sf >= 0 ? "text-pass" : "text-fail"}>
            SF {delta.sf > 0 ? "+" : ""}
            {delta.sf.toFixed(1)}
          </span>
          <span className="text-ink-3">
            mass {delta.mass > 0 ? "+" : ""}
            {delta.mass.toFixed(1)} g
          </span>
        </div>
      )}

      <div className="mt-3 grid grid-cols-3 overflow-hidden rounded-lg border border-line bg-surface-0/55">
        {metrics.map((metric, index) => (
          <div
            key={metric.label}
            className={
              "border-line px-2.5 py-2 " +
              (index < 3 ? "border-b " : "") +
              (index % 3 !== 2 ? "border-r " : "")
            }
          >
            <div className="text-[9.5px] text-ink-4">{metric.label}</div>
            <div
              className={
                "ov-num mt-1 text-[14px] font-medium leading-none " + (metric.ok ? "text-ink" : "text-fail")
              }
            >
              {metric.value}
              <span className="ml-1 font-sans text-[9.5px] font-normal text-ink-4">{metric.unit}</span>
            </div>
          </div>
        ))}
      </div>

      <div className="mt-auto flex items-end justify-between gap-3 border-t border-line pt-2.5">
        <span
          className={
            "min-w-0 truncate text-[10px] " + (failedGates.length === 0 ? "text-ink-3" : "text-fail")
          }
        >
          {failedGates.length === 0
            ? "All gates passed"
            : "Failed: " + failedGates.map((gate) => gate.label).join(", ")}
        </span>
        <span className="flex shrink-0 items-center gap-1 text-[10.5px] text-ink-3 transition-colors group-hover:text-copper">
          Open <ArrowUpRight className="size-3" />
        </span>
      </div>
    </button>
  );
}

function CanvasMarks({
  runs,
  positions,
  onInspectRun,
  running,
}: {
  runs: RunRecord[];
  positions: Map<string, { x: number; y: number }>;
  onInspectRun: (run: RunRecord) => void;
  running: boolean;
}) {
  const canvas = useGpuCanvas();
  const inspectRef = useRef(onInspectRun);
  inspectRef.current = onInspectRun;

  useEffect(() => {
    if (!canvas) return;
    const marks = createMarks(canvas);

    for (const run of runs) {
      if (!run.parent_id) continue;
      const parent = positions.get(run.parent_id);
      const child = positions.get(run.run_id);
      if (!parent || !child) continue;
      marks.connect(
        { x: parent.x + CARD_W, y: parent.y + CARD_H / 2 },
        { x: child.x, y: child.y + CARD_H / 2 },
        { label: "Mutation", color: "#b4a9fa", dashed: true },
      );
    }

    for (const run of runs) {
      if (!run.is_pareto_optimal) continue;
      const p = positions.get(run.run_id);
      if (!p) continue;
      marks.pin(
        { x: p.x + CARD_W - 10, y: p.y + 10 },
        {
          label: "Best",
          text: "Pareto-optimal design",
          color: "#7fb08a",
          onClick: () => inspectRef.current(run),
        },
      );
    }

    const anchors = runs
      .map((run) => positions.get(run.run_id))
      .filter((p): p is { x: number; y: number } => Boolean(p));
    let raf = 0;
    let cursors: Array<{ move: (point: { x: number; y: number }) => void }> = [];
    if (running && anchors.length > 0) {
      cursors = BOTS.map((bot) => marks.cursor(bot.name, { color: bot.color }));
      const started = performance.now();
      const tick = (now: number) => {
        const t = (now - started) / 1000;
        cursors.forEach((cursor, index) => {
          const anchor = anchors[index % anchors.length]!;
          const slot = Math.floor(index / anchors.length);
          const phase = t * (0.36 + index * 0.05) + index * 1.35;
          const px = anchor.x + CARD_W * (0.26 + 0.48 * (0.5 + 0.5 * Math.sin(phase)));
          const py = anchor.y + CARD_H + 18 + slot * 18 + 3 * Math.sin(phase * 1.6);
          cursor.move({ x: px, y: py });
        });
        raf = requestAnimationFrame(tick);
      };
      raf = requestAnimationFrame(tick);
    }

    const fitTimer = window.setTimeout(() => {
      try {
        canvas.fit(64);
      } catch {
        /* canvas may be gone */
      }
    }, 160);

    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(fitTimer);
      marks.destroy();
    };
  }, [canvas, runs, positions, running]);

  return null;
}

export function SimulationCanvas({
  runs,
  activeRunId,
  onInspectRun,
  wsConnected,
  missionStatus = null,
}: SimulationCanvasProps) {
  const sorted = useMemo(() => sortRuns(runs), [runs]);
  const positions = useMemo(() => computePositions(sorted), [sorted]);
  const canvasRef = useRef<GpuCanvasHandle | null>(null);
  const containerRef = useRef<HTMLElement | null>(null);
  const [mode, setMode] = useState<"gpu" | "dom" | null>(null);
  const [stats, setStats] = useState<{ nodes: number; visible: number; frameMs: number } | null>(null);

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    let timer = 0;
    const observer = new ResizeObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        try {
          canvasRef.current?.fit(64);
        } catch {
          /* canvas may not be ready */
        }
      }, 140);
    });
    observer.observe(element);
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
    };
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      try {
        const s = canvas.getStats();
        setStats({ nodes: s.nodes, visible: s.visible, frameMs: s.frameMs });
      } catch {
        /* ignore */
      }
    }, 900);
    return () => window.clearInterval(timer);
  }, []);

  const handleReady = (canvas: GpuCanvasHandle) => {
    canvasRef.current = canvas;
    setMode(canvas.mode);
    try {
      const s = canvas.getStats();
      setStats({ nodes: s.nodes, visible: s.visible, frameMs: s.frameMs });
    } catch {
      /* ignore */
    }
  };

  const handleFit = () => {
    try {
      canvasRef.current?.fit(64);
    } catch {
      /* ignore */
    }
  };

  const running = missionStatus?.status === "RUNNING";

  return (
    <section ref={containerRef} className="relative min-h-0 flex-1 overflow-hidden">
      {running && missionStatus && (
        <div className="pointer-events-none absolute inset-x-0 top-0 z-30 h-0.5 bg-line/60">
          <div
            className="h-full bg-copper transition-all duration-500"
            style={{ width: String(Math.max(0, Math.min(100, missionStatus.progress))) + "%" }}
          />
        </div>
      )}
      <GpuCanvas
        onReady={handleReady}
        mode="auto"
        background="transparent"
        selectionColor="#b4a9fa"
        className="absolute inset-0 h-full w-full"
        style={{ width: "100%", height: "100%" }}
      >
        {sorted.map((run, index) => {
          const pos = positions.get(run.run_id) ?? cardPosition(run, index);
          const parent = run.parent_id
            ? sorted.find((candidate) => candidate.run_id === run.parent_id) ?? null
            : null;
          return (
            <CanvasNode
              key={run.run_id}
              x={pos.x}
              y={pos.y}
              width={CARD_W}
              height={CARD_H}
              effect={null}
            >
              <RunCard
                run={run}
                parent={parent}
                active={run.run_id === activeRunId}
                onInspect={onInspectRun}
              />
            </CanvasNode>
          );
        })}
        <CanvasMarks
          runs={sorted}
          positions={positions}
          onInspectRun={onInspectRun}
          running={running}
        />
      </GpuCanvas>

      <div className="pointer-events-none absolute left-4 top-3.5 z-20 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-line/80 bg-ground/68 px-2.5 py-1.5 text-[10.5px] text-ink-3 backdrop-blur-md">
        <span className="ov-num">{sorted.length} runs</span>
        <span className="h-3 w-px bg-line" />
        <span>
          {mode === "gpu" ? "Accelerated view" : mode === "dom" ? "Standard view" : "Opening workbench"}
        </span>
        <span className="ov-num text-ink-4">
          {stats ? stats.frameMs.toFixed(1) + " ms" : "—"}
        </span>
        <span className="h-3 w-px bg-line" />
        <span className="flex items-center gap-1.5">
          {wsConnected ? <Wifi className="size-3 text-pass" /> : <WifiOff className="size-3 text-warn" />}
          {wsConnected ? "Live" : "Offline"}
        </span>
        {missionStatus && (
          <>
            <span className="h-3 w-px bg-line" />
            <span className={running ? "text-copper" : missionStatus.status === "COMPLETED" ? "text-pass" : "text-fail"}>
              {running
                ? "Mission " + missionStatus.progress + "%"
                : "Mission " + missionStatus.status.toLowerCase()}
            </span>
          </>
        )}
      </div>

      <div className="absolute right-4 top-3.5 z-20">
        <button
          type="button"
          onClick={handleFit}
          className="flex h-7 items-center gap-1.5 rounded-md border border-line bg-ground/68 px-2.5 text-[10.5px] text-ink-2 backdrop-blur-md transition-colors hover:border-line-strong hover:bg-surface-1 hover:text-ink"
          title="Fit all runs into view"
        >
          <Maximize2 className="size-3" /> Fit view
        </button>
      </div>

      {sorted.length === 0 && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
          <div className="max-w-sm px-6 text-center">
            <div className="mx-auto flex size-9 items-center justify-center rounded-lg border border-line-strong bg-surface-1 text-copper">
              <span className="h-4 w-px bg-current" />
              <span className="ml-1.5 h-6 w-px bg-current" />
              <span className="ml-1.5 h-3 w-px bg-current" />
            </div>
            <h3 className="mt-3 text-[13px] font-medium text-ink">No runs yet</h3>
            <p className="mt-1.5 text-[11px] leading-relaxed text-ink-3">
              Run the study to compare the baseline and the variant here.
            </p>
          </div>
        </div>
      )}

      <div className="pointer-events-none absolute bottom-3 left-4 z-20 rounded-md border border-line/70 bg-ground/58 px-2.5 py-1.5 text-[10px] text-ink-4 backdrop-blur-md">
        Drag to pan · Scroll to zoom · Click a run to inspect
      </div>

      {running && (
        <div className="pointer-events-none absolute bottom-3 right-4 z-20 hidden items-center gap-3 rounded-md border border-line/70 bg-ground/58 px-2.5 py-1.5 text-[10px] text-ink-3 backdrop-blur-md md:flex">
          {BOTS.map((bot) => (
            <span key={bot.id} className="flex items-center gap-1.5">
              <span className="size-1.5 rounded-full" style={{ backgroundColor: bot.color }} />
              {bot.name}
            </span>
          ))}
        </div>
      )}
    </section>
  );
}
