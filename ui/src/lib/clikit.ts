/**
 * OpenVertical x cli-kit animations (web mirror of desktop/src/clikit.rs).
 * Inspired by Ben Gordon's (@benjix) MIT-licensed cli-kit, rendered on crisp DPR-aware canvases
 * so every 44x8 physics dot-matrix toy and cli-kit progress bar runs at 60 fps in every browser.
 */

export type ToyKind =
  | "grains" | "vortex" | "gpuwave" | "eddies" | "gpustress" | "magfield" | "shock" | "spectral" | "beam"
  | "cadcube" | "caliper" | "mesh" | "circuit" | "touchpad" | "cradle" | "walker" | "raytrace";

export type BarStyle =
  | "water" | "bricks" | "snake" | "train" | "domino" | "zip" | "lights"
  | "fuse" | "pacman" | "pong" | "decode" | "disco" | "battery" | "popcorn";

export interface ToolTheme {
  toy: ToyKind;
  bar: BarStyle;
  tag: string;
  accent: string;
}

const THEMES: Record<string, ToolTheme> = {
  string: { toy: "grains", bar: "popcorn", tag: "MPM grains & liquid", accent: "#f28e48" },
  openfoam: { toy: "vortex", bar: "water", tag: "CFD wake & heat", accent: "#6aa4ff" },
  foamwin: { toy: "gpuwave", bar: "disco", tag: "CUDA AMG GPU RANS", accent: "#4ade80" },
  ovair: { toy: "eddies", bar: "snake", tag: "Vulkan/Metal D3Q27 LBM", accent: "#e08456" },
  ovfem: { toy: "gpustress", bar: "decode", tag: "GPU FEA & 3D thermal", accent: "#3dd9a4" },
  ovem: { toy: "magfield", bar: "lights", tag: "Wires, coils and waves", accent: "#6aa4ff" },
  ngsolve: { toy: "magfield", bar: "lights", tag: "Magnets, iron and pull", accent: "#6aa4ff" },
  su2: { toy: "shock", bar: "fuse", tag: "Mach shocks & wings", accent: "#f5b841" },
  pyfr: { toy: "spectral", bar: "disco", tag: "High-order GPU flux", accent: "#b68cff" },
  calculix: { toy: "beam", bar: "bricks", tag: "Nonlinear FEA stress", accent: "#e08456" },
  agentcad: { toy: "cadcube", bar: "zip", tag: "Parametric B-rep", accent: "#6aa4ff" },
  runout: { toy: "caliper", bar: "pong", tag: "Swept clearance check", accent: "#4ade80" },
  mechanics: { toy: "mesh", bar: "decode", tag: "GD&T & mesh GCI", accent: "#3dd9a4" },
  kelvin: { toy: "circuit", bar: "lights", tag: "Schematic, PCB & DRC", accent: "#f5b841" },
  opentac: { toy: "touchpad", bar: "domino", tag: "Elastomer force field", accent: "#b68cff" },
  solvers: { toy: "cradle", bar: "battery", tag: "Multi-physics core", accent: "#6aa4ff" },
  motion: { toy: "walker", bar: "train", tag: "Physics robot gait", accent: "#f28e48" },
  bob: { toy: "raytrace", bar: "disco", tag: "GPU path-traced CAD & PCB", accent: "#f5b841" },
};

export function themeFor(id: string): ToolTheme {
  return THEMES[id] ?? { toy: "cradle", bar: "pacman", tag: "Engineering tool", accent: "#e08456" };
}

const COLS = 44, ROWS = 8, TAU = Math.PI * 2;
const hash01 = (a: number, b: number) => { const s = Math.sin(a * 127.1 + b * 311.7) * 43758.5453; return s - Math.floor(s); };

