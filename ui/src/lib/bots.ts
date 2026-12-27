// How the four workers and the one you learn with move: the same poses as in the desktop app, which explains them (desktop/src/bots.rs).
import type { StageName } from "@/lib/api";

/** What a piece of work is about. It changes how a worker works; several are shown in turn. */
export type Act = "usual" | "heat" | "flow" | "sound" | "electric" | "motion" | "magnet" | "radio" | "grains" | "mix" | "touch" | "read" | "listen" | "tell" | "show" | "ask";
export type Mood = "idle" | "work" | `work ${string}` | "done" | "oops" | "asleep" | "seek";
const ACTS: Record<string, Act> = { heat: "heat", chemistry: "mix", flow: "flow", grains: "grains", sound: "sound", electronics: "electric", magnetics: "magnet", radio: "radio", motion: "motion", touch: "touch" };
/** The mood for work in these fields of engineering. */
export const working = (fields: string[]): Mood => `work ${[...new Set(fields.map((f) => ACTS[f] ?? "usual"))].sort().join(" ") || "usual"}`;
const isWork = (mood: Mood) => mood.startsWith("work");
const TURNS = 5.2;
/** Whose turn it is after `t` seconds, how long it has been, and how far its tool is out. */
function nowActing(acts: Act[], t: number): { act: Act; t: number; out: number } {
  if (acts.length < 2) return { act: acts[0] ?? "usual", t, out: ease(t / 0.3) };
  const from = max(t, 0), own = from % TURNS;
  return { act: acts[floor(from / TURNS) % acts.length], t: own, out: ease(own / 0.3) * ease((TURNS - own) / 0.3) };
}
const actsOf = (mood: Mood) => mood.split(" ").slice(1) as Act[];
export type Scene = "looking" | "found" | "story";
type P = [number, number];
interface Pose { at: P; tall: number; lean: number; wobble: number; turn: number; gaze: P; open: number; wink: number; smile: number; brow: number; tool: number; zzz: number; seen: number }
const rest = (): Pose => ({ at: [0, 0], tall: 1, lean: 0, wobble: 0, turn: 0, gaze: [0, 0], open: 1, wink: 0, smile: 0, brow: 0, tool: 0, zzz: 0, seen: 1 });

const STAGES: StageName[] = ["design", "simulate", "verify", "audit"];
const COLOR: Record<StageName, string> = { design: "#6d9bff", simulate: "#ff9d4d", verify: "#45d0b0", audit: "#c08bff" };
const WHITE = "#ffffff", GROUND = "#0a0a0b", INK = "#f4f4f5", INK_2 = "#c8c8cd", INK_3 = "#a1a1aa", WARN = "#e2bd75", FAIL = "#f18d8b", PASS = "#78cb9b";
const CHALK = "#f1ede3", LEARN = 4;
const { PI, sin, cos, abs, min, max, exp, floor, hypot } = Math, TAU = PI * 2;

const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const mix = (a: string, b: string, k: number) => "#" + rgb(a).map((v, i) => Math.round(v + (rgb(b)[i] - v) * k).toString(16).padStart(2, "0")).join("");
const mod = (a: number, b: number) => ((a % b) + b) % b;
const clamp = (t: number, a: number, b: number) => min(max(t, a), b);
const tint = (who: number) => (who === LEARN ? CHALK : COLOR[STAGES[who]]);
const ease = (t: number) => { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); };
const bump = (t: number) => (t >= 0 && t < 1 ? sin(t * PI) : 0);
const ring = (t: number) => (t < 0 ? 0 : ease(t / 0.06) * exp(-6 * t) * cos(15 * t));
function chance(a: number, b: number) {
  let x = Math.imul(a, 0x9e3779b1) ^ Math.imul(b, 0x85ebca77);
  x = Math.imul(x ^ (x >>> 15), 0x2c1b3c6d);
  x = Math.imul(x ^ (x >>> 12), 0x297a2d39);
  return ((x ^ (x >>> 15)) >>> 8) / 16777216;
}
function blend(a: Pose, b: Pose, k: number): Pose {
  const out = rest(), m = (x: number, y: number) => x + (y - x) * k;
  for (const key of Object.keys(out) as (keyof Pose)[]) {
    if (key === "at" || key === "gaze") out[key] = [m(a[key][0], b[key][0]), m(a[key][1], b[key][1])];
    else out[key] = m(a[key], b[key]);
  }
  return out;
}

function blink(who: number, t: number) {
  const slot = floor(t / 3.1), start = slot * 3.1 + chance(who, slot) * 2.4;
  return 1 - max(bump((t - start) / 0.15), chance(who + 9, slot) > 0.75 ? bump((t - start - 0.24) / 0.15) : 0);
}
function drift(who: number, t: number): P {
  const slot = floor(t / 1.55), now = t - slot * 1.55;
  const spot = (n: number): P => { n = max(n, 0); return chance(who + 3, n) < 0.38 ? [0, 0] : [chance(who + 5, n) * 1.8 - 0.9, chance(who + 7, n) * 1.2 - 0.6]; };
  const a = spot(slot - 1), b = spot(slot), k = ease(now / 0.16);
  return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k];
}
const TRICK = 5.4;
function idle(who: number, t: number) {
  const p = { ...rest(), tall: 1 + 0.034 * sin((t * TAU) / 2.6 + who * 1.1), lean: 1.3 * sin((t * TAU) / 4.2 + who * 0.9), gaze: drift(who, t), open: blink(who, t) };
  const own = t + who * 1.7, slot = floor(own / TRICK), now = own - slot * TRICK - 3;
  const trick = floor(chance(who + 11, slot) * 5);
  if (trick === 0) {
    p.at[1] -= 8.4 * bump((now - 0.15) / 0.38) + 4 * bump((now - 0.6) / 0.26);
    p.tall += 0.1 * bump((now - 0.15) / 0.38) - 0.15 * bump(now / 0.15) - 0.16 * ring(now - 0.53);
    p.smile = ease((now - 0.1) / 0.15) * ease((1.1 - now) / 0.2);
  } else if (trick === 1) { const k = ease(now / 0.18) * ease((1.35 - now) / 0.2); p.wink = k; p.lean += 3.6 * k; p.tall += 0.04 * k; }
  else if (trick === 2) { const k = ease(now / 0.22) * ease((1.85 - now) / 0.25); p.gaze = [sin(now * 3.6) * k, -0.25 * k]; p.lean += sin(now * 3.6) * 4.2 * k; p.at[1] -= 1.8 * abs(sin(now * 7.2)) * k; }
  else if (trick === 3) { const k = ease(now / 0.5) * ease((1.85 - now) / 0.32); p.tall += 0.16 * k - 0.14 * ring(now - 1.85); p.open *= 1 - k; p.brow = 0.45 * k; }
  else { p.wobble = 2.8 * ring(now) + (now > 0 ? 1.5 * exp(-2 * now) : 0); p.smile = ease(now / 0.15) * ease((1.5 - now) / 0.2); p.at[1] -= 3 * bump(now / 0.34); }
  return p;
}

