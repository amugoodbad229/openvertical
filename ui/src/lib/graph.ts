/** One line of a graph, or the points measured for one (`of`). Written by ovplot.graph. */
export interface Line { name: string; x: number[]; y: number[]; error?: number[]; points: boolean; of?: string | null; color: number; miss?: { percent: number; points: number; all: number } | null }
export interface Graph { title: string; x: string; y: string; log: string; lines: Line[] }

const numbers = (v: unknown, count?: number): v is number[] => Array.isArray(v) && v.length > 0 && (count === undefined || v.length === count) && v.every((n) => Number.isFinite(n));

/** A graph from its file, or null when it is not one. */
export function graph(text: string): Graph | null {
  let g: Graph;
  try { g = JSON.parse(text) as Graph; } catch { return null; }
  if (!Array.isArray(g?.lines) || !g.lines.length) return null;
  const whole = g.lines.every((l) => l && typeof l.name === "string" && numbers(l.x) && numbers(l.y, l.x.length) && (!l.error || numbers(l.error, l.x.length)) && Number.isInteger(l.color));
  return whole ? { title: String(g.title ?? ""), x: String(g.x ?? ""), y: String(g.y ?? ""), log: String(g.log ?? ""), lines: g.lines } : null;
}

/** What a line says at x: between two of its points along the line, for measured points the one right there. */
export function reads(line: Line, x: number, near: number): number | null {
  if (line.points) {
    const i = line.x.reduce((best, v, k) => (Math.abs(v - x) < Math.abs(line.x[best] - x) ? k : best), 0);
    return Math.abs(line.x[i] - x) <= near ? line.y[i] : null;
  }
  for (let i = 1; i < line.x.length; i++) {
    const a = line.x[i - 1], b = line.x[i];
    if (a !== b && x >= Math.min(a, b) && x <= Math.max(a, b)) return line.y[i - 1] + ((line.y[i] - line.y[i - 1]) * (x - a)) / (b - a);
  }
  return line.x.length === 1 && line.x[0] === x ? line.y[0] : null;
}

/** What the axes have to show: every point with its error. */
export function range(lines: Line[], axis: "x" | "y", log: boolean): [number, number] {
  let low = Infinity, high = -Infinity;
  for (const l of lines) for (let i = 0; i < l.x.length; i++) {
    const v = l[axis][i], e = axis === "y" ? l.error?.[i] ?? 0 : 0;
    low = Math.min(low, log && v - e <= 0 ? v : v - e); high = Math.max(high, v + e);
  }
  if (log) { const gap = (high / low || 1) ** 0.05; return high === low ? [low / 2, high * 2] : [low / gap, high * gap]; }
  const gap = (high - low || Math.abs(high) || 1) * 0.05;
  return [low - gap, high + gap];
}

export const off = (l: Line) => (l.miss ? `${l.miss.percent.toFixed(l.miss.percent < 0.1 ? 3 : 1)} % off` : "");
