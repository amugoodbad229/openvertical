/** Where every part goes when a model is taken apart. Coordinates are those of the model, y up. */
export type Spot = [number, number, number];
export interface Unit {
  key: string;
  /** What it is called where it lies, such as "C1 10uF". */
  label: string;
  /** Equal ones lie side by side under one name. */
  same: string;
  min: Spot;
  max: Spot;
}
/** `turn` holds the columns of a rotation about the part's own middle, `at` where that middle ends up. */
export interface Pose { at: Spot; turn: [Spot, Spot, Spot] }
export type Way = "together" | "apart" | "flat";

const size = (u: Unit): Spot => [u.max[0] - u.min[0], u.max[1] - u.min[1], u.max[2] - u.min[2]];
export const middle = (u: Unit): Spot => [(u.min[0] + u.max[0]) / 2, (u.min[1] + u.max[1]) / 2, (u.min[2] + u.max[2]) / 2];
const STILL: Pose["turn"] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];

export const together = (units: Unit[]): Pose[] => units.map((u) => ({ at: middle(u), turn: STILL }));

/** Lift everything off in the order it comes apart. The largest part stays; what lies under it goes down. */
export function apart(units: Unit[]): Pose[] {
  if (!units.length) return [];
  const area = (u: Unit) => size(u)[0] * size(u)[2];
  const most = Math.max(...units.map(area));
  const low = units.map((u) => u.min[1]), high = units.map((u) => u.max[1]);
  const across = Math.max(...units.map((u) => Math.max(size(u)[0], size(u)[2]))), tall = Math.max(...high) - Math.min(...low);
  const gap = Math.max(across * 0.12, tall * 0.18), near = tall * 0.02;
  const wide = units.map((u) => area(u) > most * 0.35);
  // A wide part takes its place from its underside, a small one from its top: a screw belongs above the lid it goes through.
  const order = units.map((_, i) => i).sort((a, b) => (wide[a] ? low[a] : high[a]) - (wide[b] ? low[b] : high[b]) || (wide[a] ? -1 : 1));
  const base = order.find((i) => wide[i]) ?? order[0];
  const shift = units.map(() => 0);
  const over = (a: number, b: number) => [0, 2].every((k) => units[a].min[k] < units[b].max[k] && units[b].min[k] < units[a].max[k]);
  const done = [base];
  const below = units.map((_, i) => i).filter((i) => i !== base && high[i] <= low[base] + near).sort((a, b) => high[b] - high[a]);
  for (const i of below) {
    shift[i] = Math.min(0, ...done.filter((d) => d === base || over(i, d)).map((d) => low[d] + shift[d] - gap - high[i]));
    done.push(i);
  }
  for (const i of order) {
    if (done.includes(i)) continue;
    // Equal parts at one height, such as the screws of a lid, rise together.
    const alike = order.filter((j) => !done.includes(j) && units[j].same === units[i].same && Math.abs(low[j] - low[i]) < near);
    const rise = Math.max(0, ...alike.flatMap((j) => done.filter((d) => !below.includes(d) && (d === base || over(j, d))).map((d) => high[d] + shift[d] + gap - low[j])));
    for (const j of alike) { shift[j] = rise; done.push(j); }
  }
  return units.map((u, i) => { const [x, y, z] = middle(u); return { at: [x, y + shift[i], z], turn: STILL }; });
}

