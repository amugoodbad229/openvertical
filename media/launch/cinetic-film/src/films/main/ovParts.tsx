// 1:1 pixel-faithful OpenVertical building blocks ported directly from ui/src/:
// - Exact Geist Variable & Geist Mono Variable font loader
// - Exact bots.ts Bloub silhouette, radial 3D lighting, eyes, blush, and reviewer glasses
// - Exact clikit.ts 44x8 deterministic physics dot-matrix renderer & segmented progress bar
// - Exact App.tsx left Sidebar, Crew agent badges, and Keyline UI icons
import React from 'react';
import { Img, staticFile } from 'remotion';
import { COLORS, MARK_PATH, TYPE } from './tokens';

export const GeistFonts: React.FC = () => (
  <style>{`
    @font-face {
      font-family: 'OVGeist';
      src: url('${staticFile('fonts/geist-latin-wght-normal.woff2')}') format('woff2');
      font-weight: 100 900;
      font-style: normal;
      font-display: block;
    }
    @font-face {
      font-family: 'OVGeistMono';
      src: url('${staticFile('fonts/geist-mono-latin-wght-normal.woff2')}') format('woff2');
      font-weight: 100 900;
      font-style: normal;
      font-display: block;
    }
  `}</style>
);

export const OvMark: React.FC<{ size: number; color?: string }> = ({ size, color = COLORS.ink }) => (
  <svg width={size} height={size} viewBox="-3.093 -3.093 206.186 206.186" fill="none" style={{ display: 'block', flexShrink: 0 }}>
    <path fill={color} fillRule="evenodd" clipRule="evenodd" d={MARK_PATH} />
  </svg>
);

export const AgentLogo: React.FC<{ id: string; size?: number; dimmed?: boolean }> = ({ id, size = 20, dimmed = false }) => (
  <Img
    src={staticFile(`agents/${id}.svg`)}
    style={{
      width: size,
      height: size,
      objectFit: 'contain',
      flexShrink: 0,
      opacity: dimmed ? 0.4 : 1,
      filter: dimmed ? 'grayscale(1)' : 'none',
    }}
  />
);

export const MakerLogo: React.FC<{ id: string; size?: number }> = ({ id, size = 16 }) => (
  <Img
    src={staticFile(`makers/${id}.svg`)}
    style={{ width: size, height: size, objectFit: 'contain', flexShrink: 0 }}
  />
);

// Exact OpenVertical Bloub silhouette from ui/src/lib/bots.ts (cubic Bezier BODY + radial highlight + face + glasses)
function hexRgb(hex: string): [number, number, number] {
  return [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)];
}
function mixHex(a: string, b: string, k: number): string {
  const ra = hexRgb(a);
  const rb = hexRgb(b);
  return '#' + ra.map((v, i) => Math.round(v + (rb[i] - v) * k).toString(16).padStart(2, '0')).join('');
}

const BLOUB_PATH =
  'M 24 4 C 33.6 4, 38.4 11, 39.4 19.6 C 40 24.6, 44 28.2, 44 34.2 C 44 41.6, 36 44, 24 44 C 12 44, 4 41.6, 4 34.2 C 4 28.2, 8 24.6, 8.6 19.6 C 9.6 11, 14.4 4, 24 4 Z';