const SWING = 1.05;
function hammer(t: number) {
  const now = mod(t, SWING);
  return { raised: now < 0.62 ? ease(now / 0.62) : 1 - min((now - 0.62) / 0.1, 1) ** 2, hit: now >= 0.72 ? now - 0.72 : t >= SWING ? now + SWING - 0.72 : -1 };
}
const DRAWN = 1.9;
const corner = (i: number): P => [24 + 7.6 * cos((i * PI) / 3 - PI / 2), 34.4 + 7.6 * sin((i * PI) / 3 - PI / 2)];
const CUBE: P[] = [corner(1), corner(2), corner(3), corner(4), corner(5), corner(0), corner(1), [24, 34.4], corner(3), [24, 34.4], corner(5)];
const arc = (c: P, r: number, from: number, to: number): P[] => Array.from({ length: 9 }, (_, i) => { const a = from + ((to - from) * i) / 8; return [c[0] + r * cos(a), c[1] + r * sin(a)]; });
/** What a kind of work is about, in one line: Design draws it, Verify looks at it closely, Audit hammers on it. */
const SKETCH: Partial<Record<Act, P[]>> = {
  electric: [[14, 32], [18, 32], [18, 29], [30, 29], [30, 32], [34, 32], [30, 32], [30, 37], [34, 37], [30, 37], [30, 40], [18, 40], [18, 37], [14, 37], [18, 37], [18, 32]], // a chip with its legs
  touch: [[17, 27], [31, 27], [31, 38], [26, 38], [26, 41.5], [22, 41.5], [22, 38], [17, 38], [17, 27], [21.7, 27], [21.7, 38], [26.3, 38], [26.3, 27], [31, 27], [31, 32.5], [17, 32.5]], // a sensing pad with its cable
  heat: [[16, 41], [32, 41], [32, 37.5], [31, 37.5], [31, 28], [28.6, 28], [28.6, 37.5], [25.2, 37.5], [25.2, 28], [22.8, 28], [22.8, 37.5], [19.4, 37.5], [19.4, 28], [17, 28], [17, 37.5], [16, 37.5], [16, 41]], // a heat sink
  flow: [[14, 34.6], [15, 32], [18, 30.2], [22, 30], [27, 31.8], [34.5, 36.4], [27, 36.6], [20, 37.4], [16, 37], [14, 34.6]], // a wing
  sound: [[16, 31.4], [20, 31.4], [27, 26.8], [27, 42], [20, 37.4], [16, 37.4], [16, 31.4], [20, 31.4], [20, 37.4]], // a loudspeaker
  motion: Array.from({ length: 33 }, (_, i): P => { const r = i % 4 < 2 ? 7.8 : 5.6, a = (i * TAU) / 32; return [24 + r * cos(a), 34.4 + r * sin(a)]; }), // a gear
  magnet: [[17, 41], ...arc([24, 34], 7, PI, TAU), [31, 41], [27.6, 41], ...arc([24, 34], 3.6, TAU, PI), [20.4, 41], [17, 41]],
  radio: [[18, 41.5], [24, 27], [30, 41.5], [20.6, 35.6], [27.4, 35.6], [18, 41.5]], // a mast
  grains: [[15, 28], [33, 28], [26.4, 36], [26.4, 41], [21.6, 41], [21.6, 36], [15, 28]], // a hopper
  mix: [[21.6, 27], [21.6, 31.5], [15.5, 40], [17, 42], [31, 42], [32.5, 40], [26.4, 31.5], [26.4, 27], [21.6, 27]], // a flask
};
function along(line: P[], part: number) {
  let left = line.slice(1).reduce((sum, b, i) => sum + hypot(b[0] - line[i][0], b[1] - line[i][1]), 0) * clamp(part, 0, 1);
  const out = [line[0]];
  for (let i = 1; i < line.length; i++) {
    const [a, b] = [line[i - 1], line[i]], d = hypot(b[0] - a[0], b[1] - a[1]), k = min(left / d, 1);
    out.push([a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]);
    if ((left -= d) <= 0) break;
  }
  return { line: out, tip: out[out.length - 1] };
}
/** What is drawn of the part so far, and the pencil, which goes back to the start for the next round. */
function drawing(act: Act, t: number) {
  const shape = SKETCH[act] ?? CUBE, now = mod(t, DRAWN), { line, tip } = along(shape, now / (DRAWN - 0.5)), back = ease((now - DRAWN + 0.45) / 0.45);
  return { line, tip: [tip[0] + (shape[0][0] - tip[0]) * back, tip[1] + (shape[0][1] - tip[1]) * back] as P };
}
/** Where the lens is. With something to look at it moves over that, otherwise it looks at you. */
const lens = (act: Act, t: number): P => [24.2 + 8.5 * sin(t * 1.9), (SKETCH[act] ? 34 : 20.5) + 2.5 * sin(t * 3.8)];
/** The pieces of a line that lie in a circle. */
function within(line: P[], c: P, r: number) {
  const out: P[][] = [[]];
  for (let n = 1; n < line.length; n++) for (let i = 0; i <= 8; i++) {
    const p = [0, 1].map((k) => line[n - 1][k] + ((line[n][k] - line[n - 1][k]) * i) / 8) as P;
    if (hypot(p[0] - c[0], p[1] - c[1]) < r) out[out.length - 1].push(p); else if (out[out.length - 1].length) out.push([]);
  }
  return out.filter((piece) => piece.length > 1);
}

/** How strong the current is right now: a flash every so often. */
const spark = (t: number) => { const now = mod(t, 1.3) - 0.5; return now < 0 ? 0 : ease(now / 0.05) * ease((0.42 - now) / 0.2); };

