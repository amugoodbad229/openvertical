// 100% REAL 1:1 OpenVertical NACA 0012 Data & Graphs Engine Scene:
// Matches ui/src/App.tsx (Header + Chat.tsx + Stage.tsx Data tab + right-hand RunsRail) and ui/src/components/studio/Data.tsx verbatim!
// Zero made-up UI layouts — every scatter plot, dashed limit line, dropdown, hover readout, and Runs bar is real OpenVertical UI,
// driven by real saved SU2 SA-neg & NASA TM 4074 / TMR 2DN00 data from naca0012Data.ts, with dramatic whole-window 3D camera motion.
import React from 'react';
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from 'remotion';
import {
  Camera,
  GradientPass,
  approach,
  clamp,
  ease,
  live,
  mix,
} from '../../kit';
import { NACA0012_DATA } from './naca0012Data';
import { ExactBloub, MakerLogo, OvMark, RunsRail, StageTabBar, type RunRailItem } from './ovParts';
import { COLORS, T, TYPE } from './tokens';

const STUDIO_VOID =
  'radial-gradient(68% 58% at 50% 42%, rgba(124, 111, 214, 0.14) 0%, rgba(16, 16, 22, 0.96) 58%, #07070a 100%)';

interface DataScatterPoint {
  x: number;
  y: number;
  color: string;
  tag?: string;
  tagBelow?: boolean;
  note: string;
}