export const ExactBloub: React.FC<{
  color: string;
  size: number;
  frame: number;
  seed: number;
  mood: 'idle' | 'work' | 'oops' | 'done' | 'sleep';
  glasses?: boolean;
}> = ({ color, size, frame, seed, mood, glasses = false }) => {
  const t = frame / 30 + seed * 1.1;
  const bobY =
    mood === 'done'
      ? -Math.abs(Math.sin(t * 4.2)) * 3.8
      : mood === 'work'
        ? -Math.abs(Math.sin(t * 6.8)) * 2.6
        : Math.sin(t * 2.4) * 1.3;
  const tall = mood === 'work' ? 1 + 0.045 * Math.sin(t * 6.8) : 1 + 0.028 * Math.sin(t * 2.4);
  const lean = mood === 'oops' ? Math.sin(t * 14) * 4.5 : Math.sin(t * 1.8) * 1.6;
  const blink = (t * 0.85 + seed * 0.7) % 3.1 > 2.95 ? 0.14 : 1;
  const gradId = `ov-blb-${color.slice(1)}-${seed}`;
  const hi = mixHex(color, '#ffffff', 0.38);
  const lo = mixHex(color, COLORS.ground, 0.42);
  const gx = mood === 'work' ? Math.sin(t * 3.2) * 2.2 : Math.sin(t * 1.1) * 1.1;
  const gy = mood === 'oops' ? 1.8 : mood === 'work' ? 1.6 : 0;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      style={{
        display: 'block',
        flexShrink: 0,
        overflow: 'visible',
        transform: `translateY(${bobY}px) rotate(${lean}deg) scale(${1 / Math.sqrt(tall)}, ${tall})`,
        transformOrigin: '50% 88%',
      }}
    >
      <defs>
        <radialGradient id={gradId} cx="35%" cy="24%" r="82%">
          <stop offset="0%" stopColor={hi} />
          <stop offset="45%" stopColor={color} />
          <stop offset="100%" stopColor={lo} />
        </radialGradient>
      </defs>
      <path d={BLOUB_PATH} fill={`url(#${gradId})`} />

      {/* Eyes matching ui/src/lib/bots.ts face() */}
      {mood === 'done' ? (
        <g stroke={COLORS.ground} strokeWidth="2.35" strokeLinecap="round" fill="none">
          <path d={`M ${15.6 + gx} ${20.8 + gy} Q ${18.9 + gx} ${16.6 + gy} ${22.2 + gx} ${20.8 + gy}`} />
          <path d={`M ${26.1 + gx} ${20.8 + gy} Q ${29.4 + gx} ${16.6 + gy} ${32.7 + gx} ${20.8 + gy}`} />
          <ellipse cx={17.5 + gx} cy={23.6 + gy} rx={2.1} ry={1.15} fill={COLORS.fail} opacity={0.35} stroke="none" />
          <ellipse cx={30.8 + gx} cy={23.6 + gy} rx={2.1} ry={1.15} fill={COLORS.fail} opacity={0.35} stroke="none" />
        </g>
      ) : mood === 'sleep' ? (
        <g stroke={COLORS.ground} strokeWidth="2.1" strokeLinecap="round" fill="none">
          <path d="M 15.8 20.5 Q 19 22 22.2 20.5" />
          <path d="M 26.2 20.5 Q 29.4 22 32.6 20.5" />
          <path d="M 16.2 14.5 L 21.8 14.5" strokeWidth="1.5" opacity="0.7" />
          <path d="M 26.6 14.5 L 32.2 14.5" strokeWidth="1.5" opacity="0.7" />
        </g>
      ) : (
        <g>
          <g transform={`translate(0, ${(19.5 + gy) * (1 - blink)}) scale(1, ${blink})`}>
            <ellipse cx={19 + gx} cy={19.5 + gy} rx={2.5} ry={3.6} fill={COLORS.ground} />
            <ellipse cx={29.5 + gx} cy={19.5 + gy} rx={2.5} ry={3.6} fill={COLORS.ground} />
            <circle cx={19.9 + gx} cy={18.1 + gy} r={0.9} fill="#ffffff" />
            <circle cx={30.4 + gx} cy={18.1 + gy} r={0.9} fill="#ffffff" />
          </g>
          {mood === 'oops' && (
            <g stroke={COLORS.ground} strokeWidth="1.7" strokeLinecap="round">
              <line x1={16 + gx} y1={14.5 + gy} x2={21.5 + gx} y2={13 + gy} />
              <line x1={27 + gx} y1={13 + gy} x2={32.5 + gx} y2={14.5 + gy} />
            </g>
          )}
        </g>
      )}

      {/* Exact reviewer glasses from bots.ts glasses() for the 5th chalk-white bot */}
      {glasses && (
        <g>
          <rect x={12.8 + gx} y={14.2 + gy} width={10.2} height={9.6} rx={3.6} fill="#ffffff" fillOpacity={0.28} stroke="#232325" strokeWidth={1.6} />
          <rect x={25.5 + gx} y={14.2 + gy} width={10.2} height={9.6} rx={3.6} fill="#ffffff" fillOpacity={0.28} stroke="#232325" strokeWidth={1.6} />
          <path d={`M ${23 + gx} ${18.2 + gy} Q ${24.25 + gx} ${16.6 + gy} ${25.5 + gx} ${18.2 + gy}`} fill="none" stroke="#232325" strokeWidth={1.7} strokeLinecap="round" />
          <line x1={12.8 + gx} y1={15 + gy} x2={23 + gx} y2={14.8 + gy} stroke="#232325" strokeWidth={2.2} strokeLinecap="round" />
          <line x1={25.5 + gx} y1={14.8 + gy} x2={35.7 + gx} y2={15 + gy} stroke="#232325" strokeWidth={2.2} strokeLinecap="round" />
          <line x1={10.2 + gx} y1={16.5 + gy} x2={12.8 + gx} y2={16.2 + gy} stroke="#232325" strokeWidth={1.6} />
          <line x1={35.7 + gx} y1={16.2 + gy} x2={38.3 + gx} y2={16.5 + gy} stroke="#232325" strokeWidth={1.6} />
        </g>
      )}
    </svg>
  );
};