/** Where a finger presses on the sensor, and how hard. */
const press = (t: number): [P, number] => { const n = floor(t / 0.9), now = t / 0.9 - n; return [[19 + 5 * floor(chance(n, 61) * 3), 31.5 + 4.5 * floor(chance(n, 62) * 2)], ease(now / 0.25) * ease((0.85 - now) / 0.25)]; };
function work(who: number, acts: Act[], all: number) {
  const { act, t, out } = nowActing(acts, all), still = { ...rest(), open: blink(who, t) };
  const p = { ...still, at: [0, 0] as P, tool: out };
  if (who === 0) {
    const { tip } = drawing(act, t);
    p.gaze = [(tip[0] - 24) / 9, 0.95];
    p.lean = (tip[0] - 24) * 0.16;
    p.tall = 1 + 0.05 * bump((mod(t, DRAWN) - DRAWN + 0.45) / 0.4);
  } else if (who === 1 && act === "heat") {
    const now = mod(t, 1.3), hop = bump(now / 0.36);
    p.at[1] = -5 * hop; p.tall = 0.96 + 0.06 * hop - 0.12 * ring(now - 0.36); p.wobble = 0.7; p.gaze = [0.3 * sin(t * 1.7), 0.7 - 0.6 * hop]; p.brow = 0.8;
  } else if (who === 1 && act === "flow") {
    const gust = 0.5 + 0.5 * sin(t * 2.4);
    p.lean = -2.8 - 1.3 * gust; p.at[1] = -1.4 * gust; p.tall = 1 + 0.035 * cos(t * 2.4); p.wobble = 0.55 * (0.6 + 0.4 * gust); p.gaze = [0.65, -0.15 - 0.12 * gust]; p.smile = 0.25 + 0.45 * ease((gust - 0.55) / 0.35);
  } else if (who === 1 && act === "sound") {
    const beat = abs(sin(t * 1.9 * PI));
    p.at[1] = -2.6 * beat; p.tall = 0.96 + 0.06 * beat; p.lean = 4 * sin(t * 0.95 * PI); p.smile = 1;
  } else if (who === 1 && act === "electric") {
    const hit = spark(t);
    p.at[0] = 0.9 * hit * sin(t * 60); p.tall = 1 + 0.1 * hit; p.wobble = 1.8 * hit; p.open = max(p.open + 0.25 * hit, hit); p.gaze = [0, 0.8 - 1.5 * hit];
  } else if (who === 1 && act === "motion") {
    p.lean = 3.4 * sin(t * 2.6); p.at[1] = -1.4 * abs(sin(t * 2.6)); p.gaze = [0.55 * sin(t * 2.6), 0.75];
  } else if (who === 1 && act === "magnet") {
    const pull = 0.5 + 0.5 * sin(t * 2.4);
    p.tall = 0.84 + 0.05 * pull; p.wobble = 1.1 * pull; p.gaze = [0.2 * sin(t * 1.3), -1]; p.open = max(p.open, 0.3) + 0.12 * pull;
  } else if (who === 1 && act === "radio") {
    p.lean = 4.5 * sin(t * 1.5); p.gaze = [0.8 * sin(t * 1.5), -0.7]; p.tall = 0.88 + 0.03 * sin(t * 6);
  } else if (who === 1 && act === "grains") {
    p.tall = 0.9 + 0.012 * sin(t * 23); p.open = min(p.open, 0.42); p.gaze = [0.3 * sin(t * 1.1), 0.5]; p.brow = 0.6; p.lean = 1.6 * sin(t * 1.6);
  } else if (who === 1 && act === "mix") {
    p.lean = 4 * sin(t * 3.4); p.gaze = [0.4 * sin(t * 3.4), 0.85]; p.tall = 1 + 0.03 * sin(t * 6.8); p.smile = ease((mod(t, 4) - 3) / 0.2) * ease((3.9 - mod(t, 4)) / 0.2);
  } else if (who === 1 && act === "touch") {
    const [spot, hard] = press(t);
    p.gaze = [(spot[0] - 24) / 7, 0.9]; p.tall = 1 - 0.07 * hard; p.smile = ease((hard - 0.55) / 0.3); p.lean = (24 - spot[0]) * 0.25 * hard;
  } else if (who === 1) {
    const now = mod(t, 2.6), shaken = ease(now / 0.2) * ease((1.35 - now) / 0.25), pressed = ease((now - 1.4) / 0.3) * ease((2.02 - now) / 0.06);
    p.at[0] = 1.5 * shaken * sin(t * 34);
    p.wobble = 2.8 * shaken + 2 * ring(now - 2.02);
    p.tall = 1 - 0.24 * pressed + 0.2 * ring(now - 2.02);
    p.gaze = [0.35 * cos(t * 34) * shaken, 0.25 * pressed];
    p.open = min(p.open, 1 - 0.75 * pressed) + 0.15 * shaken;
  } else if (who === 2) {
    const l = lens(act, t);
    p.gaze = [(l[0] - 24.2) / 9, min((l[1] - 19) / 9, 0.95)];
    p.lean = (l[0] - 24.2) * (SKETCH[act] ? 0.2 : 0.42);
    p.at[1] = -0.8 * abs(sin(t * 3.8));
  } else if (who === LEARN && act === "listen") {
    // It leans towards the person, and nods along.
    p.lean = 2.6 + 0.6 * sin(t * 1.3); p.gaze = [0.35, 0.85]; p.tall = 1.02 - 0.035 * max(sin(t * 3.1), 0); p.open = min(p.open * 1.08, 1.08);
  } else if (who === LEARN && act === "tell") {
    // It has it: up it hops, and explains with its whole body.
    p.gaze = [0.6 * sin(t * 2.4), 0.1 * sin(t * 4.8)]; p.lean = 5 * sin(t * 2.4) * ease((t - 0.7) / 0.3);
    p.tall = 1 + 0.05 * sin(t * 7.2) - 0.14 * bump(t / 0.2) + 0.1 * bump((t - 0.2) / 0.5) - 0.14 * ring(t - 0.7);
    p.at[1] = -11 * bump((t - 0.2) / 0.5); p.smile = 1;
  } else if (who === LEARN && act === "show") {
    // It bends down to its answer, then checks that you saw it.
    const now = mod(t, 3.2), up = ease(now / 0.3) * ease((2 - now) / 0.3);
    p.gaze = [0.5 * up, 1.1 * up]; p.lean = 5 * up; p.tall = 1 - 0.08 * up; p.at[1] = -5 * bump((now - 0.25) / 0.4); p.smile = ease((now - 2.2) / 0.2) * ease((3.1 - now) / 0.2);
  } else if (who === LEARN && act === "ask") {
    // Its head to one side, it waits for your answer.
    const k = ease(t / 0.35);
    p.lean = 5 * k + 0.6 * sin(t * 1.4); p.gaze = [0.1, -0.25 * k]; p.brow = 0.5 * k; p.at[1] = -4 * bump((mod(t, 4.2) - 3.4) / 0.3);
  } else if (who === LEARN) {
    // It reads line by line, and looks up to think it over.
    const now = mod(t, 7.6), line = mod(now, 1.1), reads = ease(now / 0.3) * ease((4.4 - now) / 0.3), over = line < 0.86 ? line / 0.86 : 1 - ease((line - 0.86) / 0.24), thinks = ease((now - 4.4) / 0.3) * ease((7.6 - now) / 0.3);
    p.gaze = [reads * (1.5 * over - 0.75) + 0.8 * thinks * sin((now - 4.4) * 1.9), 0.8 * reads - 0.95 * thinks];
    p.lean = 1.6 * reads * (2 * over - 1) + 4 * thinks * sin((now - 4.4) * 1.9); p.tall = 1 - 0.03 * reads + 0.05 * thinks; p.brow = 0.35 * thinks;
  } else {
    const { raised, hit } = hammer(t);
    p.brow = -1;
    p.gaze = [0.8, 0.55 - 0.7 * raised];
    p.lean = 3.2 - 5.5 * raised;
    p.at[0] = -4;
    p.tall = 1 + 0.05 * raised - 0.09 * ring(hit);
    p.open = min(p.open, 0.72);
  }
  return blend(still, p, out);
}

function pose(who: number, mood: Mood, t: number, since: number): Pose {
  if (mood === "idle") {
    const p = idle(who, t);
    // It was asleep before: it wakes with a start.
    if (who === LEARN) { p.at[1] -= 9 * bump((since - 0.1) / 0.4); p.tall -= 0.16 * bump(since / 0.14) + 0.16 * ring(since - 0.5); }
    return p;
  }
  if (isWork(mood)) return work(who, actsOf(mood), since);
  if (mood === "done") {
    const air = clamp((since - 0.16) / 0.6, 0, 1), hopNow = mod(t + who * 1.4, 4), hop = (bump(hopNow / 0.34) + 0.45 * bump((hopNow - 0.38) / 0.24)) * ease((since - 2.2) / 0.8);
    return { ...rest(), at: [0, -10.5 * bump(air) - 4.8 * hop], turn: air < 1 ? -TAU * ease(air) : 0,
      tall: 1 - 0.2 * bump(since / 0.18) + 0.11 * bump(air) - 0.2 * ring(since - 0.76) + 0.05 * hop + 0.026 * sin(t * 2.4 + who), lean: 2.5 * sin(t * 2 + who) * ease(since - 1), smile: ease(since / 0.15) };
  }
  if (mood === "oops") {
    const no = sin(since * 21) * exp(-2.6 * since), low = ease((since - 0.35) / 0.4);
    return { ...rest(), lean: 9 * no, gaze: [no, 0.75 * low], tall: 1 - 0.09 * low + 0.018 * sin(t * 1.9), brow: ease(since / 0.2), open: blink(who, t) * (1 - 0.25 * low) };
  }
  if (mood === "asleep") return { ...rest(), tall: 0.93 + 0.036 * sin((t * TAU) / 4.2 + who), lean: 1.5 + 0.4 * cos((t * TAU) / 4.2), open: 0, zzz: 1 };
  const turn = sin(since * 2.3 + who * 1.3), bob = max(sin(since * 4.6 + who * 2.6), 0);
  return { ...rest(), gaze: [turn * 1.1, -0.3], lean: turn * 5.4, at: [0, -3 * bob], tall: 1 + 0.045 * bob, open: blink(who, t) * 1.1 };
}

