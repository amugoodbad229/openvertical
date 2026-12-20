import { useCallback, useMemo, type ReactNode } from "react";
import { Star } from "@/lib/keyline";
import { ScatterChart } from "@/components/charts/scatter-chart";
import { Scatter } from "@/components/charts/scatter";
import { Grid } from "@/components/charts/grid";
import { XAxis } from "@/components/charts/x-axis";
import { ChartTooltip } from "@/components/charts/tooltip/chart-tooltip";
import { LineChart } from "@/components/charts/line-chart";
import { Line } from "@/components/charts/line";
import { Gauge } from "@/components/charts/gauge";
import { RadarChart } from "@/components/charts/radar-chart";
import { RadarGrid } from "@/components/charts/radar-grid";
import { RadarAxis } from "@/components/charts/radar-axis";
import { RadarLabels } from "@/components/charts/radar-labels";
import { RadarArea } from "@/components/charts/radar-area";
import type { RadarData, RadarMetric } from "@/components/charts/radar-context";
import { runColor, runRadarValues, sortRuns } from "@/lib/studio";
import type { RunRecord } from "@/types/simulation";

interface TradeoffDockProps {
  runs: RunRecord[];
  activeRunId: string | null;
  onInspectRun: (run: RunRecord) => void;
}

const DAY_MS = 86_400_000;
const BASE_TIME = new Date(2026, 0, 1).getTime();

function dateForIndex(index: number): Date {
  return new Date(BASE_TIME + index * DAY_MS);
}

function dateForMass(massG: number): Date {
  return new Date(BASE_TIME + massG * DAY_MS);
}

function massForDate(date: Date): number {
  return (date.getTime() - BASE_TIME) / DAY_MS;
}

function richardsonExtrapolated(run: RunRecord): number | null {
  const q = run.mesh_independence.qoi_values;
  const d = run.mesh_independence.dof_counts;
  const p = run.mesh_independence.observed_order_p || 2;
  if (q.length < 3 || d.length < 3 || !d[1] || !d[2] || d[2] <= d[1]) return null;
  const r21 = Math.pow(d[2] / d[1], 1 / 3);
  const denom = Math.pow(r21, p) - 1;
  if (!Number.isFinite(denom) || denom <= 0) return null;
  return q[2] + (q[2] - q[1]) / denom;
}

function ChartPanel({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-[260px] min-w-0 flex-col px-3.5 py-3">
      <div className="mb-1">
        <h3 className="text-[11.5px] font-medium text-ink-2">{title}</h3>
        <p className="mt-0.5 truncate text-[10px] text-ink-4">{subtitle}</p>
      </div>
      <div className="min-h-0 flex-1">{children}</div>
    </div>
  );
}

const RADAR_METRICS: RadarMetric[] = [
  { key: "thermal", label: "Thermal" },
  { key: "structure", label: "Structure" },
  { key: "modal", label: "Modal" },
  { key: "magnetic", label: "Magnetics" },
  { key: "mass", label: "Mass" },
  { key: "gci", label: "GCI" },
];

