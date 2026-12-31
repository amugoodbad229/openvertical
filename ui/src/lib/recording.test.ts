import assert from "node:assert/strict";
import { test } from "node:test";
import { checkpoints, scored, keeps, latest, plots, short, summary, told, topic, topics, tree, type Signal } from "./recording.ts";

const signal = (name: string, more: Partial<Signal> = {}): Signal => ({ name, times: [0, 1, 2], values: [1, 6, null], ...more });

test("the words of a film are read, and values that miss their moments are left out", () => {
  const words = new TextEncoder().encode(JSON.stringify({
    nodes: [{ name: "arm/link", mesh: 0 }, { name: "frame" }], accessors: [{ max: [2] }],
    animations: [{ samplers: [{ input: 0 }], extras: { times: [0, 2], signals: [{ name: "Force (N)", values: [1, 2] }, { name: "short", values: [1] }, { name: "own", times: [0, 1, 2], values: [1, 2, 3] }] } }],
  }));
  const bytes = new ArrayBuffer(20 + words.length), head = new DataView(bytes);
  head.setUint32(0, 0x46546c67, true); head.setUint32(12, words.length, true);
  new Uint8Array(bytes, 20).set(words);
  const t = told(bytes);
  assert.deepEqual([t.length, t.parts, t.signals.map((s) => s.name), t.signals[0].unit], [2, ["arm/link"], ["Force (N)", "own"], "N"]);
  assert.throws(() => told(new ArrayBuffer(64)));
});

test("one plot holds one quantity in one unit, at most five lines", () => {
  const joints = Array.from({ length: 7 }, (_, i) => signal(`torque/joint ${i + 1}`, { of: "torque", unit: "Nm" }));
  const found = plots([...joints, signal("left/error", { unit: "mm" }), signal("right/error", { unit: "mm" }), signal("top/error", { unit: "deg" })]);
  assert.deepEqual(found.map((p) => [p.title, p.unit, p.signals.length]), [["torque 1", "Nm", 5], ["torque 2", "Nm", 2], ["error", "mm", 2], ["top/error", "deg", 1]]);
  assert.deepEqual(found[2].signals.map((s) => short(s, found[2].signals)), ["left", "right"]);
});

test("a way with a single thing in it is one line", () => {
  const [robot, log] = tree([{ path: "robot/arm/link", kind: "part" }, { path: "robot/arm/hand", kind: "part" }, { path: "log", kind: "log" }]);
  assert.deepEqual([robot.label, robot.leaves, log.label], ["robot/arm", ["robot/arm/link", "robot/arm/hand"], "log"]);
});

test("the value of a moment is the last one before it, held against its limit", () => {
  assert.deepEqual([-1, 0, 0.5, 9].map((t) => latest([0, 1, 2], t)), [-1, 0, 0, 2]);
  assert.deepEqual([keeps(5, "<= 5"), keeps(6, "<= 5"), keeps(3, "between 2 and 4"), keeps(9, "")], [true, false, true, true]);
  const s = summary(signal("a", { limit: "<= 5" }));
  assert.deepEqual([s.low, s.high, s.highAt, s.count, s.out, s.first], [1, 6, 1, 2, 1, 1]);
});

test("values stand under what they are about, rewards and policy first", () => {
  const found = topics(["error/joints/left", "loss/critic", "policy/entropy", "reward/total", "error/tip", "train/mean_reward", "Force (N)"].map((name) => signal(name)));
  assert.deepEqual(found.map((t) => [t.title, t.signals.length]), [["Rewards", 1], ["Policy", 1], ["Learning", 2], ["Error", 2], ["Force", 1]]);
  assert.deepEqual(["strain/gauge 1", "robot/reaction", "run/criticTrain", "approx_kl", "Speed (rad/s)"].map(topic), ["Strain", "Robot", "Learning", "Policy", "Speed"]);
});

test("a checkpoint is judged by what was measured at the checkpoints", () => {
  const flags = [0, 1, 2].map((at) => ({ at, text: `Round ${at}` })), one = (name: string, times: number[], limit = "") => ({ name, limit, times, values: times.map(() => 1) });
  assert.equal(scored(flags, [one("reward/step", [0, 0.5, 1, 2], ">= 1"), one("gain", [0, 1, 2]), one("time upright", [0, 1, 2], ">= 5"), one("reward/checkpoint", [0, 1], ">= 4")])?.name, "reward/checkpoint");
  assert.equal(scored(flags, [one("gain", [0, 1, 2]), one("start", [0], "<= 1")]), undefined);
});

test("checkpoints come from the stream of that name, in order", () => {
  const log = (name: string, times: number[], texts: string[]) => ({ name, times, texts, levels: texts.map(() => "INFO") });
  assert.deepEqual(checkpoints([log("notes", [0], ["no"]), log("run/checkpoint", [2, 1], ["Lift\nmore", "Reach"])]), [{ at: 1, text: "Reach" }, { at: 2, text: "Lift" }]);
});