// Deterministic frame-locked port of OpenVertical x cli-kit 44x8 physics dot-matrix (ui/src/lib/clikit.ts)
export type CliToyId = 'grains' | 'eddies' | 'shock' | 'raytrace';

const COLS = 44;
const ROWS = 8;
const TAU = Math.PI * 2;
const hash01 = (a: number, b: number) => {
  const s = Math.sin(a * 127.1 + b * 311.7) * 43758.5453;
  return s - Math.floor(s);
};

function computeCliMatrix(toy: CliToyId, t: number): Uint8Array {
  const cells = new Uint8Array(COLS * ROWS);
  const set = (x: number, y: number, dot: number) => {
    const ix = Math.floor(x + 0.5);
    const iy = Math.floor(y + 0.5);
    if (ix >= 0 && ix < COLS && iy >= 0 && iy < ROWS) {
      const idx = iy * COLS + ix;
      if (dot >= cells[idx]) cells[idx] = dot;
    }
  };
  const line = (x0: number, y0: number, x1: number, y1: number, dot: number) => {
    const steps = Math.max(1, Math.ceil(Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0))));
    for (let i = 0; i <= steps; i++) set(x0 + ((x1 - x0) * i) / steps, y0 + ((y1 - y0) * i) / steps, dot);
  };
  const DIM = 1;
  const BRIGHT = 2;
  const ACCENT = 3;
  const HOT = 4;

  if (toy === 'grains') {
    for (let x = 0; x < COLS; x++) {
      const h = Math.round(5.9 + 0.9 * Math.sin(x * 0.28 - t * 4.2) + 0.45 * Math.cos(x * 0.55 + t * 2.6));
      for (let y = Math.max(0, Math.min(7, h)); y < 8; y++) set(x, y, y === h ? ACCENT : DIM);
    }
    for (let i = 0; i < 14; i++) {
      const ph = (t * (0.85 + 0.08 * (i % 4)) + hash01(i, 3)) % 1;
      set(4 + hash01(i, 7) * 34 + (ph - 0.5) * 9, 5.6 - 5.2 * (4 * ph * (1 - ph)), ph < 0.5 ? BRIGHT : HOT);
    }
  } else if (toy === 'eddies') {
    for (let y = 2; y <= 5; y++) for (let x = 7; x <= 10; x++) set(x, y, BRIGHT);
    for (let k = 0; k < 6; k++) {
      const age = (t * 1.4 + k * 0.17) % 1;
      const cx = 12 + age * 31;
      const sg = k % 2 ? -1 : 1;
      const cy = 3.5 + sg * (0.8 + 1.8 * age) * Math.max(0.4, Math.abs(Math.cos(age * 4.5 - t * 3)));
      const r = 1 + 1.3 * age;
      for (let i = 0; i < 6; i++) {
        set(cx + r * Math.cos((i * TAU) / 6 + t * 7 * sg), cy + r * 0.75 * Math.sin((i * TAU) / 6 + t * 7 * sg), age < 0.45 ? ACCENT : DIM);
      }
      set(cx, cy, HOT);
    }
  } else if (toy === 'shock') {
    const cone = 0.24 + 0.03 * Math.sin(t * 5);
    for (let d = 0; d < 28; d++) {
      const dot = d < 3 ? HOT : (((d - t * 18) % 7) + 7) % 7 < 2.2 ? BRIGHT : ACCENT;
      set(13 + d, 3.5 - d * cone, dot);
      set(13 + d, 3.5 + d * cone, dot);
    }
    line(14, 3.5, 21, 2, BRIGHT);
    line(14, 3.5, 21, 5, BRIGHT);
    line(21, 2, 28, 3.5, BRIGHT);
    line(21, 5, 28, 3.5, BRIGHT);
  } else {
    line(2, 7, 41, 7, DIM);
    line(12, 0, 31, 0, BRIGHT);
    const cx = 21.5;
    const cy = 3.7;
    const w = 4.6 + Math.cos(t * 1.6);
    line(cx, cy - 2.4, cx - w, cy, BRIGHT);
    line(cx, cy - 2.4, cx + w, cy, BRIGHT);
    line(cx, cy + 2.4, cx - w, cy, BRIGHT);
    line(cx, cy + 2.4, cx + w, cy, BRIGHT);
    for (let k = 0; k < 3; k++) {
      const ph = (t * 1.7 + k * 0.33) % 1;
      const hy = cy - 1.5 + k * 1.5;
      line(5, 2, cx - w, hy, DIM);
      set(5 + (cx - w - 5) * ph, 2 + (hy - 2) * ph, ACCENT);
      set(cx + w + (40 - (cx + w)) * ph, hy + (1 + k * 2.6 - hy) * ph, HOT);
    }
  }
  return cells;
}

