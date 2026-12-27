import assert from "node:assert/strict";
import { test } from "node:test";
import { dollars, pace, roof, span, tokens, when } from "./usage.ts";

test("a limit says when it is gone", () => {
  const now = Date.parse("2026-12-25T12:00:00Z"), at = (left: number, hours: number) => pace({ name: "Session", left, resets: new Date(now + hours * 3_600_000).toISOString(), minutes: 300 }, now);
  assert.deepEqual(at(60, 1), { even: 20, resets: "Resets in 1h", words: "On pace", state: "ok" });
  assert.deepEqual(at(20, 4), { even: 80, resets: "Resets in 4h", words: "Gone in 15m at this pace", state: "short" });
  assert.equal(at(0, 2).words, "Used up");
  assert.equal(at(98, 4.9).words, "");
  assert.equal(at(50, -1).resets, "Resets now");
  assert.deepEqual(pace({ name: "x", left: 100, resets: null, minutes: 300 }, now), { resets: "", words: "", state: "ok" });
});

test("numbers read well", () => {
  assert.deepEqual([4, 60, 144, 1440, 4600].map(span), ["4m", "1h", "2h 24m", "1d", "3d 4h"]);
  assert.deepEqual([0, 0.004, 2670.688].map(dollars), ["$0.00", "<$0.01", "$2,670.69"]);
  assert.deepEqual([0, 999, 1000, 371_970_871, 999_999_999].map(tokens), ["0", "999", "1.00K", "372M", "1.00B"]);
  assert.deepEqual(["2026-12-05", "2026-12-05T04"].map(when), ["5 Dec", "04:00"]);
  assert.deepEqual([0, 0.7, 130, 1000].map(roof), [1, 0.8, 150, 1000]);
});
