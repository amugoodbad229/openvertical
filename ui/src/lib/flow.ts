import { num, str } from "./words.ts";
import type { Attempt, Detail, Result, StageName } from "./api";

/** The workflow as cards and wires: what every piece of work reads, what it computes with, and what came out. The desktop app draws the same (flow.rs). */
export const W = 1040, CARD = 200, PLACE: Record<StageName, number> = { design: 176, simulate: 406, verify: 636, audit: 866 };
/** How high the line of the loop lies, how large the box of a stage on it is, and where the cards that hang on it begin. */
export const LINE = 196, NODE = [132, 120], TOP = LINE + NODE[1] / 2 + 36;
const ORDER: StageName[] = ["design", "simulate", "verify", "audit"];
/** The way back from one stage to an earlier one runs above the boxes: up, along and down. Each has a height of its own, so that no two lie on each other. */
export function back(from: StageName, to: StageName) {
  const f = ORDER.indexOf(from), t = ORDER.indexOf(to), hops = f - t, side = 46 - 13 * hops, top = LINE - NODE[1] / 2;
  return { x1: PLACE[from] - side, x2: PLACE[to] + side, top, y: top + 2 - 28 * (hops === 1 ? 1 : hops === 3 ? 4 : 2 + t) };
}
/** Where the drawing lies in its pane: in the middle, or no further away than its edges where it is larger. */
export function seat({ k, x, y }: { k: number; x: number; y: number }, room: number[], size: number[]) {
  const along = (at: number, r: number, s: number) => (s <= r ? (r - s) / 2 : Math.min(8, Math.max(r - s - 8, at)));
  return { k, x: along(x, room[0], size[0] * k), y: along(y, room[1], size[1] * k) };
}
/** What a card is called before anybody has planned it. */
const USUAL = ["Design", "Simulation", "Measure again", "Second opinion"];
export const HEAD = 46, ROW = 21;
const FOOT = 8, GAP = 10, PER_LINE = 8;

export type Mark = "passed" | "failed" | "open" | "running" | "waiting" | "";
export interface Line { key: string; name: string; value: string; mark: Mark; /** Something comes in or goes out here. */ in?: boolean; out?: boolean; changed?: boolean; full?: string }
export interface Tried { id: number; mark: Mark; best: boolean; words: string }
export interface Card { key: string; stage: StageName; title: string; tool: string; time: string; mark: Mark; lines: Line[]; more: number; tries: Tried[]; x: number; y: number; h: number }
export interface Wire { from: [number, number]; to: [number, number]; state: "idle" | "done" | "live"; ends: [string, string]; stage: StageName }