export const CliKitToySvg: React.FC<{ toy: CliToyId; accent: string; frame: number; width?: number; height?: number }> = ({
  toy,
  accent,
  frame,
  width = 330,
  height = 58,
}) => {
  const cells = computeCliMatrix(toy, frame / 30);
  const dx = width / COLS;
  const dy = height / ROWS;
  const rOn = Math.min(dx, dy) * 0.36;
  const rOff = rOn * 0.52;
  const dots: React.ReactNode[] = [];
  for (let row = 0; row < ROWS; row++) {
    for (let col = 0; col < COLS; col++) {
      const v = cells[row * COLS + col];
      const fill =
        v === 0
          ? 'rgba(255,255,255,0.08)'
          : v === 1
            ? 'rgba(180,180,190,0.55)'
            : v === 2
              ? '#f4f4f6'
              : v === 3
                ? accent
                : '#86efac';
      dots.push(
        <circle
          key={row * COLS + col}
          cx={(col + 0.5) * dx}
          cy={(row + 0.5) * dy}
          r={v === 0 ? rOff : v === 4 ? rOn * 1.15 : rOn}
          fill={fill}
        />,
      );
    }
  }
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{ display: 'block' }}>
      {dots}
    </svg>
  );
};

export const CliKitSegmentedBar: React.FC<{ frame: number; color?: string; wave?: boolean }> = ({
  frame,
  color = '#4ade80',
  wave = false,
}) => {
  const t = frame / 30;
  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 3, height: 14, width: '100%' }}>
      {Array.from({ length: 28 }, (_, i) => {
        const w = wave ? 0.38 + 0.62 * (0.5 + 0.5 * Math.sin(i * 0.6 - t * 5.5)) : 0.82;
        return (
          <span
            key={i}
            style={{
              flex: 1,
              height: `${Math.round(w * 100)}%`,
              background: color,
              borderRadius: 1,
            }}
          />
        );
      })}
    </div>
  );
};

