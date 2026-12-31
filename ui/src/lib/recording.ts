/** What a film tells besides its shapes: values, pictures and words, each at its own moments, on one time line. */
export interface Signal { name: string; limit?: string; unit?: string; /** The stream it is one value of. */ of?: string; times?: number[]; values: (number | null)[] }
export interface Shots { name: string; times: number[]; files: string[] }
export interface Log { name: string; times: number[]; levels: string[]; texts: string[] }
export interface Told {
  length: number; times: number[]; signals: Signal[]; images: Shots[]; logs: Log[]; parts: string[];
  /** Has the way it was meant to go beside the way it went. */ ghost: boolean; hidden: string[]; missing: string[]; facts: Record<string, string | number | boolean>;
  /** Counted in steps instead of seconds, such as a training run. */ steps?: { name: string; rate: number; first: number };
}

/** The part of a GLB that is words and numbers. Throws when it is not one. */
export function told(bytes: ArrayBuffer): Told {
  const head = new DataView(bytes);
  if (head.getUint32(0, true) !== 0x46546c67) throw new Error("Not a GLB");
  const doc = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, 20, head.getUint32(12, true))));
  const film = doc.animations?.[0], extra = film?.extras ?? {}, times: number[] = extra.times ?? [];
  const parts: string[] = (doc.nodes ?? []).filter((n: { mesh?: number }) => n.mesh !== undefined).map((n: { name?: string }, i: number) => n.name || `Part ${i + 1}`);
  const signals: Signal[] = (extra.signals ?? []).map((s: Signal) => ({ ...s, times: s.times ?? times, unit: s.unit ?? /\(([^)]+)\)$/.exec(s.name)?.[1] }));
  return {
    length: Math.max(1e-3, ...(film?.samplers ?? []).map((s: { input: number }) => doc.accessors[s.input].max?.[0] ?? 0)),
    times, signals: signals.filter((s) => s.values.length > 0 && s.values.length === s.times!.length), images: extra.images ?? [], logs: extra.logs ?? [],
    parts: [...new Set(parts)].filter((n) => !n.startsWith("Reference ")), ghost: parts.some((n) => n.startsWith("Reference ")), hidden: extra.hidden ?? [], missing: extra.missing ?? [], facts: extra.facts ?? {}, steps: extra.steps,
  };
}

/** The last of rising `times` that has passed at `t`, -1 before the first. */
export function latest(times: number[], t: number) {
  let low = 0, high = times.length;
  while (low < high) { const mid = (low + high) >> 1; if (times[mid] <= t + 1e-6) low = mid + 1; else high = mid; }
  return low - 1;
}

export const last = (path: string) => path.slice(path.lastIndexOf("/") + 1);
export const LINES = 5;
/** Values that belong in one plot: those of one stream, or the same quantity in several places. Never two units on one axis. */
export function plots(signals: Signal[]) {
  const groups = new Map<string, Signal[]>();
  for (const s of signals) {
    const key = `${s.of ?? last(s.name)}|${s.unit ?? ""}`;
    groups.set(key, [...(groups.get(key) ?? []), s]);
  }
  return [...groups].flatMap(([key, all]) => Array.from({ length: Math.ceil(all.length / LINES) }, (_, i) => {
    const some = all.slice(i * LINES, (i + 1) * LINES), name = key.slice(0, key.lastIndexOf("|")), one = some.length === 1 && !some[0].of;
    return { key: `${key}${i}`, title: (one ? some[0].name : name) + (all.length > LINES ? ` ${i + 1}` : ""), unit: some[0].unit ?? "", signals: some };
  }));
}
/** What tells the lines of one plot apart: the part of their names that differs. */
export function short(s: Signal, all: Signal[]) {
  if (s.of) return s.name.slice(s.of.length + 1);
  if (all.length < 2) return last(s.name);
  const words = all.map((a) => a.name.split("/")), own = s.name.split("/");
  const parts = own.filter((w, i) => words.some((o) => o[i] !== w));
  return parts.join("/") || s.name;
}

