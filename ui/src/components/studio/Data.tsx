import { useState } from "react";
import { extent } from "d3-array";
import { scaleLinear } from "d3-scale";
import { figures, Graphs, Pictures } from "@/components/studio/Graphs";
import { Entry, Readings, type Page } from "@/components/studio/Recording";
import { FILMS } from "@/components/studio/Viewer";
import { checkState, fileUrl, limits, num, str, useKept, type Detail, type Run } from "@/lib/api";

const W = 360, H = 240, L = 48, R = 12, T = 12, B = 34;
const COLOR: Record<string, string> = { passed: "var(--color-pass)", failed: "var(--color-fail)", needs_physical_test: "var(--color-warn)" };

interface Point { key: string; x: number; y: number; color: string; tag?: string; current?: boolean; note: string; onClick?: () => void }

function Scatter({ name, points, xLabel, limit = "", whole = false }: {
  name: string; points: Point[]; xLabel: string; limit?: string; whole?: boolean;
}) {
  const [hover, setHover] = useState<Point | null>(null);
  const lines = limits(limit);
  const pad = ([a, b]: [number, number]) => { const gap = (b - a || Math.abs(a) || 1) * 0.12; return [a - gap, b + gap]; };
  const x = scaleLinear().domain(pad(extent(points, (p) => p.x) as [number, number])).range([L, W - R]);
  const y = scaleLinear().domain(pad(extent([...points.map((p) => p.y), ...lines]) as [number, number])).nice().range([H - B, T]);
  const ticks = x.ticks(5).filter((t) => !whole || Number.isInteger(t));
  return (
    <figure className="rounded-lg border border-line bg-surface-0 p-2">
      <figcaption className="truncate px-1 text-[11px] text-ink-2" title={name}>{name}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${name} against ${xLabel}`}>
        {y.ticks(5).map((t) => <g key={t}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--color-line)" />
          <text x={L - 6} y={y(t) + 3} textAnchor="end" fontSize="9" fill="var(--color-ink-4)">{y.tickFormat(5)(t)}</text>
        </g>)}
        {ticks.map((t) => <text key={t} x={x(t)} y={H - B + 13} textAnchor="middle" fontSize="9" fill="var(--color-ink-4)">{whole ? `#${t}` : x.tickFormat(5)(t)}</text>)}
        <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle" fontSize="9" fill="var(--color-ink-3)">{xLabel}</text>
        {lines.map((v) => <line key={v} x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="var(--color-fail)" strokeDasharray="5 4" opacity="0.8" />)}
        {points.map((p) => (
          <circle key={p.key} cx={x(p.x)} cy={y(p.y)} r={hover === p || p.current ? 6 : 4} fill={p.color}
            stroke={p.current ? "var(--color-ink)" : "none"} strokeWidth="1.5" className={p.onClick ? "cursor-pointer" : ""}
            onMouseEnter={() => setHover(p)} onMouseLeave={() => setHover(null)} onClick={p.onClick} />
        ))}
        {points.map((p) => p.tag && <text key={p.key} x={x(p.x) + 7} y={y(p.y) - 5} fontSize="9" fill="var(--color-ink-3)">{p.tag}</text>)}
      </svg>
      <p className="h-4 truncate px-1 font-mono text-[10px] text-ink-3" title={hover?.note}>{hover?.note}</p>
    </figure>
  );
}

const select = "max-w-56 rounded border border-line bg-surface-0 px-2 py-1 text-ink";

/** Every candidate design the selected run evaluated, on axes the engineer picks. */
function Sweep({ rows, searched }: { rows: Record<string, unknown>[]; searched: boolean }) {
  const numeric = [...new Set(rows.flatMap((r) => Object.keys(r).filter((k) => typeof r[k] === "number")))];
  // An axis that never changes shows nothing.
  const varying = numeric.filter((k) => new Set(rows.map((r) => r[k])).size > 1);
  const keys = varying.length ? varying : numeric;
  const [pickedX, setX] = useState("");
  const [pickedY, setY] = useState("");
  const xKey = keys.includes(pickedX) ? pickedX : keys[0], yKey = keys.includes(pickedY) ? pickedY : keys[keys.length - 1];
  if (!keys.length) return null;
  const points = rows.flatMap((r, i): Point[] => {
    const x = r[xKey], y = r[yKey];
    return typeof x !== "number" || typeof y !== "number" ? [] : [{
      key: String(i), x, y, color: COLOR[r.pass === false ? "failed" : r.pass === true ? "passed" : "needs_physical_test"],
      note: Object.entries(r).map(([k, v]) => `${k}: ${num(v)}`).join(", "),
    }];
  });
  return (
    <section className="space-y-2">
      <h3 className="text-xs font-semibold">{rows.length} designs evaluated in this run <span className="font-normal text-ink-4">{searched ? "sizes searched by the app" : "as reported by the agent"}</span></h3>
      <div className="flex flex-wrap gap-3 text-[11px] text-ink-3">
        {([["Y", yKey, setY], ["X", xKey, setX]] as const).map(([label, value, set]) => <label key={label} className="flex items-center gap-2">{label}
          <select value={value} onChange={(e) => set(e.target.value)} className={select}>{keys.map((k) => <option key={k} value={k}>{k}</option>)}</select>
        </label>)}
      </div>
      {!!points.length && <div className="max-w-md"><Scatter name={`${yKey} against ${xKey}`} points={points} xLabel={xKey} /></div>}
    </section>
  );
}