/** Draws in the units of one worker, wherever and however large it is. */
class Brush {
  from: P = [0, 0];
  seen = 1;
  readonly c: CanvasRenderingContext2D;
  readonly scale: number;
  constructor(c: CanvasRenderingContext2D, scale: number) { this.c = c; this.scale = scale; }
  to(p: P): P { return [this.from[0] + p[0] * this.scale, this.from[1] + p[1] * this.scale]; }
  private path(points: P[]) { this.c.beginPath(); points.forEach((p) => this.c.lineTo(...this.to(p))); }
  fill(points: P[], color: string | CanvasGradient, alpha = 1) { this.c.globalAlpha = alpha * this.seen; this.c.fillStyle = color; this.path(points); this.c.fill(); }
  line(points: P[], width: number, color: string, alpha = 1) {
    if (width <= 0 || alpha <= 0) return;
    this.c.globalAlpha = alpha * this.seen; this.c.strokeStyle = color; this.c.lineWidth = width * this.scale; this.c.lineCap = this.c.lineJoin = "round"; this.path(points); this.c.stroke();
  }
  oval(at: P, rx: number, ry: number, color: string, alpha = 1) { this.fill(Array.from({ length: 32 }, (_, i) => [at[0] + rx * cos((i * TAU) / 32), at[1] + ry * sin((i * TAU) / 32)]), color, alpha); }
}
/** The body at rest, the same for all of them: 168 dense Bezier points so every silhouette renders SVG-smooth with zero ridges. */
const BODY = (() => {
  const SEG = 28;
  let at: P = [24, 4];
  const right = ([[[33.6, 4], [38.4, 11], [39.4, 19.6]], [[40, 24.6], [44, 28.2], [44, 34.2]], [[44, 41.6], [36, 44], [24, 44]]] as [P, P, P][]).flatMap(([b, c, d]) => {
    const from = at;
    at = d;
    return Array.from({ length: SEG }, (_, i) => { const t = (i + 1) / SEG, u = 1 - t; return [0, 1].map((k) => u ** 3 * from[k] + 3 * u * u * t * b[k] + 3 * u * t * t * c[k] + t ** 3 * d[k]) as P; });
  });
  return [...right, ...right.slice(0, SEG * 3 - 1).reverse().map(([x, y]): P => [48 - x, y]), [24, 4] as P];
})();
function bend(p: P, pose: Pose, t: number): P {
  const up = (44 - p[1]) / 40;
  const x = (p[0] - 24) / Math.sqrt(max(pose.tall, 0.3)) + pose.lean * up * up + pose.wobble * sin(up * 4.5 - t * 19) * up, y = 18 - (44 - p[1]) * pose.tall;
  const s = sin(pose.turn), c = cos(pose.turn);
  return [24 + x * c - y * s + pose.at[0], 26 + x * s + y * c + pose.at[1]];
}