export function TradeoffDock({ runs, activeRunId, onInspectRun }: TradeoffDockProps) {
  const sorted = useMemo(() => sortRuns(runs), [runs]);
  const paretoRun = sorted.find((run) => run.is_pareto_optimal) ?? sorted[sorted.length - 1] ?? null;
  const activeRun = sorted.find((run) => run.run_id === activeRunId) ?? paretoRun;
  const gciRun = activeRun ?? paretoRun;

  const scatterData = useMemo(
    () =>
      sorted.map((run) => ({
        date: dateForMass(run.metrics.total_mass_g),
        junctionTempC: run.metrics.max_junction_temp_c,
      })),
    [sorted],
  );

  const scatterLabel = useCallback((date: Date) => Math.round(massForDate(date)) + " g", []);

  const gridLevels = sorted[0]?.mesh_independence.discretization_levels ?? ["coarse", "medium", "fine"];
  const lineData = useMemo(
    () =>
      gridLevels.map((level, gridIndex) => {
        const row: Record<string, unknown> = {
          date: dateForIndex(gridIndex),
          grid: level,
        };
        sorted.forEach((run) => {
          row[run.run_id] = (run.mesh_independence.qoi_values[gridIndex] ?? 25) - 25;
        });
        return row;
      }),
    [gridLevels, sorted],
  );

  const radarData: RadarData[] = useMemo(
    () =>
      sorted.map((run, index) => ({
        label: run.run_id,
        color: runColor(run, index),
        values: runRadarValues(run),
      })),
    [sorted],
  );

  const gci = gciRun?.metrics.gci_fine_percent ?? 0;
  const gaugeValue = Math.max(0, Math.min(100, 100 - (gci / 1.5) * 100));
  const richardson = gciRun ? richardsonExtrapolated(gciRun) : null;

  return (
    <section className="shrink-0 border-t border-line bg-surface-0/72 backdrop-blur-md">
      <div className="flex h-9 items-center justify-between gap-3 border-b border-line px-3.5">
        <span className="text-[10.5px] font-medium text-ink-4">Charts</span>
        <div className="flex min-w-0 items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {sorted.map((run, index) => (
            <button
              key={run.run_id}
              type="button"
              onClick={() => onInspectRun(run)}
              className="flex shrink-0 items-center gap-1.5 rounded px-1.5 py-1 text-[10.5px] text-ink-3 transition-colors hover:bg-surface-2 hover:text-ink"
              title={"Open " + run.run_id}
            >
              <span className="size-1.5 rounded-full" style={{ backgroundColor: runColor(run, index) }} />
              <span className="ov-num">{run.run_id}</span>
              {run.is_pareto_optimal && <Star className="size-2.5 fill-copper text-copper" />}
            </button>
          ))}
        </div>
      </div>

      {sorted.length === 0 ? (
        <div className="flex items-center justify-center px-6 py-8 text-[11px] text-ink-4">
          Charts appear when the first run is complete.
        </div>
      ) : (
        <div className="grid grid-cols-1 divide-y divide-line lg:grid-cols-2">
          <ChartPanel title="Temperature vs mass" subtitle="Lower left is better">
            <ScatterChart
              data={scatterData}
              xDataKey="date"
              formatXLabel={scatterLabel}
              margin={{ top: 18, right: 14, bottom: 26, left: 28 }}
              aspectRatio="16 / 9"
              animationDuration={600}
            >
              <Grid horizontal strokeOpacity={0.55} strokeDasharray="2,4" />
              <Scatter
                dataKey="junctionTempC"
                radius={5.5}
                strokeWidth={1.5}
                ringGap={1.5}
                yGradient={{ from: "var(--chart-positive)", to: "var(--chart-negative)" }}
              />
              <XAxis numTicks={3} />
              <ChartTooltip showDatePill={false} />
            </ScatterChart>
            <div className="mt-1 flex flex-wrap items-center justify-center gap-x-3 gap-y-0.5 text-[9.5px] text-ink-4">
              {sorted.map((run, index) => (
                <span key={run.run_id} className="flex items-center gap-1.5">
                  <span className="size-1.5 rounded-full" style={{ backgroundColor: runColor(run, index) }} />
                  <span className="ov-num text-ink-3">{run.run_id}</span>
                  <span>{run.metrics.total_mass_g.toFixed(1)} g</span>
                  <span>·</span>
                  <span className={run.metrics.max_junction_temp_c < 55 ? "text-pass" : "text-fail"}>
                    {run.metrics.max_junction_temp_c.toFixed(1)} °C
                  </span>
                </span>
              ))}
            </div>
          </ChartPanel>

          <ChartPanel title="Mesh convergence" subtitle="Temperature rise over ambient, coarse to fine">
            <div className="h-[128px] w-full">
              <LineChart
                data={lineData}
                xDataKey="date"
                margin={{ top: 14, right: 12, bottom: 22, left: 28 }}
                aspectRatio=""
                animationDuration={650}
                className="h-full"
              >
                <Grid horizontal strokeOpacity={0.55} strokeDasharray="2,4" />
                {sorted.map((run, index) => (
                  <Line
                    key={run.run_id}
                    dataKey={run.run_id}
                    stroke={runColor(run, index)}
                    strokeWidth={2}
                    showMarkers
                    markers={{ radius: 2.5, strokeWidth: 0 }}
                    fadeEdges={false}
                  />
                ))}
                <XAxis
                  labels={gridLevels.map((level) => level.charAt(0).toUpperCase() + level.slice(1))}
                  numTicks={Math.min(3, Math.max(2, lineData.length))}
                />
                <ChartTooltip showDatePill={false} />
              </LineChart>
            </div>
            <div className="mt-1 flex flex-wrap items-center justify-center gap-x-3 gap-y-0.5 text-[9.5px] text-ink-4">
              {sorted.map((run, index) => (
                <span key={run.run_id} className="flex items-center gap-1.5">
                  <span className="h-0.5 w-3" style={{ backgroundColor: runColor(run, index) }} />
                  <span className="ov-num text-ink-3">{run.run_id}</span>
                  <span className={run.mesh_independence.converged ? "text-pass" : "text-warn"}>
                    GCI {run.mesh_independence.gci_fine_percent.toFixed(3)}%
                  </span>
                </span>
              ))}
            </div>
          </ChartPanel>

          <ChartPanel
            title="Fine-grid GCI"
            subtitle={gciRun ? gciRun.run_id + " · limit 1.5%" : "Asymptotic check"}
          >
            <div className="flex h-[156px] items-center justify-center overflow-hidden">
              <Gauge
                value={gaugeValue}
                centerValue={gci}
                suffix="%"
                defaultLabel="Fine GCI"
                formatOptions={{ minimumFractionDigits: 3, maximumFractionDigits: 3 }}
                totalNotches={38}
                spacing={34}
                notchCornerRadius={1.5}
                useGradient={false}
                activeFill="var(--chart-1)"
                inactiveFill="var(--chart-grid)"
                inactiveFillOpacity={0.85}
                minWidth={0}
                className="max-w-[220px]"
              />
            </div>
            <p className="mt-0.5 text-center text-[9.5px] text-ink-4">
              {gciRun && richardsonText(gciRun, richardson)}
            </p>
          </ChartPanel>

          <ChartPanel title="Safety margins" subtitle="Normalised score, 0 to 100">
            <div className="flex h-[184px] items-center justify-center">
              <RadarChart
                data={radarData}
                metrics={RADAR_METRICS}
                levels={4}
                margin={48}
                animate
                enterDurationMs={650}
                className="mx-auto max-w-[236px]"
              >
                <RadarGrid showLabels={false} />
                <RadarAxis />
                <RadarLabels fontSize={8.5} offset={10} />
                {radarData.map((item, index) => (
                  <RadarArea key={item.label} index={index} showPoints={false} />
                ))}
              </RadarChart>
            </div>
          </ChartPanel>
        </div>
      )}
    </section>
  );
}

function richardsonText(run: RunRecord, richardson: number | null): string {
  return (
    "Richardson " +
    (richardson !== null ? richardson.toFixed(3) : "—") +
    " °C · order " +
    run.mesh_independence.observed_order_p.toFixed(1)
  );
}