/** What this run measured, its graphs and pictures, and how the runs of the goal stand against each other. */
export function Data({ run, onSelect }: { run: Detail; onSelect: (run: Run) => void }) {
  const films = FILMS.filter((name) => run.files.includes(name)).reverse(), [picked, setPicked] = useState(""), open = films.includes(picked) ? picked : films[0];
  const { graphs, pictures } = figures(run.files), label = (name: string) => (name === "motion.glb" ? "Motion" : "Recording");
  const pages: Page[] = [
    ...(graphs.length ? [{ name: "Graphs", count: graphs.length, view: <Graphs key={run.id} run={run} names={graphs} /> }] : []),
    ...(pictures.length ? [{ name: "Pictures", count: pictures.length, view: <Pictures key={run.id} run={run} names={pictures} /> }] : []),
    { name: "Compare runs", count: "", view: <Compare run={run} onSelect={onSelect} /> },
  ];
  return open ? <Readings key={`${run.id} ${open}`} url={`${fileUrl(run.id, open)}?v=${run.versions?.[open] ?? 0}`} live={run.status === "running"} file={(name) => fileUrl(run.id, name)}
    pages={pages} films={films.map(label)} title={label(open)} onFilm={(name) => setPicked(films.find((f) => label(f) === name)!)} /> : <Shelf pages={pages} />;
}

function Shelf({ pages }: { pages: Page[] }) {
  const [at, setAt] = useKept("ov-data", ""), page = pages.find((p) => p.name === at) ?? pages[0];
  if (pages.length === 1) return page.view;
  return (
    <div className="flex h-full min-h-0">
      <nav aria-label="Data" className="flex w-48 shrink-0 flex-col gap-0.5 overflow-y-auto border-r border-line bg-surface-0 p-2">
        {pages.map((p) => <Entry key={p.name} name={p.name} count={p.count} on={p === page} onOpen={() => setAt(p.name)} />)}
      </nav>
      <div className="min-w-0 flex-1">{page.view}</div>
    </div>
  );
}

function Compare({ run, onSelect }: { run: Detail; onSelect: (run: Run) => void }) {
  const runs = run.runs;
  const params = [...new Set(runs.flatMap((r) => Object.keys(r.params).filter((k) => typeof r.params[k] === "number")))];
  const [picked, setAxis] = useState("run");
  const axis = params.includes(picked) ? picked : "run";
  const charts = new Map<string, { limit: string; points: Point[] }>();
  for (const item of runs) for (const check of item.checks) {
    const x = axis === "run" ? item.number : item.params[axis];
    if (typeof x !== "number" || typeof check.measured !== "number") continue;
    const name = str(check.name);
    const chart = charts.get(name) ?? { limit: "", points: [] };
    chart.limit = str(check.limit);
    chart.points.push({
      key: item.id, x, y: check.measured, color: COLOR[checkState(check)], tag: `#${item.number}`, current: item.id === run.id,
      note: `#${item.number}${item.concept ? ` ${item.concept.name}` : ""}: ${num(check.measured)} ${str(check.unit)} (limit ${str(check.limit)})`, onClick: () => onSelect(item),
    });
    charts.set(name, chart);
  }
  return (
    <div className="h-full space-y-4 overflow-y-auto p-3">
      <Sweep rows={run.sweep} searched={run.loop.some((a) => !!a.search)} />
      <section className="space-y-2">
        <label className="flex items-center gap-2 text-[11px] text-ink-3">Checks across runs, X axis
          <select value={axis} onChange={(e) => setAxis(e.target.value)} className={select}>
            <option value="run">Run number</option>
            {params.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        {!charts.size && <p className="text-xs text-ink-3">No results yet.</p>}
        <div className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(300px,1fr))]">
          {[...charts].map(([name, chart]) => <Scatter key={name} name={name} points={chart.points} limit={chart.limit}
            xLabel={axis === "run" ? "Run" : axis} whole={axis === "run"} />)}
        </div>
      </section>
    </div>
  );
}