const UNITS: Record<string, string> = { mm: "mm", cm: "cm", m: "m", um: "µm", deg: "°", kg: "kg", g: "g", n: "N", nm: "Nm", mpa: "MPa", gpa: "GPa", pa: "Pa", bar: "bar", hz: "Hz", khz: "kHz", mhz: "MHz", ghz: "GHz", w: "W", v: "V", mv: "mV", a: "A", ma: "mA", ohm: "Ω", c: "°C", k: "K", s: "s", ms: "ms", rpm: "rpm", pct: "%", mm2: "mm²", mm3: "mm³", pf: "pF", nf: "nF", uf: "µF", uh: "µH", j: "J", db: "dB" };
/** "plate_mm" -> "Plate" in "mm". */
export function named(key: string): { name: string; unit: string } {
  const words = key.split("_"), unit = words.length > 1 ? UNITS[words[words.length - 1].toLowerCase()] : undefined;
  const name = (unit ? words.slice(0, -1) : words).join(" ");
  return { name: name.charAt(0).toUpperCase() + name.slice(1), unit: unit ?? "" };
}
export const sized = (key: string, value: unknown) => { const { unit } = named(key); return [num(value), unit].filter(Boolean).join(unit === "°" || unit === "%" ? "" : " "); };
/** 1s to 59s, then 1m, 2m, then 1h 5m. */
export function lasted(from?: string, to?: string | number) {
  if (!from || !to) return "";
  const s = Math.floor(Math.max(0, (typeof to === "number" ? to : Date.parse(to)) - Date.parse(from)) / 1000), m = Math.floor(s / 60);
  return s < 60 ? `${s}s` : m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`;
}
const marked = (r: Result): Mark => (r.pass === true ? "passed" : r.pass === null || r.pass === undefined ? "open" : "failed");
const result = (r: Result): Line => ({ key: str(r.requirement), name: str(r.name), value: [num(r.measured), str(r.unit)].filter(Boolean).join(" "), mark: marked(r),
  full: `${str(r.name)}: ${[num(r.measured), str(r.unit)].filter(Boolean).join(" ")}${r.limit === undefined ? "" : `, needs ${str(r.limit)}`}` });
/** What fails is what matters: it comes first when there is no room for all of it. */
const cut = (rows: Line[], room: number) => (rows.length <= room ? rows : [...rows.filter((r) => r.mark === "failed"), ...rows.filter((r) => r.mark !== "failed")].slice(0, room));

/** The check results that count now: those of the finished run, or while it works the latest of each. `old`: the design has changed since. */
export function standing(run: Pick<Detail, "loop" | "checks">): { rows: Result[]; old: boolean } {
  const rows = new Map(run.checks.map((c) => [str(c.name), c as Result])), found = (a: Attempt) => (a.stage === "simulate" || a.stage === "verify") && !!a.rows?.length;
  if (!rows.size) for (const a of [...run.loop].reverse().filter(found)) for (const r of a.rows!) if (!rows.has(str(r.name))) rows.set(str(r.name), r);
  const bad = (r: Result) => ({ failed: 0, open: 1 })[marked(r) as string] ?? 2;
  return { rows: [...rows.values()].sort((a, b) => bad(a) - bad(b)), old: !run.checks.length && run.loop.slice(run.loop.findLastIndex(found) + 1).some((a) => a.stage === "design") };
}

export function flow(run: Pick<Detail, "loop" | "steps" | "params" | "checks" | "review" | "status" | "stage"> & { wiring?: Detail["wiring"]; evolved?: Detail["evolved"] }, now = Date.now()) {
  const { loop, steps, params, wiring = {} } = run, live = run.status === "running";
  const last = (stage: StageName) => loop.findLast((a) => a.stage === stage);
  const at = (stage: StageName) => loop.findLastIndex((a) => a.stage === stage);
  /** An answer about an older design does not count any more. */
  const stale = (stage: StageName) => { const i = at(stage), order = ["design", "simulate", "verify", "audit"]; return i >= 0 && loop.slice(i + 1).some((a) => order.indexOf(a.stage) < order.indexOf(stage)); };
  const state = (a?: Attempt): Mark => (!a || stale(a.stage) ? "waiting" : a.status === "running" ? (live ? "running" : "waiting") : a.status === "passed" ? "passed" : a.status === "failed" ? "failed" : "waiting");
  const time = (a?: { at?: string; ended?: string; status?: string }) => (a ? lasted(a.at, a.ended ?? (live && a.status === "running" ? now : undefined)) : "");
  const cards: Card[] = [];
  const add = (card: Omit<Card, "x" | "y" | "h">) => {
    const below = cards.filter((c) => c.stage === card.stage).at(-1), y = below ? below.y + below.h + GAP : TOP;
    cards.push({ ...card, x: PLACE[card.stage] - CARD / 2, y, h: HEAD + ROW * card.lines.length + (card.more ? ROW : 0) + (card.tries.length ? 6 + 20 * Math.ceil(card.tries.length / PER_LINE) : 0) + (card.lines.length || card.tries.length ? FOOT : 0) });
  };
  const of = (stage: StageName) => steps.filter((s) => (s.kind === "simulate" ? "simulate" : s.kind === "verify" || s.kind === "test" ? "verify" : "design") === stage);

  // The design and its numbers. Those that changed or that a simulation reads come first.
  const used = new Set(Object.entries(wiring).filter(([k]) => k.startsWith("simulate")).flatMap(([, w]) => w.uses));
  const changed = loop.findLast((a) => a.changed && Object.keys(a.changed).length)?.changed ?? {}, search = loop.findLast((a) => a.search)?.search;
  const weight = (k: string) => (k in changed ? 0 : search && k in search.vary ? 1 : used.has(k) ? 2 : 3);
  const keys = Object.keys(params).filter((k) => ["number", "string"].includes(typeof params[k])).sort((a, b) => weight(a) - weight(b));
  const shown = keys.slice(0, 6), shape = of("design");
  add({ key: "design", stage: "design", title: shape.map((s) => str(s.title)).join(", ") || "Design", tool: wiring.design?.tool ?? "", time: time(last("design")), mark: state(last("design")), tries: [], more: keys.length - shown.length,
    lines: shown.map((k) => ({ key: k, name: named(k).name, mark: "", out: used.has(k), changed: k in changed, value: k in changed ? `${num(changed[k][0]) || "none"} → ${sized(k, params[k])}` : sized(k, params[k]), full: `${k}: ${num(params[k])}` })) });
  if (search) {
    const ended = search.designs.filter((d) => d.status === "passed" || d.status === "failed"), hold = ended.filter((d) => d.status === "passed").length, busy = search.designs.some((d) => d.status === "running");
    const aim = search.aim;
    add({ key: "search", stage: "design", title: "Search", tool: busy ? `${ended.length} of ${search.designs.length} done` : `${hold} of ${ended.length} hold every limit`, time: "", mark: busy ? "running" : hold ? "passed" : "failed", more: 0,
      lines: [...(aim ? [{ key: "aim", name: aim.name, value: aim.want === "least" ? "Least" : "Most", mark: "" as const }] : []),
        ...Object.entries(search.vary).slice(0, 4).map(([k, [low, high]]) => ({ key: `vary-${k}`, name: named(k).name, value: `${num(low)} to ${sized(k, high)}`, mark: "" as const }))],
      tries: search.designs.map((d) => ({ id: d.id, best: search.best === d.id, mark: d.status === "passed" || d.status === "failed" || d.status === "running" ? d.status : d.status === "error" ? "failed" : "waiting", words: tryWords(d) })) });
  }

  // Solvers of its own that a simulation computes with, and every round they took.
  const evolved = run.evolved ?? [], own = run.stage === "simulate" && live;
  for (const e of evolved) add({ key: `evolve_${e.name}`, stage: "simulate", title: named(e.name.replaceAll("-", "_")).name, tool: "Evolves its own solver", time: `${e.rounds.length} ${e.rounds.length === 1 ? "round" : "rounds"}`, mark: e.passed ? "passed" : own ? "running" : "failed", more: 0,
    lines: [{ key: "error", name: "Error", value: e.error, mark: "", full: `${e.what}\nAgainst: ${e.source}` }, { key: "control", name: "Control case", value: e.control, mark: "", full: "A case it is never improved on" }, { key: "target", name: "Target", value: e.target, mark: "" }],
    tries: e.rounds.map((r) => ({ id: r.n, best: r.n === e.best, mark: r.passed ? "passed" : r.better ? "open" : "failed", words: `Round ${r.n}: ${r.why}\nError ${r.error}, control ${r.control}${r.note ? `\n${r.note}` : ""}` })) });

  // Every simulation, with what it reads and what it found.
  const sim = last("simulate"), rows = sim && !stale("simulate") ? sim.rows ?? [] : [], sims = of("simulate");
  for (const step of sims.length ? sims : [{ id: "", title: "Simulation", depends_on: [] }]) {
    const id = str(step.id), wire = wiring[`simulate_${id}`] ?? (sims.length < 2 ? wiring.simulate : undefined), part = sim?.parts?.find((p) => p.step === id);
    const found = rows.filter((r) => sims.length < 2 || r.step === id).map(result), needs = (step.depends_on ?? []).map((d) => sims.find((s) => s.id === d)).filter(Boolean).map((s) => str(s!.title));
    const reads = wire?.uses.map((k) => named(k).name) ?? [], room = sims.length > 3 ? 2 : 3, some = cut(found, room);
    const mark: Mark = !sim || stale("simulate") ? "waiting" : part ? (part.status === "running" && live ? "running" : part.status === "passed" || part.status === "failed" ? part.status : "waiting") : found.some((r) => r.mark === "failed") ? "failed" : state(sim);
    add({ key: `simulate_${id}`, stage: "simulate", title: str(step.title), tool: wire?.tool ?? "", time: time(part ?? (sims.length < 2 ? sim : undefined)), mark, tries: [], more: found.length - some.length,
      lines: [...(reads.length ? [{ key: "reads", name: "Reads", value: reads.join(", "), mark: "" as const, in: true, full: `Reads ${reads.join(", ")}` }] : []),
        ...(needs.length ? [{ key: "needs", name: "Needs", value: needs.join(", "), mark: "" as const, full: `Waits for ${needs.join(", ")}` }] : []), ...some.map((r) => ({ ...r, out: true }))] });
  }

  const test = last("verify"), tests = (!stale("verify") && test?.rows?.length ? test.rows : []).map(result), held = cut(tests, 8);
  // In the order of the simulations, so that their wires do not cross.
  const order = cards.flatMap((c) => (c.stage === "simulate" ? c.lines.map((l) => l.key) : [])), spot = (l: Line) => (order.indexOf(l.key) + order.length + 1) % (order.length + 1);
  held.sort((a, b) => spot(a) - spot(b));
  add({ key: "verify", stage: "verify", title: of("verify").map((s) => str(s.title)).join(", ") || "Measure again", tool: wiring.verify?.tool ?? "", time: time(test), mark: state(test), tries: [], lines: held.map((l) => ({ ...l, in: true })), more: tests.length - held.length });
  const audit = last("audit"), said = stale("audit") ? [] : run.review.map((r, i): Line => ({ key: `review${i}`, name: str(r.text), value: "", mark: r.status === "verified" ? "passed" : r.status === "failed" ? "failed" : "open", full: [str(r.text), str(r.reason)].filter(Boolean).join("\n") })), judged = cut(said, 8);
  add({ key: "audit", stage: "audit", title: "Second opinion", tool: "", time: time(audit), mark: state(audit), tries: [], lines: judged, more: said.length - judged.length });

  const wires: Wire[] = [], y = (c: Card, i: number) => c.y + HEAD + ROW * (i + 0.5), into = (c: Card): Wire["state"] => (c.mark === "running" ? "live" : c.mark === "waiting" ? "idle" : "done");
  const join = (a: Card, i: number, b: Card, j: number) => wires.push({ from: [a.x + CARD, i < 0 ? a.y + 23 : y(a, i)], to: [b.x, j < 0 ? b.y + 23 : y(b, j)], state: into(b), ends: [a.key, b.key], stage: b.stage });
  // The search sets these sizes. Its wires run along the left edge of the column.
  const trying = cards.find((c) => c.key === "search");
  trying?.lines.forEach((l, j) => { const i = cards[0].lines.findIndex((o) => `vary-${o.key}` === l.key); if (i >= 0) wires.push({ from: [trying.x, y(trying, j)], to: [cards[0].x, y(cards[0], i)], state: trying.mark === "running" ? "live" : "done", ends: ["search", "design"], stage: "design" }); });
  const [design] = cards, check = cards.find((c) => c.stage === "verify")!, review = cards.find((c) => c.stage === "audit")!;
  for (const card of cards.filter((c) => c.key.startsWith("simulate"))) {
    for (const name of new Set((wiring[card.key] ?? wiring.simulate)?.evolved)) { const by = cards.find((c) => c.key === `evolve_${name}`); if (by) wires.push({ from: [by.x, by.y + 23], to: [card.x, card.y + 23], state: into(card), ends: [by.key, card.key], stage: "simulate" }); }
    const uses = (wiring[card.key] ?? wiring.simulate)?.uses ?? [], j = card.lines.findIndex((l) => l.key === "reads");
    const from = design.lines.map((l, i) => [l.key, i] as const).filter(([k]) => uses.includes(k));
    if (from.length) from.forEach(([, i]) => join(design, i, card, j)); else join(design, -1, card, -1);
    const pairs = card.lines.flatMap((l, i) => (l.out ? check.lines.map((c, k) => [i, k, !!l.key && c.key === l.key] as const).filter(([, , same]) => same) : []));
    if (pairs.length) pairs.forEach(([i, k]) => join(card, i, check, k)); else join(card, -1, check, -1);
  }
  join(check, -1, review, -1);
  // A card with nothing on it yet says no more than the box it hangs on.
  const told = cards.filter((c) => c.mark !== "waiting" || c.lines.length || c.tries.length || c.tool || !USUAL.includes(c.title)), kept = new Set(told.map((c) => c.key));
  return { cards: told, wires: wires.filter((w) => w.ends.every((k) => kept.has(k))), height: Math.max(LINE + 76, ...told.map((c) => c.y + c.h)) + 14 };
}

export const sizes = (params: Record<string, unknown>) => Object.entries(params).map(([k, v]) => `${named(k).name} ${sized(k, v)}`).join(", ");
/** One design that was tried, in a line. */
export function tryWords(d: { id: number; params: Record<string, unknown>; status: string; results?: Record<string, number> }) {
  const found = Object.entries(d.results ?? {}).map(([k, v]) => `${k}: ${num(v)}`).join("\n");
  return `Design ${d.id + 1}: ${sizes(d.params)}${found ? `\n${found}` : { waiting: "\nWaiting", running: "\nRunning", skipped: "\nNot tried", error: "\nCould not be computed" }[d.status] ?? ""}`;
}