/** Lay every part on a table: thin side up, square to the edges, equal ones together. `wide` is the shape of the picture. */
export function flat(units: Unit[], wide = 1.5): Pose[] {
  const lying = units.map((u, i) => {
    const s = size(u), up = s.indexOf(Math.min(...s));
    // What lies already stays as it was designed, so its writing can be read. The rest is turned thin side up, longest side upright.
    let turn: Pose["turn"] = up === 0 ? [[0, 1, 0], [-1, 0, 0], [0, 0, 1]] : up === 2 ? [[1, 0, 0], [0, 0, -1], [0, 1, 0]] : STILL;
    let [w, h, d] = up === 0 ? [s[1], s[0], s[2]] : up === 2 ? [s[0], s[2], s[1]] : s;
    if (up !== 1 && w > d * 1.02) { turn = turn.map(([x, y, z]) => [z, y, -x + 0]) as Pose["turn"]; [w, d] = [d, w]; }
    return { i, w, h, d, turn };
  });
  const across = Math.sqrt(lying.reduce((sum, l) => sum + l.w * l.d, 0));
  const gap = across * 0.07;
  const groups = new Map<string, typeof lying>();
  for (const l of lying) groups.set(units[l.i].same, [...(groups.get(units[l.i].same) ?? []), l]);
  // A group is a small block of its own, as square as it gets.
  const blocks = [...groups.values()].map((parts) => {
    const w = Math.max(...parts.map((p) => p.w)), d = Math.max(...parts.map((p) => p.d)), between = gap * 0.4;
    const columns = Math.max(1, Math.min(parts.length, Math.round(Math.sqrt((parts.length * d) / w))));
    const rows = Math.ceil(parts.length / columns);
    return { parts, w, d, between, columns, wide: columns * w + (columns - 1) * between, deep: rows * d + (rows - 1) * between };
  }).sort((a, b) => b.deep - a.deep || b.wide - a.wide);
  // Room for the name below a narrow group, so that neighbours do not write over each other. Letters are about a hundredth of the picture wide.
  const table = Math.sqrt(blocks.reduce((sum, b) => sum + (b.wide + gap) * (b.deep + gap), 0) * wide);
  for (const b of blocks) b.wide = Math.max(b.wide, (Math.min(18, units[b.parts[0].i].label.length) + (b.parts.length > 1 ? 3 : 0)) * table * 0.0135 - gap);
  const total = blocks.reduce((sum, b) => sum + (b.wide + gap) * (b.deep + gap), 0);
  const line = Math.max(blocks[0]?.wide ?? 0, Math.sqrt(total * wide) * 1.05);
  // Rows of columns: under a short block goes the next one that still fits the depth of the row.
  const rows: { deep: number; wide: number; columns: { wide: number; deep: number; blocks: typeof blocks }[] }[] = [];
  const left = [...blocks];
  while (left.length) {
    const row = { deep: left[0].deep, wide: -gap, columns: [] as (typeof rows)[number]["columns"] };
    for (let n = 0; n < left.length;) {
      if (row.columns.length && row.wide + gap + left[n].wide > line) { n += 1; continue; }
      const [first] = left.splice(n, 1);
      const column = { wide: first.wide, deep: first.deep, blocks: [first] };
      for (let m = n; m < left.length;) {
        if (column.deep + gap + left[m].deep <= row.deep * 1.001 && left[m].wide <= column.wide * 1.25 + gap && row.wide + gap + Math.max(column.wide, left[m].wide) <= line) {
          const [next] = left.splice(m, 1);
          column.deep += gap + next.deep; column.wide = Math.max(column.wide, next.wide); column.blocks.push(next);
        } else m += 1;
      }
      row.columns.push(column); row.wide += gap + column.wide;
    }
    rows.push(row);
  }
  const out: Pose[] = new Array(units.length);
  const deep = rows.reduce((sum, r) => sum + r.deep + gap, -gap);
  let z = -deep / 2;
  for (const row of rows) {
    let x = -row.wide / 2;
    for (const column of row.columns) {
      let top = z + (row.deep - column.deep) / 2;
      for (const block of column.blocks) {
        const inner = block.columns * (block.w + block.between) - block.between;
        block.parts.forEach((p, n) => {
          const c = n % block.columns, r = Math.floor(n / block.columns);
          out[p.i] = { at: [x + (column.wide - inner) / 2 + c * (block.w + block.between) + block.w / 2, p.h / 2, top + r * (block.d + block.between) + block.d / 2], turn: p.turn };
        });
        top += block.deep + gap;
      }
      x += column.wide + gap;
    }
    z += row.deep + gap;
  }
  return out;
}

/** The box around a part in its new place. */
export function placed(u: Unit, pose: Pose): { min: Spot; max: Spot } {
  const s = size(u), half = [0, 1, 2].map((r) => (Math.abs(pose.turn[0][r]) * s[0] + Math.abs(pose.turn[1][r]) * s[1] + Math.abs(pose.turn[2][r]) * s[2]) / 2);
  return { min: pose.at.map((v, i) => v - half[i]) as Spot, max: pose.at.map((v, i) => v + half[i]) as Spot };
}
