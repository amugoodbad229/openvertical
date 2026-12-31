import assert from "node:assert/strict";
import { test } from "node:test";
import { back, CARD, flow, HEAD, lasted, LINE, named, PLACE, ROW, seat, standing } from "./flow.ts";

type Run = Parameters<typeof flow>[0];
const row = (requirement: string, name: string, step: string, pass = true) => ({ requirement, name, step, measured: 1, unit: "mm", limit: "<= 2", pass });
const run = (more: object) => ({ status: "running", stage: "simulate", params: { reach_mm: 120, plate_mm: 6 }, checks: [], review: [], loop: [],
  steps: [{ id: "shape", title: "Arm", kind: "design" }, { id: "heat", title: "Heat", kind: "simulate" }, { id: "bend", title: "Bending", kind: "simulate", depends_on: ["heat"] }], ...more }) as unknown as Run;

test("names, units and times are short", () => {
  assert.deepEqual([named("plate_mm"), named("wall_thickness_mm").name, named("ribs")], [{ name: "Plate", unit: "mm" }, "Wall thickness", { name: "Ribs", unit: "" }]);
  assert.deepEqual(["00:00:59", "00:12:40", "01:05:00"].map((to) => lasted("2026-01-01T00:00:00Z", `2026-01-01T${to}Z`)).concat(lasted("")), ["59s", "12m", "1h 5m", ""]);
});

test("wires run from the number that is read to the check that measures it", () => {
  const rows = [row("R1", "Tip", "bend", false), row("R2", "Hottest", "heat")];
  const { cards, wires } = flow(run({ wiring: { simulate_heat: { tool: "OpenFOAM", uses: ["plate_mm"] } }, loop: [{ stage: "design", status: "passed", attempt: 1 }, { stage: "simulate", status: "passed", attempt: 1, rows }, { stage: "verify", status: "passed", attempt: 1, rows }] }));
  const of = (key: string) => cards.find((c) => c.key === key)!, [design, heat, check] = [of("design"), of("simulate_heat"), of("verify")];
  assert.deepEqual(design.lines.map((l) => l.name), ["Plate", "Reach"]);  // what a simulation reads comes first
  assert.deepEqual(wires.find((w) => w.ends[1] === "simulate_heat")!.from, [design.x + CARD, design.y + HEAD + ROW / 2]);
  assert.deepEqual(of("simulate_bend").lines.map((l) => `${l.name} ${l.value}`), ["Needs Heat", "Tip 1 mm"]);
  assert.deepEqual([heat.mark, of("simulate_bend").mark, check.lines.map((l) => l.name)], ["passed", "failed", ["Hottest", "Tip"]]);
  assert.ok(of("simulate_bend").y >= heat.y + heat.h);
});

test("the checks on screen are the latest of each, what failed first", () => {
  const loop = [{ stage: "simulate", rows: [row("R1", "Tip", "bend"), row("R2", "Hottest", "heat")] }, { stage: "verify", rows: [row("R2", "Hottest", "heat", false)] }], names = (more: object) => standing(run(more)).rows.map((r) => [r.name, r.pass]);
  assert.deepEqual(names({ loop }), [["Hottest", false], ["Tip", true]]);
  assert.deepEqual([standing(run({ loop })).old, standing(run({ loop: [...loop, { stage: "design" }] })).old], [false, true]);
  assert.deepEqual(names({ loop, checks: [row("R1", "Tip", "bend")] }), [["Tip", true]]);
});

test("a solver that evolved is wired to the simulation that uses it, and to nothing else", () => {
  const round = { why: "Smaller steps", control: "2 %", note: "" }, evolved = [{ name: "warm-rod", what: "", source: "", target: "1 %", error: "9 → 0.5 %", control: "0.4 %", passed: true, best: 2, rounds: [{ ...round, n: 1, error: "9 %", passed: false, better: true }, { ...round, n: 2, error: "0.5 %", passed: true, better: true }] }];
  const { cards, wires } = flow(run({ evolved, wiring: { simulate_heat: { tool: "Own solver", uses: [], evolved: ["warm-rod"] } } })), own = cards.find((c) => c.key === "evolve_warm-rod")!;
  assert.deepEqual([own.title, own.time, own.lines[0].value, own.tries.map((t) => [t.mark, t.best])], ["Warm rod", "2 rounds", "9 → 0.5 %", [["open", false], ["passed", true]]]);
  assert.deepEqual(wires.filter((w) => w.ends.includes(own.key)).map((w) => w.ends), [[own.key, "simulate_heat"]]);
});

test("an answer about an older design is not shown, and a search sets the sizes", () => {
  const old = flow(run({ loop: [{ stage: "design", status: "passed", attempt: 1 }, { stage: "simulate", status: "failed", attempt: 1, rows: [row("R1", "Tip", "bend", false)] }, { stage: "design", status: "running", attempt: 2 }] }));
  assert.deepEqual(old.cards.map((c) => [c.title, c.mark]), [["Arm", "running"], ["Heat", "waiting"], ["Bending", "waiting"]]); // the others have nothing to say yet
  const search = { vary: { plate_mm: [3, 12] }, aim: { name: "Mass", want: "least" }, best: 1, designs: [{ id: 0, params: { plate_mm: 3 }, status: "failed" }, { id: 1, params: { plate_mm: 8 }, status: "passed" }] };
  const { cards, wires } = flow(run({ status: "verified", loop: [{ stage: "design", status: "passed", attempt: 1 }, { stage: "simulate", status: "passed", attempt: 1, changed: { plate_mm: [6, 8] }, search }] }));
  assert.deepEqual([cards[1].tool, cards[1].tries.map((t) => t.best)], ["1 of 2 hold every limit", [false, true]]);
  assert.ok(wires.some((w) => w.ends[0] === "search" && w.from[0] === w.to[0]));
});

test("a run without a plan is the line alone, and nothing hangs on it", () => {
  const { cards, wires, height } = flow(run({ steps: [], params: {}, status: "answered" }));
  assert.deepEqual([cards.length, wires.length, height > LINE && height < LINE + 100], [0, 0, true]);
});

test("ways back start and end at their stages, and no two run at the same height where they meet", () => {
  const ways = ([["simulate", "design"], ["verify", "simulate"], ["audit", "verify"], ["verify", "design"], ["audit", "simulate"], ["audit", "design"]] as const).map(([f, t]) => ({ ...back(f, t), f, t }));
  for (const w of ways) assert.ok(w.y >= 20 && w.y < w.top - 20 && Math.abs(w.x1 - PLACE[w.f]) < 60 && Math.abs(w.x2 - PLACE[w.t]) < 60);
  for (const a of ways) for (const b of ways) if (a !== b && a.y === b.y) assert.ok(a.x1 < b.x2 || b.x1 < a.x2);
});

test("a drawing is in the middle of its pane, and a larger one never leaves it", () => {
  assert.deepEqual(seat({ k: 1, x: 900, y: 900 }, [400, 300], [200, 100]), { k: 1, x: 100, y: 100 });
  assert.deepEqual(seat({ k: 2, x: 900, y: -900 }, [300, 150], [200, 100]), { k: 2, x: 8, y: -58 });
});