class Strip {
  cells = new Uint8Array(COLS * ROWS);
  set(x: number, y: number, dot: number) {
    const ix = Math.floor(x + 0.5), iy = Math.floor(y + 0.5);
    if (ix >= 0 && ix < COLS && iy >= 0 && iy < ROWS) {
      const idx = iy * COLS + ix;
      if (dot >= this.cells[idx]) this.cells[idx] = dot;
    }
  }
  line(x0: number, y0: number, x1: number, y1: number, dot: number) {
    const steps = Math.max(1, Math.ceil(Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0))));
    for (let i = 0; i <= steps; i++) this.set(x0 + ((x1 - x0) * i) / steps, y0 + ((y1 - y0) * i) / steps, dot);
  }
  disc(cx: number, cy: number, r: number, dot: number) {
    for (let y = Math.floor(cy - r); y <= Math.ceil(cy + r); y++) {
      for (let x = Math.floor(cx - r); x <= Math.ceil(cx + r); x++) {
        if ((x - cx) ** 2 + (y - cy) ** 2 <= r * r + 0.25) this.set(x, y, dot);
      }
    }
  }
}

function drawToy(s: Strip, toy: ToyKind, t: number) {
  const DIM = 1, BRIGHT = 2, ACCENT = 3, HOT = 4;
  switch (toy) {
    case "grains":
      for (let x = 0; x < COLS; x++) {
        const h = Math.round(5.9 + 0.9 * Math.sin(x * 0.28 - t * 4.2) + 0.45 * Math.cos(x * 0.55 + t * 2.6));
        for (let y = Math.max(0, Math.min(7, h)); y < 8; y++) s.set(x, y, y === h ? ACCENT : DIM);
      }
      for (let i = 0; i < 14; i++) {
        const ph = (t * (0.85 + 0.08 * (i % 4)) + hash01(i, 3)) % 1;
        s.set(4 + hash01(i, 7) * 34 + (ph - 0.5) * 9, 5.6 - 5.2 * (4 * ph * (1 - ph)), ph < 0.5 ? BRIGHT : HOT);
      }
      break;
    case "vortex":
      s.disc(8, 3.5, 1.9, BRIGHT);
      for (let x = 11; x < COLS; x++) {
        const dx = x - 11, y = 3.5 + Math.min(dx * 0.14, 2.6) * Math.sin(dx * 0.48 - t * 6.5);
        s.set(x, y, ACCENT); s.set(x, Math.max(0, Math.min(7, 7 - y)), DIM);
      }
      for (let k = 0; k < 4; k++) {
        const cx = 12 + ((t * 11 + k * 8.5) % 33), sg = k % 2 ? -1 : 1, cy = 3.5 + sg * 1.7 * (1 - (cx - 12) / 55), a = t * 8 * sg + k;
        s.set(cx, cy, HOT); s.set(cx + Math.cos(a) * 1.3, cy + Math.sin(a) * 1.1, BRIGHT);
      }
      break;
    case "gpuwave": {
      const front = ((t * 16) % (COLS + 12)) - 6;
      for (let x = 0; x < COLS; x++) for (let r = 0; r < 4; r++) {
        const d = Math.abs(x - front), y = 0.7 + r * 2 + 0.55 * Math.sin(x * 0.35 - t * 5 + r * 0.8);
        if (d < 1.8) s.set(x, y, HOT); else if (d < 5) s.set(x, y, ACCENT); else if ((x + r) % 3 === 0) s.set(x, y, DIM);
      }
      s.line(13, 5, 21, 5, BRIGHT); s.line(14, 3, 19, 3, BRIGHT); s.line(13, 5, 14, 3, BRIGHT); s.line(19, 3, 21, 4, BRIGHT);
      break;
    }
    case "eddies":
      for (let y = 2; y <= 5; y++) for (let x = 7; x <= 10; x++) s.set(x, y, BRIGHT);
      for (let k = 0; k < 6; k++) {
        const age = (t * 1.4 + k * 0.17) % 1, cx = 12 + age * 31, sg = k % 2 ? -1 : 1;
        const cy = 3.5 + sg * (0.8 + 1.8 * age) * Math.max(0.4, Math.abs(Math.cos(age * 4.5 - t * 3)));
        const r = 1 + 1.3 * age;
        for (let i = 0; i < 6; i++) s.set(cx + r * Math.cos((i * TAU) / 6 + t * 7 * sg), cy + r * 0.75 * Math.sin((i * TAU) / 6 + t * 7 * sg), age < 0.45 ? ACCENT : DIM);
        s.set(cx, cy, HOT);
      }
      break;
    case "gpustress": {
      const bend = 1.6 * Math.sin(t * 3.8), front = 4 + ((t * 14) % 36);
      for (let x = 4; x < 40; x++) {
        const u = (x - 4) / 35, dy = bend * u * u, d = Math.abs(x - front);
        s.set(x, Math.max(0, Math.min(7, 2 + dy)), d < 2.2 ? HOT : x < front ? ACCENT : BRIGHT);
        s.set(x, Math.max(0, Math.min(7, 5 + dy)), x % 3 === 0 ? BRIGHT : DIM);
        if ((x - 4) % 5 === 0) s.line(x, Math.max(0, Math.min(7, 2 + dy)), x, Math.max(0, Math.min(7, 5 + dy)), DIM);
      }
      for (let y = 1; y <= 6; y++) s.set(3, y, BRIGHT);
      break;
    }
    case "magfield":
      for (let turn = 0; turn < 5; turn++) {
        const cx = 17 + turn * 2.5;
        s.line(cx, 2, cx, 5, BRIGHT); s.set(cx, 2, HOT); s.set(cx, 5, ACCENT);
      }
      for (let li = 0; li < 2; li++) {
        const rx = 9 + li * 6, ry = 2.2 + li * 1.1;
        for (let k = 0; k < 16; k++) {
          const ang = (k * TAU) / 16 + t * 2.8 * (li === 0 ? 1 : -1);
          const hot = (((k - t * 9) % 8) + 8) % 8 < 1.8;
          s.set(22 + rx * Math.cos(ang), 3.5 + ry * Math.sin(ang), hot ? HOT : li === 0 ? ACCENT : DIM);
        }
      }
      break;
    case "shock": {
      const cone = 0.24 + 0.03 * Math.sin(t * 5);
      for (let d = 0; d < 28; d++) {
        const dot = d < 3 ? HOT : ((d - t * 18) % 7 + 7) % 7 < 2.2 ? BRIGHT : ACCENT;
        s.set(13 + d, 3.5 - d * cone, dot); s.set(13 + d, 3.5 + d * cone, dot);
      }
      s.line(14, 3.5, 21, 2, BRIGHT); s.line(14, 3.5, 21, 5, BRIGHT); s.line(21, 2, 28, 3.5, BRIGHT); s.line(21, 5, 28, 3.5, BRIGHT);
      break;
    }
    case "spectral":
      for (let i = 0; i < 140; i++) {
        const u = i / 139, x = 1.5 + u * 40.5 + 2.3 * Math.sin(TAU * (u * 2.4 - t * 1.1)) * Math.sin(Math.PI * u);
        s.set(x, 3.5 + 3.1 * Math.sin(TAU * 8.5 * u), Math.cos(TAU * (u * 2.4 - t * 1.1)) > 0.45 ? ACCENT : BRIGHT);
      }
      break;
    case "beam": {
      for (let y = 0; y < ROWS; y++) { s.set(3, y, DIM); s.set(4, y, BRIGHT); }
      const amp = 2.6 * Math.sin(t * 4.6);
      for (let x = 5; x < 39; x++) {
        const u = (x - 5) / 33, y = 3.5 + amp * (1.5 * u * u - 0.5 * u * u * u);
        s.set(x, y, u < 0.22 && Math.abs(amp) > 1.2 ? HOT : u > 0.75 ? ACCENT : BRIGHT);
      }
      break;
    }
    case "cadcube": {
      const ay = t * 1.5, ax = 0.52 + 0.22 * Math.sin(t * 0.9), sy = Math.sin(ay), cy = Math.cos(ay), sx = Math.sin(ax), cx = Math.cos(ax);
      const pts = [[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],[-1,-1,1],[1,-1,1],[1,1,1],[-1,1,1]].map(([x,y,z]) => {
        const rx = x * cy - z * sy, rz = x * sy + z * cy, ry = y * cx - rz * sx, rz2 = y * sx + rz * cx;
        return [21.5 + rx * 6.2, 3.5 + ry * 2.4, rz2];
      });
      for (const [a, b] of [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]]) {
        s.line(pts[a][0], pts[a][1], pts[b][0], pts[b][1], pts[a][2] + pts[b][2] > 0 ? BRIGHT : DIM);
      }
      break;
    }
    case "caliper": {
      const wl = 8 + 3 * Math.abs(Math.sin(t * 1.4)), wr = 35 - 3 * Math.abs(Math.sin(t * 1.4));
      for (let y = 0; y < ROWS; y++) { s.set(wl, y, BRIGHT); s.set(wr, y, BRIGHT); }
      const span = Math.max(2, wr - wl - 3), q = (t * 18) % (2 * span), bx = wl + 1.5 + (q < span ? q : 2 * span - q);
      s.line(wl + 1, 3.5, wr - 1, 3.5, DIM); s.disc(bx, 3.5 + 2.2 * Math.sin(t * 5.2), 1, ACCENT); s.set(bx, 3.5 + 2.2 * Math.sin(t * 5.2), HOT);
      break;
    }
    case "mesh": {
      const step = [8, 4, 2][Math.floor((t * 0.9) % 3)];
      for (let x = 2; x < 42; x += step) s.line(x, 0, x, 7, DIM);
      const fx = 8 + 24 * (0.5 + 0.5 * Math.sin(t * 1.8));
      s.line(fx - 5, 1, fx + 5, 1, ACCENT); s.line(fx - 5, 6, fx + 5, 6, ACCENT); s.line(fx - 5, 1, fx - 5, 6, ACCENT); s.line(fx + 5, 1, fx + 5, 6, ACCENT);
      break;
    }
    case "circuit":
      for (const [y, off] of [[1, 0], [3, 1.3], [6, 2.7]]) {
        s.line(2, y, 41, y, DIM);
        const px = 2 + ((t * 20 + off * 9) % 40);
        s.set(px, y, HOT); s.set(px - 1, y, ACCENT); s.set(px - 2, y, ACCENT);
      }
      break;
    case "touchpad": {
      const pr = 0.5 + 0.5 * Math.sin(t * 3.4), cx = 21.5 + 7 * Math.sin(t * 0.9), dep = 3.2 * pr;
      for (let x = 1; x < 43; x++) {
        const dx = x - cx, y = 3 + dep * Math.exp(-(dx * dx) / 36);
        s.set(x, y, Math.abs(dx) < 4.5 && pr > 0.55 ? HOT : Math.abs(dx) < 9 ? ACCENT : BRIGHT); s.set(x, 7, DIM);
      }
      s.disc(cx, Math.min(4.2, 1 + dep * 0.55), 1.1, BRIGHT);
      break;
    }
    case "cradle": {
      const th = 0.72 * Math.sin((t * TAU) / 1.35);
      s.line(9, 0, 34, 0, DIM);
      [13.5, 17.5, 21.5, 25.5, 29.5].forEach((x, i) => {
        const a = (i === 0 && th < 0) || (i === 4 && th > 0) ? th : 0, bx = x + 5.6 * Math.sin(a), by = 5.6 * Math.cos(a);
        s.line(x, 1, bx, Math.max(1, by - 1.5), DIM); s.disc(bx, by, 1.35, Math.abs(a) > 0.12 ? ACCENT : BRIGHT);
      });
      break;
    }
    case "walker": {
      s.line(0, 7, 43, 7, DIM);
      const x = 4 + ((t * 10) % 36), st = Math.sin(t * 8.5), bob = 0.45 * Math.abs(st);
      s.set(x, 1 - bob, HOT); s.line(x, 2 - bob, x, 4.4 - bob, BRIGHT);
      s.line(x, 2.5 - bob, x + 2.2 * st, 4 - bob, ACCENT); s.line(x, 4.4 - bob, x + 2.4 * st, 6.7, BRIGHT); s.line(x, 4.4 - bob, x - 2.4 * st, 6.7, ACCENT);
      break;
    }
    case "raytrace": {
      s.line(2, 7, 41, 7, DIM); s.line(12, 0, 31, 0, BRIGHT); s.disc(4, 2, 1.3, HOT);
      const cx = 21.5, cy = 3.7, w = 4.6 + Math.cos(t * 1.6), mx = cx + 2.4 * Math.sin(t * 1.6);
      for (const [[x0, y0], [x1, y1]] of [[[cx, cy - 2.4], [cx - w, cy]], [[cx, cy - 2.4], [cx + w, cy]], [[cx, cy + 2.4], [cx - w, cy]], [[cx, cy + 2.4], [cx + w, cy]], [[cx - w, cy], [cx + w, cy]], [[cx, cy - 2.4], [mx, cy]], [[cx, cy + 2.4], [mx, cy]]]) s.line(x0, y0, x1, y1, BRIGHT);
      s.set(mx, cy - 0.8, HOT);
      for (let k = 0; k < 3; k++) {
        const ph = (t * 1.7 + k * 0.33) % 1, hy = cy - 1.5 + k * 1.5, hx = cx - w + 0.5;
        s.line(5, 2, hx, hy, DIM); s.set(5 + (hx - 5) * Math.min(1, ph * 2), 2 + (hy - 2) * Math.min(1, ph * 2), ACCENT);
        const [tx, ty] = k === 0 ? [40, 1] : k === 1 ? [41, 3.8] : [39, 6.4], b = (ph + 0.65) % 1;
        s.line(cx + w, hy, tx, ty, DIM); s.set(cx + w + (tx - cx - w) * b, hy + (ty - hy) * b, HOT); s.set(tx, ty, BRIGHT);
      }
      break;
    }
  }
}