// 1:1 pixel-faithful rebuild of ui/src/components/studio/Data.tsx Scatter() component!
const RealDataScatter: React.FC<{
  name: string;
  xLabel: string;
  points: DataScatterPoint[];
  xDomain: [number, number];
  yDomain: [number, number];
  xTicks: { v: number; label: string }[];
  yTicks: { v: number; label: string }[];
  limitLines?: number[];
  activeIdx: number;
  revealStart: number;
  frame: number;
  connectLine?: boolean;
  tagBelow?: boolean;
}> = ({
  name,
  xLabel,
  points,
  xDomain,
  yDomain,
  xTicks,
  yTicks,
  limitLines = [],
  activeIdx,
  revealStart,
  frame,
  connectLine = false,
  tagBelow = false,
}) => {
  const W = 360;
  const H = 224;
  const L = 52;
  const R = 14;
  const Top = 14;
  const B = 32;

  const sx = (v: number) => L + ((v - xDomain[0]) / (xDomain[1] - xDomain[0])) * (W - L - R);
  const sy = (v: number) => H - B - ((v - yDomain[0]) / (yDomain[1] - yDomain[0])) * (H - B - Top);

  const clampedIdx = Math.min(points.length - 1, Math.max(0, activeIdx));
  const activePt = points[clampedIdx];

  const lineD = connectLine
    ? points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${sx(p.x).toFixed(1)} ${sy(p.y).toFixed(1)}`).join(' ')
    : '';

  return (
    <figure
      style={{
        margin: 0,
        borderRadius: 10,
        border: `1px solid ${COLORS.line}`,
        background: COLORS.surface0,
        padding: '10px 10px 8px',
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      <figcaption
        style={{
          padding: '0 4px 4px',
          fontSize: 12.5,
          fontWeight: 520,
          color: COLORS.ink2,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {name}
      </figcaption>

      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', display: 'block' }}>
        {/* Exact d3-scale y gridlines & ticks from Data.tsx */}
        {yTicks.map((t) => (
          <g key={t.label}>
            <line x1={L} x2={W - R} y1={sy(t.v)} y2={sy(t.v)} stroke={COLORS.line} strokeWidth={1} />
            <text x={L - 7} y={sy(t.v) + 3.5} textAnchor="end" fontSize={10} fill={COLORS.ink4} fontFamily={TYPE.mono}>
              {t.label}
            </text>
          </g>
        ))}

        {/* Exact x ticks & centered axis label */}
        {xTicks.map((t) => (
          <text key={t.label} x={sx(t.v)} y={H - B + 14} textAnchor="middle" fontSize={10} fill={COLORS.ink4} fontFamily={TYPE.mono}>
            {t.label}
          </text>
        ))}
        <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle" fontSize={10} fill={COLORS.ink3} fontFamily={TYPE.sans}>
          {xLabel}
        </text>

        {/* Exact dashed coral red limit lines from Data.tsx line 28 */}
        {limitLines.map((lv, i) => (
          <line
            key={i}
            x1={L}
            x2={W - R}
            y1={sy(lv)}
            y2={sy(lv)}
            stroke={COLORS.fail}
            strokeWidth={1.3}
            strokeDasharray="5 4"
            opacity={0.85}
          />
        ))}

        {/* Optional polyline for continuous Cp / residual trace */}
        {connectLine && (
          <path
            d={lineD}
            fill="none"
            stroke={COLORS.chart1}
            strokeWidth={1.8}
            opacity={0.85 * approach(frame, revealStart, 18)}
          />
        )}

        {/* Exact Scatter circles: single clean active white ring (zero duplicate highlight!) & non-overlapping #N tags */}
        {points.map((p, idx) => {
          const pAlpha = approach(frame, revealStart + idx * 2, 7);
          const isHot = idx === clampedIdx;
          const px = sx(p.x);
          const py = sy(p.y);
          const below = p.tagBelow ?? tagBelow;
          return (
            <g key={idx} opacity={pAlpha}>
              <circle
                cx={px}
                cy={py}
                r={isHot ? 6.2 : 4.3}
                fill={p.color}
                stroke={isHot ? COLORS.ink : 'none'}
                strokeWidth={isHot ? 1.8 : 0}
              />
              {p.tag && (
                <text x={px + 6} y={below ? py + 15 : py - 7} fontSize={9.5} fill={isHot ? COLORS.ink : COLORS.ink3} fontFamily={TYPE.mono}>
                  {p.tag}
                </text>
              )}
            </g>
          );
        })}
      </svg>

      {/* Exact Data.tsx line 36 monospace hover readout */}
      <p
        style={{
          margin: '4px 0 0',
          height: 16,
          padding: '0 4px',
          fontFamily: TYPE.mono,
          fontSize: 10.5,
          color: COLORS.ink3,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {activePt?.note}
      </p>
    </figure>
  );
};

// ============================================================================
// BEAT 10 (f 950..1188): 100% REAL 1:1 OpenVertical NACA 0012 Data.tsx View
// (Header + Chat.tsx left + Stage.tsx Data tab center + App.tsx RunsRail right)
// ============================================================================
export const NacaGraphsAppScene: React.FC = () => {
  const f = useCurrentFrame();
  // Active point sweeps cleanly across runs #1..#5 all the way to the cut so zero frames freeze!
  const sweepProgress = clamp((f - (T.naca + 10)) / 206, 0, 1);
  const activeRunIdx = Math.min(4, Math.floor(sweepProgress * 5));
  const activeCpIdx = Math.min(11, Math.floor(sweepProgress * 12));

  const gci = NACA0012_DATA.gciRows;

  // 1. Real 3-grid Lift GCI (%) across 5 angles (5/5 pass <= 1.5%)
  const liftGciPts: DataScatterPoint[] = gci.map((r, i) => ({
    x: r.alphaNum,
    y: r.liftGci,
    color: COLORS.pass,
    tag: `#${i + 1}`,
    note: `#${i + 1} α=${r.alpha}: ${r.liftGci.toFixed(3)}% (limit ≤ 1.5%)`,
  }));

  // 2. Real 3-grid Drag GCI (%) across 5 angles (#1 sits below 1.5% limit line so tag drops cleanly below dot!)
  const dragGciPts: DataScatterPoint[] = gci.map((r, i) => ({
    x: r.alphaNum,
    y: r.dragGci,
    color: r.dragPass ? COLORS.pass : COLORS.fail,
    tag: `#${i + 1}`,
    tagBelow: r.dragPass,
    note: `#${i + 1} α=${r.alpha}: ${r.dragGci.toFixed(3)}% (limit ≤ 1.5%)`,
  }));

  // 3. Real Upper-Surface -Cp vs x/c against Gregory & O'Reilly (12 clean stations)
  const gregStations = NACA0012_DATA.gregoryCp10.filter(([, ], idx) => idx % 2 === 0).slice(0, 12);
  const cpPts: DataScatterPoint[] = gregStations.map(([xc, negCp]) => ({
    x: xc,
    y: negCp,
    color: COLORS.pass,
    note: `x/c = ${xc.toFixed(3)}: −Cp ${negCp.toFixed(2)} (MAE 0.030 vs tunnel)`,
  }));

  // 4. Real 5-equation min residual drop (decades) across all 5 angles (limit >= 4.0)
  const residualDrops = [5.55, 5.86, 6.03, 6.11, 7.27];
  const resDropPts: DataScatterPoint[] = gci.map((r, i) => ({
    x: r.alphaNum,
    y: residualDrops[i],
    color: COLORS.pass,
    tag: `#${i + 1}`,
    note: `#${i + 1} α=${r.alpha}: ${residualDrops[i].toFixed(2)} decades (limit ≥ 4.0)`,
  }));

  // 5. Real Peak static pressure ratio p/p0 across all 5 angles (limit <= 1.000, 0/15 flags!)
  const pRatios = [0.99996, 0.99982, 0.99983, 0.99990, 0.99994];
  const pRatioPts: DataScatterPoint[] = gci.map((r, i) => ({
    x: r.alphaNum,
    y: pRatios[i],
    color: COLORS.pass,
    tag: `#${i + 1}`,
    note: `#${i + 1} α=${r.alpha}: p/p₀ ${pRatios[i].toFixed(5)} (limit ≤ 1.000)`,
  }));

  // 6. Real Lift CL across angles (tags sit below-right so rising curve never crosses any label!)
  const clVals = [0.2393, 0.4655, 0.7068, 0.9257, 1.0945];
  const clPts: DataScatterPoint[] = gci.map((r, i) => ({
    x: r.alphaNum,
    y: clVals[i],
    color: COLORS.pass,
    tag: `#${i + 1}`,
    note: `#${i + 1} α=${r.alpha}: CL ${clVals[i].toFixed(4)} (TMR 10°: 1.089–1.100)`,
  }));

  // Real App.tsx right-hand RunsRail items (Run 5 down to Run 1 with green/red segmented check bars!)
  const runItems: RunRailItem[] = [
    { num: 5, label: 'α = 10.12°', active: activeRunIdx === 4, status: 'Partly ok', statusColor: COLORS.warn, checks: ['pass', 'pass', 'pass', 'pass', 'pass', 'fail'], botColor: COLORS.verify, botMood: 'done', maker: 'anthropic' },
    { num: 4, label: 'α = 8.11°', active: activeRunIdx === 3, status: 'Partly ok', statusColor: COLORS.warn, checks: ['pass', 'pass', 'pass', 'pass', 'pass', 'fail'], botColor: COLORS.verify, botMood: 'done', maker: 'anthropic' },
    { num: 3, label: 'α = 6.14°', active: activeRunIdx === 2, status: 'Partly ok', statusColor: COLORS.warn, checks: ['pass', 'pass', 'pass', 'pass', 'pass', 'fail'], botColor: COLORS.verify, botMood: 'done', maker: 'openai' },
    { num: 2, label: 'α = 4.02°', active: activeRunIdx === 1, status: 'Partly ok', statusColor: COLORS.warn, checks: ['pass', 'pass', 'pass', 'pass', 'pass', 'fail'], botColor: COLORS.verify, botMood: 'done', maker: 'anthropic' },
    { num: 1, label: 'α = 2.06°', active: activeRunIdx === 0, status: 'Passed', statusColor: COLORS.pass, checks: ['pass', 'pass', 'pass', 'pass', 'pass', 'pass'], botColor: COLORS.audit, botMood: 'done', maker: 'anthropic' },
  ];

  return (
    <AbsoluteFill style={{ background: STUDIO_VOID, fontFamily: TYPE.sans }}>
      {/* Dramatic WHOLE-WINDOW 3D Camera (like buildvertical.ai t=63.7s + Linear Diffs!):
          Lands wide on full 3-pane NACA 0012 Data view -> tilts & sweeps smoothly across real Data.tsx scatter grid & Runs rail -> eases back wide! */}
      <Camera
        keys={[
          { f: T.joinNaca, x: 0, y: 0, zoom: 0.96, rx: 0, ry: 0 },
          { f: T.naca + 26, x: 0, y: 0, zoom: 0.96, rx: 1.2, ry: -0.6, curve: ease.glide },
          { f: T.naca + 82, x: 84, y: -96, zoom: 1.49, rx: 2.2, ry: -1.1, curve: ease.inOut },
          { f: T.naca + 148, x: 84, y: -88, zoom: 1.49, rx: 2.0, ry: 1.1, curve: ease.glide },
          { f: T.stmtEnd + 16, x: 0, y: 0, zoom: 0.96, rx: 0.8, ry: 0.4, curve: ease.inOut },
        ]}
      >
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            width: 1920,
            height: 1080,
            background: COLORS.ground,
            borderRadius: 12,
            border: '1px solid rgba(255,255,255,0.08)',
            overflow: 'hidden',
            boxShadow: '0 32px 96px rgba(0,0,0,0.85)',
          }}
        >
          {/* Exact App.tsx top header */}
          <div style={{ height: 48, flexShrink: 0, borderBottom: `1px solid ${COLORS.line}`, padding: '0 16px', display: 'flex', alignItems: 'center', gap: 12 }}>
            <span style={{ color: COLORS.ink3, fontSize: 16 }}>◫</span>
            <span style={{ fontSize: 14.5, fontWeight: 560, color: COLORS.ink }}>NACA 0012 wind-tunnel check</span>
            <span style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 12, fontSize: 13 }}>
              <span style={{ fontFamily: TYPE.mono, color: COLORS.ink3 }}>$2.46</span>
              <span style={{ padding: '4px 10px', borderRadius: 8, background: COLORS.surface3, color: COLORS.ink, fontWeight: 520 }}>◷ Runs</span>
            </span>
          </div>

          {/* Exact App.tsx 3-column desktop body: Chat (400px) | Stage Data tab (1fr) | RunsRail (232px) */}
          <div style={{ flex: 1, display: 'flex', minHeight: 0, overflow: 'hidden' }}>
            {/* 1:1 Chat.tsx Left Rail */}
            <section style={{ width: 400, flexShrink: 0, borderRight: `1px solid ${COLORS.line}`, display: 'flex', flexDirection: 'column', background: COLORS.ground }}>
              <div style={{ flex: 1, padding: '16px 16px', display: 'flex', flexDirection: 'column', gap: 14, overflow: 'hidden' }}>
                {/* Natural human English prompt bubble */}
                <div style={{ borderRadius: 16, background: COLORS.surface3, padding: '11px 14px', fontSize: 14, lineHeight: 1.5, color: COLORS.ink }}>
                  Check a NACA 0012 wing section across five angles against the NASA wind-tunnel data.
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 13, fontWeight: 560 }}>
                    <ExactBloub color={COLORS.simulate} size={18} frame={f} seed={1} mood="done" />
                    <span style={{ color: COLORS.simulate }}>Simulate</span>
                    <span style={{ display: 'flex', alignItems: 'center', gap: 5, color: COLORS.ink4, fontWeight: 450 }}>
                      <MakerLogo id="anthropic" size={12} /> Claude Opus 5.6
                    </span>
                  </div>
                  <div style={{ fontSize: 13.5, lineHeight: 1.48, color: COLORS.ink2 }}>
                    Ran 15 low-Mach SU2 SA-neg cases (5 angles × 3 nested grids, 8k → 42.7k cells) plus NASA TMR 2DN00 500c verification.
                  </div>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 13, fontWeight: 560 }}>
                    <ExactBloub color={COLORS.verify} size={18} frame={f} seed={2} mood="done" />
                    <span style={{ color: COLORS.verify }}>Verify</span>
                    <span style={{ color: COLORS.ink4, fontWeight: 450 }}>raw history.csv · surface.csv</span>
                  </div>
                  <div style={{ fontSize: 13.5, lineHeight: 1.48, color: COLORS.ink2 }}>
                    15/15 converged (5.55–7.27 decades), 0/15 pressure overshoots, 5/5 lift GCI ≤ 1.5%. Drag GCI misses at 4°–10° kept visible.
                  </div>
                </div>

                {/* Exact RunCard from Chat.tsx — synced 1:1 with activeRunIdx in RunsRail & Data scatter plots */}
                <div style={{ borderRadius: 16, border: `1px solid ${COLORS.lineStrong}`, background: COLORS.surface1, padding: '12px 14px', display: 'flex', alignItems: 'center', gap: 12 }}>
                  <ExactBloub color={activeRunIdx === 0 ? COLORS.audit : COLORS.verify} size={48} frame={f} seed={2} mood="done" />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ fontSize: 13.5, fontWeight: 600, color: COLORS.ink }}>Run {activeRunIdx + 1} · α = {gci[activeRunIdx].alpha}</span>
                      <span style={{ fontSize: 12, fontWeight: 560, color: activeRunIdx === 0 ? COLORS.pass : COLORS.warn }}>
                        {activeRunIdx === 0 ? 'Passed' : 'Partly ok'}
                      </span>
                    </div>
                    <div style={{ marginTop: 3, display: 'flex', alignItems: 'center', gap: 5, fontSize: 12.5, color: COLORS.ink4 }}>
                      <MakerLogo id="anthropic" size={13} /> Claude Opus 5.6, extra high
                    </div>
                    <div style={{ marginTop: 6, display: 'flex', justifyContent: 'space-between', fontSize: 12, color: COLORS.ink3 }}>
                      <span>▸ Plan: 6 steps, 3 skills</span>
                      <span>15/15 converged</span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Bottom Composer */}
              <div style={{ padding: '0 14px 14px' }}>
                <div style={{ borderRadius: 18, border: `1px solid ${COLORS.lineStrong}`, background: COLORS.surface1, padding: '11px 14px 9px' }}>
                  <div style={{ fontSize: 13.5, color: COLORS.ink4, minHeight: 30 }}>Ask for a change to NACA 0012 check</div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 5 }}>
                    <span style={{ color: COLORS.ink3, fontSize: 13 }}>📎</span>
                    <MakerLogo id="anthropic" size={14} />
                    <span style={{ fontSize: 12.5, color: COLORS.ink2 }}>Claude Opus 5.6</span>
                    <span style={{ fontSize: 12, color: COLORS.ink3 }}>Extra high</span>
                    <span style={{ marginLeft: 'auto', width: 28, height: 28, borderRadius: '50%', background: COLORS.surface3, color: COLORS.ink4, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 13 }}>↑</span>
                  </div>
                </div>
              </div>
            </section>

            {/* 1:1 REAL Stage.tsx Data Tab (ui/src/components/studio/Data.tsx verbatim!) */}
            <main style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden', background: COLORS.ground }}>
              <StageTabBar active="Data" />

              <div style={{ flex: 1, minHeight: 0, padding: '14px 18px', display: 'flex', flexDirection: 'column', gap: 14, overflow: 'hidden' }}>
                {/* Exact Data.tsx header + axis selector */}
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                    <span style={{ fontSize: 14, fontWeight: 600, color: COLORS.ink }}>
                      15 designs evaluated in this run
                    </span>
                    <span style={{ fontSize: 12.5, color: COLORS.ink4 }}>
                      sizes searched by the app · SU2 SA-neg · Mach 0.30 / 0.15
                    </span>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12, color: COLORS.ink3 }}>
                    <span>Checks across runs, X axis</span>
                    <span
                      style={{
                        borderRadius: 6,
                        border: `1px solid ${COLORS.lineStrong}`,
                        background: COLORS.surface0,
                        padding: '4px 10px',
                        color: COLORS.ink,
                        fontFamily: TYPE.sans,
                      }}
                    >
                      Angle α (deg) ▾
                    </span>
                  </div>
                </div>

                {/* Exact Data.tsx responsive grid of real Scatter cards (2 rows × 3 cols) */}
                <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 14, alignContent: 'start' }}>
                  <RealDataScatter
                    name="3-grid Lift GCI (%)"
                    xLabel="Angle α (deg)"
                    points={liftGciPts}
                    xDomain={[1, 11]}
                    yDomain={[0, 2.0]}
                    xTicks={[{ v: 2, label: '2°' }, { v: 4, label: '4°' }, { v: 6, label: '6°' }, { v: 8, label: '8°' }, { v: 10, label: '10°' }]}
                    yTicks={[{ v: 0, label: '0.0' }, { v: 0.5, label: '0.5' }, { v: 1.0, label: '1.0' }, { v: 1.5, label: '1.5' }, { v: 2.0, label: '2.0' }]}
                    limitLines={[1.5]}
                    activeIdx={activeRunIdx}
                    revealStart={T.joinNaca + 6}
                    frame={f}
                  />

                  <RealDataScatter
                    name="3-grid Drag GCI (%)"
                    xLabel="Angle α (deg)"
                    points={dragGciPts}
                    xDomain={[1, 11]}
                    yDomain={[0, 8.0]}
                    xTicks={[{ v: 2, label: '2°' }, { v: 4, label: '4°' }, { v: 6, label: '6°' }, { v: 8, label: '8°' }, { v: 10, label: '10°' }]}
                    yTicks={[{ v: 0, label: '0' }, { v: 2, label: '2' }, { v: 4, label: '4' }, { v: 6, label: '6' }, { v: 8, label: '8' }]}
                    limitLines={[1.5]}
                    activeIdx={activeRunIdx}
                    revealStart={T.joinNaca + 8}
                    frame={f}
                  />

                  <RealDataScatter
                    name="Upper-surface −Cp (α = 10°)"
                    xLabel="Chord station x / c"
                    points={cpPts}
                    xDomain={[-0.04, 1.04]}
                    yDomain={[-0.4, 6.2]}
                    xTicks={[{ v: 0, label: '0.0' }, { v: 0.25, label: '0.25' }, { v: 0.5, label: '0.5' }, { v: 0.75, label: '0.75' }, { v: 1.0, label: '1.0' }]}
                    yTicks={[{ v: 0, label: '0' }, { v: 2, label: '2' }, { v: 4, label: '4' }, { v: 6, label: '6' }]}
                    activeIdx={activeCpIdx}
                    revealStart={T.joinNaca + 10}
                    frame={f}
                    connectLine
                  />

                  <RealDataScatter
                    name="Min residual drop (decades)"
                    xLabel="Angle α (deg)"
                    points={resDropPts}
                    xDomain={[1, 11]}
                    yDomain={[3.0, 8.0]}
                    xTicks={[{ v: 2, label: '2°' }, { v: 4, label: '4°' }, { v: 6, label: '6°' }, { v: 8, label: '8°' }, { v: 10, label: '10°' }]}
                    yTicks={[{ v: 3, label: '3' }, { v: 4, label: '4' }, { v: 5, label: '5' }, { v: 6, label: '6' }, { v: 7, label: '7' }, { v: 8, label: '8' }]}
                    limitLines={[4.0]}
                    activeIdx={activeRunIdx}
                    revealStart={T.joinNaca + 12}
                    frame={f}
                  />

                  <RealDataScatter
                    name="Peak static pressure p / p₀"
                    xLabel="Angle α (deg)"
                    points={pRatioPts}
                    xDomain={[1, 11]}
                    yDomain={[0.9994, 1.00028]}
                    xTicks={[{ v: 2, label: '2°' }, { v: 4, label: '4°' }, { v: 6, label: '6°' }, { v: 8, label: '8°' }, { v: 10, label: '10°' }]}
                    yTicks={[{ v: 0.9994, label: '0.9994' }, { v: 0.9997, label: '0.9997' }, { v: 1.0, label: '1.0000' }]}
                    limitLines={[1.0]}
                    activeIdx={activeRunIdx}
                    revealStart={T.joinNaca + 14}
                    frame={f}
                    tagBelow
                  />

                  <RealDataScatter
                    name="TMR 2DN00 fine lift CL"
                    xLabel="Angle α (deg)"
                    points={clPts}
                    xDomain={[1, 11]}
                    yDomain={[0, 1.3]}
                    xTicks={[{ v: 2, label: '2°' }, { v: 4, label: '4°' }, { v: 6, label: '6°' }, { v: 8, label: '8°' }, { v: 10, label: '10°' }]}
                    yTicks={[{ v: 0, label: '0.0' }, { v: 0.4, label: '0.4' }, { v: 0.8, label: '0.8' }, { v: 1.2, label: '1.2' }]}
                    limitLines={[1.1]}
                    activeIdx={activeRunIdx}
                    revealStart={T.joinNaca + 16}
                    frame={f}
                    connectLine
                    tagBelow
                  />
                </div>
              </div>
            </main>

            {/* Exact App.tsx right-hand RunsRail (w-56) */}
            <RunsRail items={runItems} frame={f} />
          </div>
        </div>
      </Camera>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 13 (f 1279..1350): Closing BrandMark Lockup (2.37 s <= 2.5 s, music only!)
// ============================================================================
export const LockupScene: React.FC = () => {
  const f = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const p = approach(f, T.lockup - 3, 6);
  const breath = live(f, { drift: 2, push: 0.004, roll: 0, start: T.lockup, seed: 7 });

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      <div
        style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          transform: breath.transform,
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 28,
            transform: `translateY(${mix(p, 22, -26)}px) scale(${mix(p, 0.94, 1)})`,
            opacity: clamp(p * 1.4, 0, 1),
          }}
        >
          <OvMark size={92} color={COLORS.ink} />
          <span
            style={{
              fontSize: 84,
              fontWeight: 540,
              letterSpacing: '-0.032em',
              color: COLORS.ink,
              lineHeight: 1,
            }}
          >
            OpenVertical
          </span>
        </div>
      </div>

      <GradientPass
        text="Design. Simulate. Verify."
        at={T.lockup + 12}
        speed={1.8}
        inkAfter={12}
        inkSpeed={1.2}
        stops={[COLORS.copper, COLORS.design, COLORS.verify]}
        size={38}
        weight={450}
        color={COLORS.ink2}
        x={width / 2}
        y={height / 2 + 78}
      />
    </AbsoluteFill>
  );
};
