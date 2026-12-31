import assert from "node:assert/strict";
import { test } from "node:test";
import { facing, type Fact, type Field, frame, interval, sampleStep, taken } from "./wall.ts";

test("a film is seen in time and from all round", () => {
  const fact = { times: [0, 1], around: [4, 0.4, 1.3] } as Fact, eye = (turn: number, tilt: number) => ({ turn, tilt, zoom: 1 });
  assert.deepEqual([taken(fact, 0), taken(fact, 1), taken(fact, 0, eye(0, 0)), taken(fact, 0, eye(-1.5, 0.1)), taken(fact, 0, eye(1.6, 0.9))], [0, 1, 2, 5, 7]);
});

test("a surface that moves is lit and framed where it is, not where it began", () => {
  const points = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]), order = new Uint32Array([0, 1, 2]);
  const still = new Float32Array(9), over = new Float32Array([0, 0, 0, -2, 0, 0, 0, 0, 0]);
  assert.deepEqual([...facing({ points, order }, still)], [0, 0, 1, 0, 0, 1, 0, 0, 1]);
  assert.deepEqual([...facing({ points, order }, over)].filter((_, i) => i % 3 === 2), [-1, -1, -1]);
  assert.deepEqual(frame({ points, moves: [still, over], shapes: [] as Field["shapes"] } as Field), [[-1, 0, 0], [1, 1, 0]]);
});

test("irregular solver steps are reachable in both directions", () => {
  const times = [2, 2.25, 3.5, 4];
  assert.equal(sampleStep(times, 0, -1), 0);
  assert.equal(sampleStep(times, 0, 1), 0.125);
  assert.equal(sampleStep(times, 0.125, 1), 0.75);
  assert.equal(sampleStep(times, 0.75, -1), 0.125);
  assert.equal(sampleStep(times, 1, 1), 1);
  assert.equal(sampleStep(times, 1, -1), 0.75);
  assert.equal(sampleStep([1], 1, 1), 0);
  assert.equal(interval(times, 0.1).nearest, 1);
  assert.equal(interval(times, 0.8).nearest, 2);
});
