import assert from "node:assert/strict";
import { test } from "node:test";
import { graph, range, reads, type Line } from "./graph.ts";

const line = { name: "computed", x: [0, 10, 20], y: [0, 1, 1.5], points: false, color: 0 } as Line;
const seen = { name: "tunnel, 2004", x: [5, 12], y: [0.6, 1.2], error: [0.1, 0.1], points: true, of: "computed", color: 0 } as Line;

test("a line is read between its points, measured points only where they are", () => {
  assert.deepEqual([reads(line, 5, 1), reads(line, 15, 1), reads(line, 21, 1), reads(seen, 5.4, 1), reads(seen, 8, 1)], [0.5, 1.25, null, 0.6, null]);
  assert.equal(reads({ ...line, x: [20, 10, 0], y: [1.5, 1, 0] }, 15, 1), 1.25);
});

test("the axes have room for the errors, and a logarithmic one stays above zero", () => {
  const [low, high] = range([line, seen], "y", false);
  assert.ok(low < 0 && high > 1.5);
  assert.ok(range([{ ...seen, y: [0.05, 1] }], "y", true)[0] > 0);
});

test("a file that is not a graph is left out", () => {
  const g = { title: "Lift", x: "Angle (deg)", y: "CL", log: "", lines: [line, seen] };
  assert.deepEqual(graph(JSON.stringify(g)), g);
  for (const bad of ["", "[]", "{\"lines\":[]}", JSON.stringify({ ...g, lines: [{ ...line, y: [1] }] }), JSON.stringify({ ...g, lines: [{ ...line, y: [1, null, 2] }] })]) assert.equal(graph(bad), null);
});