export function playToy(canvas: HTMLCanvasElement, id: string, active: boolean) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return () => {};
  const theme = themeFor(id), dpr = window.devicePixelRatio || 1, w = 264, h = 46;
  canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  let raf = 0;
  const loop = () => {
    raf = requestAnimationFrame(loop);
    const t = performance.now() / 1000, strip = new Strip();
    drawToy(strip, theme.toy, t);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    const dx = w / COLS, dy = h / ROWS, rOn = Math.min(dx, dy) * 0.36, rOff = rOn * 0.55;
    const accent = active ? "#e08456" : theme.accent;
    for (let row = 0; row < ROWS; row++) for (let col = 0; col < COLS; col++) {
      const v = strip.cells[row * COLS + col], cx = (col + 0.5) * dx, cy = (row + 0.5) * dy;
      ctx.beginPath();
      ctx.arc(cx, cy, v === 0 ? rOff : v === 4 ? rOn * 1.15 : rOn, 0, TAU);
      ctx.fillStyle = v === 0 ? "rgba(255,255,255,0.08)" : v === 1 ? "rgba(180,180,190,0.55)" : v === 2 ? "#f4f4f6" : v === 3 ? accent : active ? "#f5b841" : "#86efac";
      ctx.fill();
    }
  };
  loop();
  return () => cancelAnimationFrame(raf);
}