function body(b: Brush, color: string, pose: Pose, t: number) {
  const c = b.to(bend([17, 11], pose, t)), light = b.c.createRadialGradient(...c, 0, ...c, 41 * b.scale);
  light.addColorStop(0, mix(color, WHITE, 0.38)); light.addColorStop(0.45, color); light.addColorStop(1, mix(color, GROUND, 0.42));
  b.fill(BODY.map((p) => bend(p, pose, t)), light);
}
function face(b: Brush, pose: Pose, t: number) {
  const on = (p: P) => bend(p, pose, t), [gx, gy] = pose.gaze;
  for (const side of [-1, 1]) {
    const turned = max(1 - 0.22 * max(gx * side, 0), 0.5), c: P = [24.25 + gx * 4.2 + side * 5.25 * (1 - 0.1 * abs(gx)), 19.5 + gy * 3.2];
    const open = pose.open * (side > 0 ? 1 - pose.wink : 1), smile = max(pose.smile, side > 0 ? pose.wink : 0);
    const curve = (deep: number) => [-1, -0.6, -0.25, 0, 0.25, 0.6, 1].map((x) => on([c[0] + 3.3 * turned * x, c[1] + 1.4 - deep * (1 - x * x)]));
    if (smile > 0.5) {
      b.line(curve(3.6 * (smile * 2 - 1)), 2.3, GROUND);
      b.oval(on([c[0] + side * 1.4 * turned, c[1] + 4.2]), 2.1 * turned, 1.15, mix(FAIL, WHITE, 0.25), 0.32 * ease((smile - 0.5) / 0.35));
    }
    else if (open < 0.12) b.line(curve(-1.8 * pose.zzz), 2, GROUND);
    else {
      const at = on(c);
      b.oval(at, 2.6 * turned, 3.8 * open * (1 - smile), GROUND);
      if (open > 0.5) b.oval([at[0] + 0.9 * turned, at[1] - 1.5 * open], 0.9, 0.9, WHITE);
    }
    if (abs(pose.brow) > 0.05) { const tilt = pose.brow * side * 1.5, y = c[1] - 5.6; b.line([on([c[0] - 2.7, y - tilt]), on([c[0] + 2.7, y + tilt])], 1.7, GROUND, min(abs(pose.brow), 1)); }
  }
}
/** One pair of glasses: two lenses in one frame, a bridge, and handles that run back to the ears. `worn` 0: in the air above it, folded. */
function glasses(b: Brush, pose: Pose, t: number, worn: number) {
  if (worn <= 0.01) return;
  const [gx, gy] = pose.gaze, lands = ease(worn / 0.8), up = 26 * (1 - lands), tilt = -0.5 * (1 - lands) + 0.13 * bump((worn - 0.7) / 0.3), folds = ease((worn - 0.35) / 0.5);
  const mid: P = [24.25 + gx * 4.2, 19.3 + gy * 3.2 + slipped(pose, t) * folds], seen = ease(worn / 0.25);
  const on = (x: number, y: number): P => bend([mid[0] + x * cos(tilt) - y * sin(tilt), mid[1] - up + x * sin(tilt) + y * cos(tilt)], pose, t);
  // The far side of a turned head is seen at a slant.
  const wide = (side: number) => max(1 - 0.16 * max(gx * side, 0), 0.6);
  for (const side of [-1, 1]) {
    const w = 5.1 * wide(side), x = side * (0.9 + w);
    const rim = Array.from({ length: 41 }, (_, i): P => { const a = (i * TAU) / 40, round = (v: number) => Math.sign(v) * abs(v) ** 0.72; return on(x + w * round(cos(a)), 5 * round(sin(a)) + (sin(a) > 0 ? -0.35 * abs(cos(a)) : 0)); });
    b.fill(rim, WHITE, 0.3 * seen); b.line(rim, 1.35, FRAME, seen);
    b.line([on(x - side * w * 0.95, -4.5), on(x + side * w * 0.55, -5), on(x + side * (w + 0.5), -3.9)], 2.3, FRAME, seen); // the brow of the frame is its strongest part
    // The handle: from the hinge along the side of the head, and down behind the ear.
    const hinge = x + side * (w + 0.3), ear = side * 14.1 - gx * 3.6, reach = (k: number, y: number) => on(hinge + (ear - hinge) * k * folds, y);
    b.line([reach(0, -3.5), reach(0.6, -3.2), reach(1, -2.5)], 1.65, FRAME, seen); b.line([reach(1, -2.5), reach(1.02, -0.8), reach(0.96, 1)], 1.75, FRAME, seen * folds);
    const shine = (mod(t, 6) - 4.6 - 0.12 * side) / 0.6, s = x - 4 + 8 * clamp(shine, 0, 1);
    b.line([on(s + 1.3, -2.8), on(s - 1.3, 2.8)], 1.6, WHITE, 0.9 * bump(shine) * seen);
    b.line([on(x - w * 0.55, -1.4), on(x - w * 0.2, -3)], 1, WHITE, 0.55 * seen);
  }
  b.line([on(-1.3, -1.6), on(-0.6, -2.5), on(0.6, -2.5), on(1.3, -1.6)], 1.7, FRAME, seen);
}
const FRAME = mix(GROUND, CHALK, 0.1);
/** How far the glasses have slid down its face. They creep, and are pushed up again; asleep they hang low. */
function slipped(pose: Pose, t: number) { const now = mod(t, 11); return max(2.4 * ease((now - 3) / 5) * ease((9 - now) / 0.18), 3 * pose.zzz); }
function block(b: Brush, c: P, r: number, tall: number, turned: number, color: string) {
  const at = (i: number): P => { const a = (i * PI) / 3 - PI / 2 + turned; return [c[0] + r * cos(a), c[1] + r * sin(a) * tall]; };
  b.fill([at(5), at(0), at(1), c], mix(color, WHITE, 0.35)); b.fill([at(1), at(2), at(3), c], color); b.fill([at(3), at(4), at(5), c], mix(color, GROUND, 0.3));
}
function tool(b: Brush, who: number, acts: Act[], pose: Pose, all: number) {
  const { act, t } = nowActing(acts, all);
  const k = pose.tool, color = tint(who), on = (p: P) => bend(p, pose, t);
  if (k < 0.02 || who === LEARN) return; // it has nothing but its glasses
  if (who === 0) {
    const now = mod(t, DRAWN), { line, tip: at } = drawing(act, t), tip = on(at), far = (d: number): P => [tip[0] + d * 0.62 * k, tip[1] - d * 0.78 * k];
    b.line(line.map(on), 1.5, WHITE, 0.95 * k * ease((DRAWN - now) / 0.18));
    b.line([far(3.4), far(16)], 4.2, WARN); b.line([far(16), far(18.2)], 4.2, FAIL); b.line([far(1), far(3.2)], 2, INK);
  } else if (who === 1 && act === "heat") {
    [12, 24, 36].forEach((x, i) => {
      const own = i * 1.9, high = k * (9.5 + 2.6 * sin(t * 11 + own) + (i === 1 ? 2.5 : 0)), sway = 1.3 * sin(t * 7 + own);
      const flame = (w: number, h: number): P[] => [[x - w, 47], [x - w * 1.05, 47 - h * 0.32], [x - w * 0.45 + sway * 0.4, 47 - h * 0.62], [x + sway, 47 - h], [x + w * 0.55 + sway * 0.4, 47 - h * 0.55], [x + w * 1.05, 47 - h * 0.28], [x + w, 47]];
      b.fill(flame(4.6 * k, high), "#ff4a28"); b.fill(flame(2.3 * k, high * 0.55), "#ffd24a");
    });
    const down = mod(t * 0.7, 1), c = on([37.5 + 2 * down, 9 + 15 * down]), drop = mix(COLOR.design, WHITE, 0.45), seen = k * Math.sqrt(bump(down));
    b.oval(c, 1.7, 2.1, drop, seen); b.fill([[c[0] - 1.4, c[1] - 0.9], [c[0], c[1] - 4.4], [c[0] + 1.4, c[1] - 0.9]], drop, seen);
  } else if (who === 1 && act === "flow") {
    // Graceful spiral-curl wind ribbons sweeping above the crown + crisp spinning 4-blade anemometer pinwheel on the right flank.
    const breeze = mix(COLOR.design, WHITE, 0.55);
    ([[1.5, -1, 18, 0.55, 4], [6.5, -1, 12, 0.72, 1]] as [number, number, number, number, number][]).forEach(([baseY, curlDir, len, speed, xOff], n) => {
      const phase = mod(t * speed + n * 0.48, 1), seen = k * Math.sqrt(bump(phase));
      if (seen < 0.02) return;
      const x0 = xOff + phase * (20 - n * 4), ribbon: P[] = [];
      for (let i = 0; i <= 11; i++) { const u = i / 11; ribbon.push([x0 + u * len, baseY + 0.9 * sin(u * PI * 1.4 - t * 4 + n)]); }
      const tip = ribbon[ribbon.length - 1], r0 = 2.4 - 0.35 * n, cx = tip[0], cy = tip[1] + curlDir * r0;
      for (let j = 1; j <= 10; j++) { const u = j / 10, a = -curlDir * (PI / 2) + curlDir * u * PI * 1.55, r = r0 * (1 - 0.55 * u); ribbon.push([cx + r * cos(a), cy + r * sin(a)]); }
      b.line(ribbon, 1.55, breeze, 0.88 * seen);
    });
    for (let i = 0; i < 3; i++) {
      const p = mod(t * 0.8 + chance(i, 91), 1), x = 5 + p * 35, y = -1.5 + i * 2.8 + sin(p * TAU + i);
      b.oval([x, y], 0.85 * k, 0.85 * k, WHITE, 0.68 * k * bump(p));
    }
    const base = on([38, 42]), hub = on([40, 27.5]), spin = t * 5.8 + 0.55 * sin(t * 2.4);
    b.line([base, hub], 1.65 * k, INK_2, 0.92 * k);
    for (let j = 0; j < 4; j++) {
      const a = spin + (j * PI) / 2, sa = sin(a), ca = cos(a), px = -sa, py = ca, r = 6.4 * k;
      b.fill([hub, [hub[0] + ca * r * 0.42 + px * r * 0.36, hub[1] + sa * r * 0.42 + py * r * 0.36], [hub[0] + ca * r + px * r * 0.16, hub[1] + sa * r + py * r * 0.16], [hub[0] + ca * r * 0.55 - px * r * 0.12, hub[1] + sa * r * 0.55 - py * r * 0.12]], j % 2 === 0 ? breeze : INK, 0.96 * k);
    }
    b.oval(hub, 1.55 * k, 1.55 * k, "#f07c49", k);
  } else if (who === 1 && act === "sound") {
    for (const n of [0, 1]) {
      const out = mod(t * 0.95 + n * 0.5, 1), wave = mix(color, WHITE, 0.3), seen = k * Math.sqrt(bump(out));
      b.line(arc([24, 22], 19 + 11 * out, -0.5, 0.5), 1.9, wave, seen); b.line(arc([24, 22], 19 + 11 * out, PI - 0.5, PI + 0.5), 1.9, wave, seen);
    }
    b.line(Array.from({ length: 13 }, (_, i) => on([24 + 16 * cos((PI * i) / 12), 19 - (17.6 + 6 * (1 - k)) * sin((PI * i) / 12)])), 2.6 * k, INK);
    for (const x of [8.4, 39.6]) b.oval(on([x, 20]), 3.3 * k, 5.4 * k, INK_2);
  } else if (who === 1 && act === "electric") {
    const hit = spark(t);
    b.fill(([[18, 30], [30, 30], [30, 40], [18, 40]] as P[]).map(on), mix(GROUND, color, 0.12), k);
    for (const y of [32, 35, 38]) for (const x of [16, 30.6]) b.line([on([x, y]), on([x + 1.4, y])], 1.4, INK_2, k);
    b.oval(on([24, 35]), 1.7 + 0.8 * hit, 1.7 + 0.8 * hit, mix(WARN, WHITE, 0.6 * hit), k * (0.35 + 0.65 * hit));
    for (const side of [-1, 1]) b.line([[17.5, 4], [21, 0.5], [20, -1], [25, -6.5]].map((p): P => [24 + side * p[0], p[1] + 10]), 2.2, mix(WARN, WHITE, 0.4), k * hit);
  } else if (who === 1 && act === "motion") {
    // A pair of wheels that drive each other.
    const wheel = (c: P, r: number, teeth: number, a: number, tint: string) => {
      b.fill(Array.from({ length: teeth * 4 }, (_, i): P => { const at = a + (i * TAU) / (teeth * 4), far = r * (i % 4 < 2 ? 1.2 : 0.88); return on([c[0] + far * cos(at), c[1] + far * sin(at)]); }), tint, k);
      b.oval(on(c), r * 0.34, r * 0.34, mix(GROUND, color, 0.25), k);
    };
    wheel([18.4, 35.4], 5.8 * k, 9, t * 2.2, INK); wheel([28.9, 32.2], 4.3 * k, 7, -t * 2.2 * 9 / 7 + 0.35, mix(COLOR.design, WHITE, 0.35));
  } else if (who === 1 && act === "magnet") {
    const pull = 0.5 + 0.5 * sin(t * 2.4), y = -0.8 - 3 * (1 - k) + 0.6 * sin(t * 2.4);
    b.line([[18.8, y + 3.4], ...arc([24, y], 5.2, PI, TAU), [29.2, y + 3.4]], 3.6, FAIL, k);
    for (const x of [18.8, 29.2]) b.line([[x, y + 3.4], [x, y + 4.6]], 3.6, INK, k);
    for (let i = 0; i < 7; i++) { // filings leap up to it
      const up = mod(t * 0.9 + chance(i, 71), 1), from = 4 + 40 * chance(i, 72), end = i % 2 ? 18.8 : 29.2, x = from + (end - from) * up * up, at: P = [x, 18 + (y - 11) * up * up];
      b.line([[at[0] - 0.9, at[1] + 1.1], [at[0] + 0.9, at[1] - 1.1]], 1.5, INK_2, k * Math.sqrt(bump(up)) * (0.4 + 0.6 * pull));
    }
  } else if (who === 1 && act === "radio") {
    const foot = on([24, 4.5]), top: P = [foot[0] + pose.lean * 0.25, foot[1] - 6.5 * k];
    b.line([foot, top], 1.8, INK_2, k); b.oval(top, 2.1 * k, 2.1 * k, FAIL);
    for (const n of [0, 1, 2]) { const out = mod(t * 0.8 + n / 3, 1), r = 4 + 9 * out, seen = k * Math.sqrt(bump(out)); b.line(arc(top, r, -0.6, 0.6), 1.7, mix(COLOR.audit, WHITE, 0.35), seen); b.line(arc(top, r, PI - 0.6, PI + 0.6), 1.7, mix(COLOR.audit, WHITE, 0.35), seen); }
  } else if (who === 1 && act === "grains") {
    // Sand runs over it, and piles up at its feet.
    b.fill([[1, 46], [9, 43.6 - k], [24, 42.6 - 1.6 * k], [39, 43.6 - k], [47, 46]], "#d9b06a", k);
    for (let i = 0; i < 26; i++) {
      const down = mod(t * 0.75 + chance(i, 81), 1), side = i % 2 ? 1 : -1, off = chance(i, 82);
      const c: P = down < 0.4 ? [24 + (off - 0.5) * 7, -7.5 + (13.5 + off) * (down / 0.4) ** 2] : (() => { const s = (down - 0.4) / 0.6, q = on([24 + side * (3 + 17 * Math.sqrt(s)), 3.5 + 39 * s ** 1.6]); return [q[0] + side * (0.8 + 2 * off), q[1]] as P; })();
      b.oval(c, 1.15, 1.15, off > 0.5 ? "#f0cd8a" : "#d9b06a", k * ease(down / 0.06) * ease((1 - down) / 0.08));
    }
  } else if (who === 1 && act === "mix") {
    const slosh = 1.3 * sin(t * 3.4 + 1), tint = mix(PASS, COLOR.audit, 0.5 + 0.5 * sin(t * 0.8));
    const flask: P[] = [[21.4, 26], [21.4, 30.4], [15, 40.4], [16.4, 42], [31.6, 42], [33, 40.4], [26.6, 30.4], [26.6, 26]];
    b.fill(flask.map(on), WHITE, 0.25 * k); b.fill(([[18.2 - slosh * 0.3, 35.6 + slosh], [15, 40.4], [16.4, 42], [31.6, 42], [33, 40.4], [29.8 - slosh * 0.3, 35.6 - slosh]] as P[]).map(on), tint, k);
    b.line(flask.map(on), 1.4, INK, k); b.line([on([20.2, 26]), on([27.8, 26])], 1.9, INK, k);
    for (let i = 0; i < 5; i++) { const up = mod(t * 0.7 + i * 0.21, 1), x = 24 + 2.2 * sin(up * 9 + i * 2); b.oval(on([x + (i - 2) * 1.6 * (1 - ease(up * 3)), 40 - 26 * up]), 0.8 + 0.9 * up, 0.8 + 0.9 * up, mix(tint, WHITE, 0.45), k * Math.sqrt(bump(up)) * 0.9); }
  } else if (who === 1 && act === "touch") {
    const [spot, hard] = press(t);
    b.fill(([[15.8, 28.6], [32.2, 28.6], [32.2, 39], [15.8, 39]] as P[]).map(on), mix(GROUND, color, 0.1), k);
    for (const x of [19, 24, 29]) for (const y of [31.5, 36]) { const near = hard * exp(-(((x - spot[0]) / 4) ** 2) - ((y - spot[1]) / 4) ** 2); b.fill(([[x - 1.9, y - 1.6], [x + 1.9, y - 1.6], [x + 1.9, y + 1.6], [x - 1.9, y + 1.6]] as P[]).map(on), mix(mix(GROUND, color, 0.45), PASS, near), k); }
    const tip = on(spot), far = 4 * (1 - hard) + 3 * (1 - k);
    b.line([[tip[0] + 1.6 + far, tip[1] + 1.8 + far * 0.6], [tip[0] + 9.5 + far, tip[1] + 7.4 + far * 0.6]], 5.2, INK, k); // the finger
  } else if (who === 1) {
    const now = mod(t, 2.6), strong = ease(now / 0.2) * ease((1.35 - now) / 0.25);
    b.line(Array.from({ length: 15 }, (_, i) => { const x = i / 14; return on([14 + 20 * x, 34.5 + (1.2 + 3.4 * strong) * sin(x * 13 - t * 11) * sin(x * PI)]); }), 1.8, WHITE, 0.95 * k);
    for (const n of [0, 1]) {
      const out = mod(t * 1.6 + n * 0.5, 1), tint = mix(color, WHITE, 0.25), alpha = strong * k * (1 - out);
      b.line(arc([24, 27], 22 + 10 * out, -0.42, 0.42), 1.9, tint, alpha); b.line(arc([24, 27], 22 + 10 * out, PI - 0.42, PI + 0.42), 1.9, tint, alpha);
    }
    const pressed = ease((now - 1.3) / 0.3) * ease((2.2 - now) / 0.12);
    if (pressed > 0.02) { const y = on([24, 4])[1] - 2.4 - 6 * (1 - pressed); b.line([[13, y], [35, y]], 3, INK, pressed * k); }
  } else if (who === 2) {
    const part = SKETCH[act]?.map(on), c = lens(act, t), r = (part ? 7.4 : 8.6) * k;
    if (part) b.line(part, 1.3, WHITE, 0.9 * k);
    b.line([[c[0] + r * 0.72, c[1] + r * 0.72], [c[0] + r * 1.55, c[1] + r * 1.55]], 3.6, INK_2);
    b.oval(c, r, r, mix(color, WHITE, 0.5));
    if (part) for (const piece of within(part.map((p): P => [c[0] + (p[0] - c[0]) * 1.6, c[1] + (p[1] - c[1]) * 1.6]), c, r - 0.8)) b.line(piece, 2.1, GROUND, k); // the part, larger
    else for (const side of [-1, 1]) {
      const eye = on([24.25 + pose.gaze[0] * 4.2 + side * 5, 19.5 + pose.gaze[1] * 3.2]), d = [(eye[0] - c[0]) * 1.25, (eye[1] - c[1]) * 1.25], fits = clamp(1 - (hypot(d[0], d[1]) / r) ** 3, 0, 1);
      if (fits > 0.15) {
        const at: P = [c[0] + d[0] * 0.8, c[1] + d[1] * 0.8];
        b.oval(at, 3.9 * fits, 5.6 * fits * max(pose.open, 0.12), GROUND); b.oval([at[0] + 1.3 * fits, at[1] - 2.1 * fits], 1.4 * fits, 1.4 * fits, WHITE);
      }
    }
    b.line([...arc(c, r, 0, PI), ...arc(c, r, PI, TAU)], 2.2, INK); b.line(arc(c, r * 0.68, -2.6, -1.9), 1.4, WHITE, 0.9);
  } else {
    const { raised, hit } = hammer(t), give = 1 - 0.22 * ring(hit), hand: P = [34 + pose.lean * 0.3, 27], a = -0.12 - 1.5 * raised, part = SKETCH[act];
    if (part) { // what is tested, on a plate
      const at = (x: number, y: number): P => [44.5 + x * k, 45.5 - (5.8 - y) * give * k];
      b.fill([at(-5, -5.8), at(5, -5.8), at(5.8, -5), at(5.8, 5), at(5, 5.8), at(-5, 5.8), at(-5.8, 5), at(-5.8, -5)], INK_2); b.line(part.map((p) => at((p[0] - 24) * 0.52, (p[1] - 34.4) * 0.52)), 1.2, GROUND, k);
    } else block(b, [44.5, 44 - 5 * give * k], 5.6 * k, give, 0, INK_2);
    const end: P = [hand[0] + 11.5 * k * cos(a), hand[1] + 11.5 * k * sin(a)], h: P = [-sin(a) * 5 * k, cos(a) * 5 * k];
    b.line([hand, end], 2.6, mix(WARN, GROUND, 0.2));
    b.line([[end[0] - h[0], end[1] - h[1]], [end[0] + h[0] * 0.7, end[1] + h[1] * 0.7]], 5.4 * k, INK);
    if (hit >= 0 && hit < 0.22) for (let i = 0; i < 5; i++) {
      const out = hit / 0.22, way = -PI * (0.1 + 0.2 * i), ray = (d: number): P => [45 + d * cos(way), 32 + d * sin(way)];
      b.line([ray(4 + 2 * out), ray(6 + 4 * out)], 1.6, mix(color, WHITE, 0.4), 1 - out);
    }
  }
}
function extras(b: Brush, who: number, mood: Mood, pose: Pose, t: number, since: number) {
  if (pose.zzz > 0.1) for (const n of [0, 1]) {
    const up = mod(t * 0.32 + n * 0.5 + who * 0.21, 1), x = 36 + 4 * up + 1.2 * sin(up * 7), y = 9 - 9.5 * up, s = 1.6 + 0.9 * up;
    b.line([[x - s, y - s], [x + s, y - s], [x - s, y + s], [x + s, y + s]], 1.4, INK_3, pose.zzz * bump(up));
  }
  if (mood === "done" && since >= 0.3 && since < 1.7) for (let i = 0; i < 12; i++) {
    const now = since - 0.3, a = -PI * (0.12 + 0.76 * chance(i, 40)), fast = 70 + 45 * chance(i, 41), x = 24 + cos(a) * (12 + fast * now), y = 14 + sin(a) * (12 + fast * now) + 75 * now * now;
    const s = 1.5 * sin(now * 9 + i), c = 1.5 * cos(now * 9 + i);
    b.line([[x - c, y - s], [x + c, y + s]], 1.8, [tint(who), WHITE, WARN, PASS][i % 4], ease((1.4 - now) / 0.4));
  }
}
function worker(b: Brush, who: number, mood: Mood, p: Pose, t: number, since: number, acts: Act[], busy: number, color = tint(who)) {
  b.seen = p.seen;
  body(b, color, p, t); face(b, p, t); tool(b, who, acts, p, busy); extras(b, who, mood, p, t, since);
  b.seen = 1;
}