const TOPICS: [string, RegExp][] = [["Rewards", /(^|[^a-z])(reward|return|score)/], ["Policy", /(^|[^a-z])(policy|action|entropy|noise)|(^|_)(std|kl)(_|$)/], ["Learning", /(^|[^a-z])(loss|value_?f|learning|gradient|train)/]];
// A word starts where a capital does: "strain" is not about training, "criticTrain" is.
const about = (word: string) => TOPICS.find(([, is]) => is.test(word.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase()))?.[0];
/** What a value is about, for the list beside the plots: what a training run is judged by first, anything else by where it was measured. */
export function topic(name: string) {
  const words = name.replace(/\s+\([^)]*\)$/, "").split("/"), first = words[0].replace(/_/g, " ");
  return about(words[0]) ?? about(words.at(-1)!) ?? first[0].toUpperCase() + first.slice(1);
}
export function topics(signals: Signal[]) {
  const found = new Map<string, Signal[]>(TOPICS.map(([title]) => [title, []]));
  for (const s of signals) found.set(topic(s.name), [...(found.get(topic(s.name)) ?? []), s]);
  return [...found].filter(([, all]) => all.length).map(([title, all]) => ({ title, signals: all }));
}
/** Tells how high the controls under a view are, for what has to stay off them. */
export const DOCK = "ov-dock";
export interface Mark { at: number; text: string }
/** The checkpoints of a run, from the text stream that is called that. */
export const checkpoints = (logs: Log[]): Mark[] => logs.filter((l) => /^checkpoints?$/i.test(last(l.name))).flatMap((l) => l.times.map((at, i) => ({ at, text: l.texts[i].split("\n")[0] }))).sort((a, b) => a.at - b.at);

export type Kind = "part" | "signal" | "image" | "log";
export interface Branch { path: string; label: string; kinds: Kind[]; leaves: string[]; children: Branch[] }
/** The streams by their paths. A way with a single thing in it is one line. */
export function tree(all: { path: string; kind: Kind }[]): Branch[] {
  const root: Branch = { path: "", label: "", kinds: [], leaves: [], children: [] };
  for (const { path, kind } of all) {
    let at = root;
    for (const word of path.split("/")) {
      const way = at.path ? `${at.path}/${word}` : word;
      let next = at.children.find((c) => c.path === way);
      if (!next) at.children.push(next = { path: way, label: word, kinds: [], leaves: [], children: [] });
      at = next;
    }
    if (!at.kinds.includes(kind)) at.kinds.push(kind);
  }
  const close = (b: Branch): Branch => {
    let own = { ...b, children: b.children.map(close) };
    if (!own.kinds.length && own.children.length === 1) own = { ...own.children[0], label: `${b.label}/${own.children[0].label}` };
    own.leaves = [...(own.kinds.length ? [own.path] : []), ...own.children.flatMap((c) => c.leaves)];
    return own;
  };
  return root.children.map(close);
}

/** The numbers in a limit such as "<= 5" or "between 2 and 4". Words alone give none. */
export const limits = (text: string) => (/^\s*(<=|>=|<|>|≤|≥|between)/i.test(text) ? (text.match(/-?\d+(\.\d+)?(e-?\d+)?/gi) ?? []).map(Number) : []);
/** What says how each checkpoint did: measured at the checkpoints and nowhere else, first of all what has to keep a limit, then a reward. */
export function scored(flags: Mark[], signals: Signal[]) {
  const worth = (s: Signal) => (s.limit ? 2 : 0) + (topic(s.name) === "Rewards" ? 1 : 0);
  // The newest checkpoint can be there before its value.
  const fits = (s: Signal) => !!s.times && s.times.length > 1 && s.times.length >= flags.length - 1 && s.times.every((t) => flags.some((f) => Math.abs(f.at - t) < 1e-4));
  return signals.filter((s) => worth(s) && fits(s)).reduce<Signal | undefined>((best, s) => (best && worth(best) >= worth(s) ? best : s), undefined);
}
/** Whether a value keeps a limit. Words that name no number keep nothing from passing. */
export function keeps(value: number, limit = "") {
  const [a, b] = limits(limit);
  if (a === undefined) return true;
  if (b !== undefined) return value >= Math.min(a, b) && value <= Math.max(a, b);
  return /^\s*[>≥]/.test(limit) ? value >= a : value <= a;
}

/** A signal in numbers, with the first moment it left its limit. */
export function summary(s: Signal) {
  const times = s.times!;
  let low = Infinity, high = -Infinity, lowAt = 0, highAt = 0, sum = 0, count = 0, out = 0, first: number | null = null;
  s.values.forEach((v, i) => {
    if (v === null) return;
    if (v < low) { low = v; lowAt = times[i]; }
    if (v > high) { high = v; highAt = times[i]; }
    sum += v; count += 1;
    if (!keeps(v, s.limit)) { out += 1; first ??= times[i]; }
  });
  return { low, high, lowAt, highAt, mean: sum / count, count, out, first };
}