// Exact OpenVertical App.tsx left Sidebar (w-60 -> 252px scaled crisp for 1080p)
export const AppSidebar: React.FC<{ activeThread: 'new' | 'dimmer' | 'naca'; scale?: number }> = ({ activeThread }) => {
  const threads = [
    { id: 'dimmer', title: 'Desk press dimmer', sub: 'Partly ok · 45 of 49 pass', agents: ['claude', 'codex'], status: COLORS.warn },
    { id: 'naca', title: 'NACA 0012 verification', sub: '15/15 converged · TMR 2DN00', agents: ['codex', 'claude'], status: COLORS.pass },
    { id: 'grille', title: 'Cooling grille 50% chord', sub: 'Verified · GCI 0.082%', agents: ['claude'], status: COLORS.pass },
    { id: 'pcb', title: 'Dual RC filter PCB', sub: '0 opens · 0 DRC violations', agents: ['opencode', 'pi'], status: COLORS.pass },
  ];
  return (
    <aside
      style={{
        width: 268,
        flexShrink: 0,
        background: COLORS.surface0,
        borderRight: `1px solid ${COLORS.line}`,
        display: 'flex',
        flexDirection: 'column',
        fontFamily: TYPE.sans,
      }}
    >
      {/* Brand header (h-12) */}
      <div style={{ height: 54, display: 'flex', alignItems: 'center', gap: 10, padding: '0 16px' }}>
        <OvMark size={24} color={COLORS.ink} />
        <span style={{ fontSize: 16, fontWeight: 600, letterSpacing: '-0.02em', color: COLORS.ink }}>OpenVertical</span>
      </div>

      {/* New goal / Motion / Search */}
      <div style={{ padding: '0 10px 10px', display: 'flex', flexDirection: 'column', gap: 4 }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            padding: '9px 12px',
            borderRadius: 9,
            background: activeThread === 'new' ? COLORS.surface2 : 'transparent',
            color: COLORS.ink,
            fontSize: 14,
            fontWeight: 500,
          }}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" />
            <path d="M18.375 2.625a1 1 0 0 1 3 3l-9.013 9.014a2 2 0 0 1-.853.505l-2.873.84a.5.5 0 0 1-.62-.62l.84-2.873a2 2 0 0 1 .506-.852z" />
          </svg>
          New goal
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '9px 12px', borderRadius: 9, color: COLORS.ink2, fontSize: 14, fontWeight: 500 }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="13" cy="4" r="2" />
            <path d="M11 21l2-6 3 3v3M8 14l3-4 4 1 3 3" />
          </svg>
          Motion
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 12px', borderRadius: 9, color: COLORS.ink3, fontSize: 14 }}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
          <span>Search</span>
        </div>
      </div>

      {/* Goal threads with authentic Crew agent icons */}
      <div style={{ flex: 1, padding: '4px 10px', display: 'flex', flexDirection: 'column', gap: 4, overflow: 'hidden' }}>
        {threads.map((item) => {
          const active = activeThread === item.id;
          return (
            <div
              key={item.id}
              style={{
                padding: '9px 12px',
                borderRadius: 9,
                background: active ? COLORS.surface3 : 'transparent',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span style={{ fontSize: 14, color: COLORS.ink, fontWeight: active ? 550 : 450, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {item.title}
                </span>
                <span style={{ width: 7, height: 7, borderRadius: '50%', background: item.status, flexShrink: 0 }} />
              </div>
              <div style={{ marginTop: 4, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span style={{ fontSize: 12, color: COLORS.ink3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{item.sub}</span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                  {item.agents.map((a) => (
                    <span
                      key={a}
                      style={{
                        borderRadius: 4,
                        display: 'flex',
                      }}
                    >
                      <AgentLogo id={a} size={15} />
                    </span>
                  ))}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Sidebar footer matching real App.tsx line 142 (Usage + Settings right-aligned) */}
      <div
        style={{
          height: 54,
          borderTop: `1px solid ${COLORS.line}`,
          padding: '0 14px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'flex-end',
          gap: 6,
          color: COLORS.ink3,
        }}
      >
        <div style={{ width: 32, height: 32, borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round">
            <path d="M3 3v18h18M8 17v-5M13 17V8M18 17v-3" />
          </svg>
        </div>
        <div style={{ width: 32, height: 32, borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
          </svg>
        </div>
      </div>
    </aside>
  );
};

// Exact OpenVertical App.tsx right-hand Runs Rail (w-56 = 224px, shown at >= 1700px width)
export interface RunRailItem {
  num: number;
  label: string;
  active?: boolean;
  status: string;
  statusColor: string;
  checks: ('pass' | 'fail' | 'warn')[];
  botColor: string;
  botMood: 'idle' | 'work' | 'done' | 'oops';
  maker: 'anthropic' | 'openai' | 'google' | 'deepseek';
}

export const RunsRail: React.FC<{ items: RunRailItem[]; frame: number }> = ({ items, frame }) => (
  <aside
    style={{
      width: 232,
      flexShrink: 0,
      borderLeft: `1px solid ${COLORS.line}`,
      background: COLORS.ground,
      display: 'flex',
      flexDirection: 'column',
      fontFamily: TYPE.sans,
    }}
  >
    <div
      style={{
        height: 44,
        flexShrink: 0,
        borderBottom: `1px solid ${COLORS.line}`,
        padding: '0 14px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        fontSize: 13,
        fontWeight: 560,
        color: COLORS.ink,
      }}
    >
      <span>Runs</span>
      <span style={{ color: COLORS.ink4, fontFamily: TYPE.mono }}>{items.length}</span>
    </div>
    <div style={{ flex: 1, padding: 10, display: 'flex', flexDirection: 'column', gap: 8, overflow: 'hidden' }}>
      {items.map((item, idx) => (
        <div
          key={item.num}
          style={{
            borderRadius: 12,
            border: item.active ? `1.5px solid ${COLORS.copper}` : `1px solid ${COLORS.line}`,
            background: item.active ? COLORS.surface2 : COLORS.surface1,
            padding: '10px 11px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
            <span style={{ fontSize: 12.5, fontWeight: 560, color: COLORS.ink, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              Run {item.num} · {item.label}
            </span>
            <ExactBloub color={item.botColor} size={24} frame={frame} seed={idx + 1} mood={item.botMood} />
          </div>
          {/* Exact segmented green/red/amber check bar from App.tsx line 175 */}
          <div style={{ marginTop: 10, display: 'flex', height: 6, gap: 1.5, borderRadius: 999, overflow: 'hidden', background: COLORS.surface3 }}>
            {item.checks.map((st, cIdx) => (
              <span
                key={cIdx}
                style={{
                  flex: 1,
                  background: st === 'pass' ? COLORS.pass : st === 'fail' ? COLORS.fail : COLORS.warn,
                }}
              />
            ))}
          </div>
          <div style={{ marginTop: 8, display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 11.5 }}>
            <span style={{ color: item.statusColor, fontWeight: 520 }}>{item.status}</span>
            <MakerLogo id={item.maker} size={14} />
          </div>
        </div>
      ))}
    </div>
  </aside>
);

// Exact OpenVertical Stage.tsx Tab Bar
export const StageTabBar: React.FC<{ active: 'Overview' | 'Workflow' | 'Viewer' | 'Data' | 'Checks' | 'Files' | 'Report' }> = ({ active }) => {
  const tabs = ['Overview', 'Workflow', 'Viewer', 'Data', 'Checks', 'Files', 'Report'] as const;
  return (
    <div
      style={{
        height: 44,
        flexShrink: 0,
        borderBottom: `1px solid ${COLORS.line}`,
        padding: '0 12px',
        display: 'flex',
        alignItems: 'center',
        gap: 4,
        background: COLORS.ground,
        fontFamily: TYPE.sans,
      }}
    >
      {tabs.map((name) => {
        const on = name === active;
        return (
          <div
            key={name}
            style={{
              padding: '5px 13px',
              borderRadius: 8,
              fontSize: 13.5,
              fontWeight: on ? 560 : 450,
              color: on ? COLORS.ink : COLORS.ink3,
              background: on ? COLORS.surface3 : 'transparent',
            }}
          >
            {name}
          </div>
        );
      })}
    </div>
  );
};