const WIDTH = 672;
const THROWS = ([[2.9, 3.6, 0, 1, 30], [5.6, 6.3, 1, 2, 30], [8.3, 9.4, 2, 0, 40, true], [11.2, 11.9, 0, 1, 30], [13.2, 13.9, 1, 2, 30], [15.7, 16.4, 2, 3, 30]] as [number, number, number, number, number, boolean?][])
  .map(([at, lands, from, to, high, bad = false]) => ({ at, lands, from, to, high, bad }));
const PASSED = 18.6;
function part(scene: Scene, i: number): [number, Mood][] {
  if (scene === "looking") return [[0, "idle"], [0.8, "seek"]];
  if (scene === "found") return [[0, "idle"], [0.75 + 0.28 * i, "done"]];
  return ([
    [[0, "idle"], [1, "work"], [2.75, "idle"], [9.5, "work"], [11.05, "idle"], [PASSED + 0.24, "done"], [23, "idle"]],
    [[0, "idle"], [3.7, "work"], [5.45, "idle"], [12, "work"], [13.05, "idle"], [PASSED + 0.16, "done"], [23.3, "idle"]],
    [[0, "idle"], [6.4, "work"], [7.4, "oops"], [8.9, "idle"], [14, "work"], [15.5, "idle"], [PASSED + 0.08, "done"], [23.6, "idle"]],
    [[0, "idle"], [16.5, "work"], [PASSED - 0.05, "done"], [23.9, "idle"]],
  ] as [number, Mood][][])[i];
}
const middle = (i: number, count: number, unit: number) => ((WIDTH / count) * (i + 0.5)) / unit;
function flight(x: (typeof THROWS)[number], t: number, unit: number): P {
  const k = clamp((t - x.at) / (x.lands - x.at), 0, 1), a = middle(x.from, STAGES.length, unit);
  return [a + (middle(x.to, STAGES.length, unit) - a) * k, 6 - x.high * bump(k)];
}
function drawTeam(b: Brush, scene: Scene, t: number, clock: number, over: number) {
  const unit = b.scale;
  const count = scene === "story" ? STAGES.length : LEARN + 1;
  for (let i = 0; i < count; i++) {
    const acts = part(scene, i), n = max(acts.findLastIndex((a) => t >= a[0]), 0), [from, mood] = acts[n];
    let p = pose(i, mood, clock, t - from);
    if (n) p = blend(pose(i, acts[n - 1][1], clock, t - acts[n - 1][0]), p, ease((t - from) / 0.3));
    const fall = clamp((t - 0.12 * i) / 0.3, 0, 1);
    p.at[1] -= 40 * (1 - fall * fall); p.seen = fall; p.tall -= 0.24 * ring(t - 0.12 * i - 0.3);
    if (scene === "story") for (const x of THROWS) {
      if (x.from === i) { p.tall -= 0.16 * bump((t - x.at + 0.24) / 0.24) - 0.18 * ring(t - x.at); p.at[1] -= 7 * bump((t - x.at) / 0.3); }
      if (x.to === i) { p.tall -= 0.24 * ring(t - x.lands); p.wobble += 1.6 * ring(t - x.lands); }
      const watching = ease((t - x.at + 0.1) / 0.15) * ease((x.lands + 0.15 - t) / 0.15);
      if (watching > 0 && mood !== "work") {
        const c = flight(x, t, unit), look = [clamp((c[0] - middle(i, count, unit)) / 30, -1.1, 1.1), clamp((c[1] - 20) / 24, -1, 0.8)];
        p.gaze = [p.gaze[0] + (look[0] - p.gaze[0]) * watching, p.gaze[1] + (look[1] - p.gaze[1]) * watching];
      }
    }
    b.from = [(middle(i, count, unit) - 24) * unit, over];
    worker(b, i, mood, p, clock, t - from, [], t - (mood === "work" || !n ? from : acts[n - 1][0]));
    if (i === LEARN) glasses(b, p, clock, ease((t - 0.12 * i) / 0.55));
  }
  b.from = [0, over];
  if (scene !== "story") return;
  for (const x of THROWS) if (t >= x.at && t < x.lands) {
    const k = (t - x.at) / (x.lands - x.at);
    for (const n of [1, 2, 3]) b.oval(flight(x, t - 0.035 * n, unit), 5 - n, 5 - n, x.bad ? FAIL : INK_3, 0.22 / n);
    block(b, flight(x, t, unit), 7.5 * (0.6 + 0.4 * Math.sqrt(bump(k))), 1, (x.bad ? -7 : 7) * k, x.bad ? FAIL : INK_2);
  }
  const shown = ease((t - PASSED) / 0.25) * ease((PASSED + 3.2 - t) / 0.4);
  if (shown > 0.01) {
    const c: P = [middle(3, STAGES.length, unit) - 1, -13 - 9 * ease((t - PASSED) / 0.5)];
    b.oval(c, 8 * shown, 8 * shown, PASS);
    b.line([[c[0] - 3.6 * shown, c[1] + 0.2], [c[0] - 0.9 * shown, c[1] + 2.9 * shown], [c[0] + 3.8 * shown, c[1] - 2.7 * shown]], 2 * shown, GROUND);
  }
}