export function playBar(canvas: HTMLCanvasElement, id: string, state: string, part: number | null) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return () => {};
  const theme = themeFor(id), dpr = window.devicePixelRatio || 1, w = 200, h = 12;
  canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  let raf = 0;
  const loop = () => {
    raf = requestAnimationFrame(loop);
    const t = performance.now() / 1000, cells = 28, cw = w / cells;
    const p = state === "working" ? (part ?? Math.min(1, ((t * 0.42) % 1) / 0.85)) : state === "ready" ? 1 : 0;
    const col = state === "failed" ? "#f5b841" : state === "working" ? "#e08456" : state === "ready" ? "#4ade80" : "#555";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    const head = p * cells;
    for (let i = 0; i < cells; i++) {
      const on = i < head, x = i * cw + 1, bw = Math.max(1.5, cw - 2);
      const wave = theme.bar === "water" || theme.bar === "disco" ? 0.3 + 0.7 * (0.5 + 0.5 * Math.sin(i * 0.65 - t * 5.5)) : 1;
      const bh = on ? Math.max(2, h * (theme.bar === "water" || theme.bar === "disco" ? wave : 0.75)) : 2;
      ctx.fillStyle = on ? col : "rgba(255,255,255,0.1)";
      ctx.fillRect(x, h - bh, bw, bh);
    }
  };
  loop();
  return () => cancelAnimationFrame(raf);
}
