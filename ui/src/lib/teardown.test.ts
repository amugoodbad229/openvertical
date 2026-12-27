// node --test src/lib/teardown.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { apart, flat, placed, type Unit } from "./teardown.ts";

const unit = (key: string, min: Unit["min"], max: Unit["max"], same = key): Unit => ({ key, label: key, same, min, max });
const grip = [
  unit("Housing", [-24, 0, -42], [24, 17, 42]), unit("Lid", [-24, 17, -42], [24, 19.4, 42]), unit("Battery", [-15, 2.5, -35], [15, 7.5, -1]),
  ...[-19, 19].flatMap((x) => [-37, 37].map((z) => unit(`Screw ${x} ${z}`, [x - 2.1, 10.4, z - 2.1], [x + 2.1, 21, z + 2.1], "Screw"))),
  unit("Board", [-18, 4.7, 5], [18, 16.2, 29]), unit("Foot", [-3, -2, -3], [3, 0, 3]),
];

test("taken apart, nothing overlaps and the order is that of the assembly", () => {
  const at = apart(grip).map((p, i) => placed(grip[i], p));
  const height = (key: string) => at[grip.findIndex((u) => u.key === key)].min[1];
  assert.equal(height("Housing"), 0);
  assert.ok(height("Foot") < -2 && height("Battery") > 17 && height("Board") > 17);
  assert.ok(height("Lid") > height("Battery") && height("Lid") > height("Board") && height("Screw 19 37") > height("Lid"));
  assert.equal(height("Screw 19 37"), height("Screw -19 -37"));
});

test("laid flat, every part lies on the table, thin side up, apart from the others", () => {
  const poses = flat(grip), at = poses.map((p, i) => placed(grip[i], p));
  at.forEach((a, i) => {
    assert.ok(Math.abs(a.min[1]) < 1e-9);
    const s = [0, 1, 2].map((k) => a.max[k] - a.min[k]);
    assert.ok(s[1] <= Math.min(s[0], s[2]) + 1e-9);
    if (grip[i].same === "Screw") assert.ok(s[2] > s[0]);
    at.slice(i + 1).forEach((b) => assert.ok([0, 2].some((k) => a.max[k] <= b.min[k] + 1e-9 || b.max[k] <= a.min[k] + 1e-9)));
    const [x, y, z] = poses[i].turn;
    assert.equal(x[0] * (y[1] * z[2] - y[2] * z[1]) - y[0] * (x[1] * z[2] - x[2] * z[1]) + z[0] * (x[1] * y[2] - x[2] * y[1]), 1); // no mirror image
  });
  assert.deepEqual(flat([]), []);
  // Two small neighbours leave room for each other's names.
  const [a, b] = flat([unit("Lid screw M3x8", [0, 0, 0], [1, 1, 4]), unit("Board screw M2x6", [0, 0, 0], [1, 1, 4]), unit("Case", [0, 0, 0], [60, 5, 40])]);
  assert.ok(Math.abs(a.at[0] - b.at[0]) > 7 || Math.abs(a.at[2] - b.at[2]) > 4);
});