const LONG = 100;
/** Draws `paint` on every frame for as long as the canvas is there. Without motion wanted: once. */
function play(canvas: HTMLCanvasElement, width: number, height: number, paint: (c: CanvasRenderingContext2D, t: number, still: boolean) => void) {
  const c = canvas.getContext("2d");
  if (!c) return () => {};
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches, sharp = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * sharp); canvas.height = Math.round(height * sharp);
  let next = 0, seen = true;
  const watch = new IntersectionObserver((all) => { seen = all[all.length - 1].isIntersecting; }); // out of sight nothing is painted
  watch.observe(canvas);
  const frame = () => {
    if (!still) next = requestAnimationFrame(frame);
    if (!seen) return;
    c.setTransform(sharp, 0, 0, sharp, 0, 0); c.clearRect(0, 0, width, height);
    paint(c, performance.now() / 1000, still);
  };
  frame();
  return () => { cancelAnimationFrame(next); watch.disconnect(); };
}
/** One worker. What it is and does is asked on every frame: a new mood grows out of the last, and another worker takes over with a spin. */
export function playBot(canvas: HTMLCanvasElement, size: number, ask: () => [StageName, Mood]) {
  const out = size * 0.45, start = performance.now() / 1000;
  let [name, now] = ask(), who = STAGES.indexOf(name), since = start - (isWork(now) ? 1 : LONG), was = who, old = now, before = start - LONG;
  return play(canvas, size + 2 * out, size + 2 * out, (c, t, still) => {
    const [next, mood] = ask(), one = STAGES.indexOf(next);
    if (mood !== now || one !== who) { [was, old, before, who, now, since] = [who, now, since, one, mood, t]; name = next; }
    const gone = still ? LONG : t - since, k = ease(gone / 0.3), b = new Brush(c, size / 48), p = blend(pose(was, old, t, t - before), pose(who, now, t, gone), k);
    if (was !== who && gone < 0.7) { p.turn += TAU * (1 - ease(gone / 0.55)); p.at[1] -= 13 * bump(gone / 0.6); p.tall -= 0.16 * ring(gone - 0.55); }
    b.from = [out, out];
    // The old tool goes back while the new one comes out.
    if (isWork(old) && k < 1) tool(b, was, actsOf(old), { ...p, tool: 1 - k }, t - before);
    p.tool = isWork(now) ? pose(who, now, t, gone).tool : 0;
    worker(b, who, now, p, t, gone, actsOf(now), gone, mix(tint(was), tint(who), k));
  });
}

export const WINDOW = 368, HEAD = 46, AIR = 32; // floating Learn popover width, smaller smooth bot, and room around it
/** The one you learn with. Asleep in the corner; asked, it hops up onto the floating hover chathead badge and puts its glasses on. */
export function playLearn(canvas: HTMLCanvasElement, ask: () => { open: boolean; mood: Mood; low: number; right: number; popH?: number }) {
  const start = performance.now() / 1000, FULL = 0.5, EDGE = 16;
  let { mood: now, low } = ask(), since = start - LONG, old = now, before = start - LONG, q = ask().open ? FULL : 0, over = q / FULL, last = start;
  return play(canvas, HEAD + 2 * AIR, HEAD + 2 * AIR, (c, t, still) => {
    const want = ask(), step = min(t - last, 0.05);
    last = t;
    if (want.mood !== now) { [old, before, now, since] = [now, since, want.mood, t]; }
    q = still ? (want.open ? FULL : 0) : clamp(q + (want.open ? step : -step), 0, FULL);
    over = still ? +want.open : clamp(over + (want.open ? step : -step) / 0.62, 0, 1);
    low = still ? want.low : low + (want.low - low) * min(step * 9, 1);
    const gone = still ? LONG : t - since, p = blend(pose(LEARN, old, t, t - before), pose(LEARN, now, t, gone), ease(gone / 0.3)), b = new Brush(c, HEAD / 48);
    // On the way it leans and hops gracefully onto the floating chathead badge.
    const go = ease(over), high = canvas.parentElement?.clientHeight ?? 680, popH = min(want.popH ?? 460, max(240, high - 32)), spot = (corner: number, head: number) => corner * (1 - go) + head * go;
    p.lean += (want.open ? -8 : 8) * bump(over); p.tall += 0.14 * bump(over) - 0.12 * bump((over - 0.8) / 0.2);
    canvas.style.transform = `translate(${-spot(want.right + EDGE, want.right + EDGE + WINDOW - 12 - HEAD)}px, ${-spot(low, EDGE + popH - 10 - HEAD) - 10 * bump(over)}px)`;
    b.from = [AIR, AIR];
    body(b, CHALK, p, t); face(b, p, t); glasses(b, p, t, q / FULL); extras(b, LEARN, now, p, t, gone);
  });
}
/** The whole team in a scene, from its beginning. */
export function playTeam(canvas: HTMLCanvasElement, scene: Scene, size: number) {
  const start = performance.now() / 1000;
  return play(canvas, WIDTH, size * 2.3, (c, t, still) => drawTeam(new Brush(c, size / 48), scene, still ? LONG : t - start, t, size));
}
