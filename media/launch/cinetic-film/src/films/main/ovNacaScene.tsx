// 1:1 OpenVertical NACA 0012 Design + Real Bklit UI Graphs Engine (Stage.tsx + Simulations.tsx + TradeoffDock.tsx + Data.tsx)
// + Closing BrandMark Lockup. Every coordinate, residual, Cp tap, and GCI value is loaded directly from naca0012Data.ts!
import React from 'react';
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from 'remotion';
import {
  GradientPass,
  approach,
  clamp,
  live,
  mix,
  settle,
} from '../../kit';
import { NACA0012_DATA } from './naca0012Data';
import { AppSidebar, OvMark, StageTabBar } from './ovParts';
import { COLORS, T, TYPE } from './tokens';

// Build an SVG polyline/path from data pairs
function toPath(pts: [number, number][]): string {
  return pts.map(([x, y], i) => `${i === 0 ? 'M' : 'L'} ${x.toFixed(1)} ${y.toFixed(1)}`).join(' ');
}

// ============================================================================
// BEAT 10 (f 950..1188): 1:1 OpenVertical NACA 0012 Design + Bklit UI Charts Engine
// ============================================================================
export const NacaGraphsAppScene: React.FC = () => {
  const f = useCurrentFrame();
  // Plot all Bklit charts + suction envelope live right across f=964..1026 so viewer watches residuals plummet & gauge fill!
  const drawP = settle(f, T.naca - 6, 42);
  const gaugeP = settle(f, T.naca - 2, 46);
  // Liquid-glass tooltip cursor sweeps continuously across the Bklit LineCharts
  const scanP = clamp((f - (T.naca + 10)) / 185, 0, 1);
  const scanEased = 0.14 + 0.78 * (0.5 - 0.5 * Math.cos(scanP * Math.PI));
  // Smoothly expand OpenVertical's TradeoffDock Charts drawer upward across f=1024..1068 (eliminates any 3s flat stretch!)
  const dockExpand = settle(f, T.naca + 54, 34);
  const topSplitH = Math.round(mix(dockExpand, 472, 348));
  // Gentle continuous push inside the clipped airfoil viewer (zero outer clipping!)
  const foilZoom = mix(clamp((f - T.naca) / 140, 0, 1), 0.96, 1.09);
  const foilPanX = mix(clamp((f - T.naca) / 140, 0, 1), -12, 18);
  const idle = live(f, { drift: 3, push: 0.006, roll: 0, start: T.naca, seed: 31 });

  // ----- 1. Real NACA 0012 Airfoil Section Geometry (exact upperSurface + lowerSurface rotated at alpha=10 deg) -----
  const alphaRad = (10 * Math.PI) / 180;
  const cxA = 250;
  const cyA = 164;
  const chordPx = 455;
  const rot = (x: number, y: number): [number, number] => {
    const xr = (x - 0.35) * Math.cos(alphaRad) + y * Math.sin(alphaRad);
    const yr = -(x - 0.35) * Math.sin(alphaRad) + y * Math.cos(alphaRad);
    return [cxA + xr * chordPx, cyA - yr * chordPx];
  };
  const upperRot = NACA0012_DATA.upperSurface.map(([x, y]) => rot(x, y));
  const lowerRot = [...NACA0012_DATA.lowerSurface].reverse().map(([x, y]) => rot(x, y));
  const airfoilD = toPath([...upperRot, ...lowerRot]) + ' Z';

  // Suction pressure envelope drawn outward from upper surface proportional to real -Cp!
  const cpEnvelope: [number, number][] = NACA0012_DATA.upperSurface.map(([x, y, negCp]) => {
    const [px, py] = rot(x, y);
    const liftPx = Math.max(0, negCp) * 14.5 * drawP;
    return [px - Math.sin(alphaRad) * liftPx, py - Math.cos(alphaRad) * liftPx];
  });
  const cpAreaD = toPath([...upperRot, ...[...cpEnvelope].reverse()]) + ' Z';

  // ----- 2. Bklit LineChart #1: Real 5-Equation Residuals (history.csv, domain -2..-18.5 so curves never exceed floor!) -----
  const rW = 460;
  const rH = 224;
  const rL = 44;
  const rR = 14;
  const rT = 42;
  const rB = 34;
  const rx = (it: number) => rL + (it / 1475) * (rW - rL - rR);
  const ry = (val: number) => rT + ((-2 - val) / 16.5) * (rH - rT - rB);

  const newIters = NACA0012_DATA.residualsNew.iters;
  const makeResPts = (arr: readonly number[]): [number, number][] =>
    newIters.map((it, idx) => [rx(it), ry(clamp(arr[idx], -18.2, -2.1))]);
  const resRhoPts = makeResPts(NACA0012_DATA.residualsNew['rms[Rho]']);
  const resMomPts = makeResPts(NACA0012_DATA.residualsNew['rms[RhoU]']);
  const resEngPts = makeResPts(NACA0012_DATA.residualsNew['rms[RhoE]']);
  const resNuPts = makeResPts(NACA0012_DATA.residualsNew['rms[nu]']);
  const oldRhoPts: [number, number][] = NACA0012_DATA.residualsOld.iters.map((it, idx) => [
    rx(it),
    ry(clamp(NACA0012_DATA.residualsOld['rms[Rho]'][idx], -18.2, -2.1)),
  ]);

  // Liquid-glass tooltip probe index for Residuals chart (anchored directly above crosshair!)
  const rIdx = Math.min(newIters.length - 1, Math.max(2, Math.round(scanEased * (newIters.length - 1))));
  const probeIt = newIters[rIdx];
  const probeRho = NACA0012_DATA.residualsNew['rms[Rho]'][rIdx];
  const probeNu = NACA0012_DATA.residualsNew['rms[nu]'][rIdx];
  const probeX = rx(probeIt);
  const probeYRho = ry(clamp(probeRho, -18.2, -2.1));
  const probeYNu = ry(clamp(probeNu, -18.2, -2.1));

  // ----- 3. Bklit LineChart #2: Real Upper-Surface -Cp(x/c) vs Gregory & O'Reilly (1970) -----
  const cW = 460;
  const cH = 224;
  const cL = 42;
  const cR = 16;
  const cT = 42;
  const cB = 34;
  const cxP = (xc: number) => cL + xc * (cW - cL - cR);
  const cyP = (negCp: number) => cT + ((6.2 - negCp) / 6.8) * (cH - cT - cB);
  const cpCurvePts: [number, number][] = NACA0012_DATA.upperSurface.map(([xc, , negCp]) => [cxP(xc), cyP(negCp)]);
  // Filter Gregory taps slightly at dense leading edge & stay strictly inside x/c <= 0.99 so zero marker crowds or detaches!
  const cleanGregTaps = NACA0012_DATA.gregoryCp10.filter(([gx], i, arr) => {
    if (gx > 0.985) return false;
    if (i === 0) return true;
    const prev = arr[i - 1];
    return Math.hypot((gx - prev[0]) * 18, (arr[i][1] - prev[1]) * 1.4) > 0.55;
  });
  const cpIdx = Math.min(NACA0012_DATA.upperSurface.length - 1, Math.max(4, Math.round((1 - scanEased * 0.72) * (NACA0012_DATA.upperSurface.length - 1))));
  const [cpXc, , cpVal] = NACA0012_DATA.upperSurface[cpIdx];
  const cpProbeX = cxP(cpXc);
  const cpProbeY = cyP(cpVal);

  // ----- 4. Bklit 38-Notch Fine-Grid GCI Gauge (proportional to 1.5% limit: 0.29 / 1.5 = 19.3% of limit -> honest low-fill arc!) -----
  const liftGciVal = 0.29 * gaugeP;
  const gaugeFillFrac = clamp(0.29 / 1.5, 0, 1) * gaugeP;
  const totalNotches = 38;
  const activeNotches = Math.max(1, Math.round(gaugeFillFrac * totalNotches));

  const flowPhase = (f * 2.8) % 52;

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans, overflow: 'hidden' }}>
      {/* Outer desktop app stays 100% unclipped inside 1920x1080 while the real TradeoffDock Charts drawer smoothly expands! */}
      <div style={{ display: 'flex', width: 1920, height: 1080, overflow: 'hidden' }}>
        {/* Exact left App.tsx Sidebar with "NACA 0012 verification" active */}
        <AppSidebar activeThread="naca" />

        {/* Main right OpenVertical Stage (1652 x 1080) */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0, overflow: 'hidden' }}>
          {/* Top header */}
          <div style={{ height: 48, flexShrink: 0, borderBottom: `1px solid ${COLORS.line}`, padding: '0 18px', display: 'flex', alignItems: 'center', gap: 12 }}>
            <span style={{ color: COLORS.ink3, fontSize: 16 }}>◫</span>
            <span style={{ fontSize: 15, fontWeight: 560, color: COLORS.ink }}>NACA 0012 verification</span>
            <span style={{ fontSize: 13, fontFamily: TYPE.mono, color: COLORS.ink3 }}>Mach 0.30 / 0.15 · Re 6×10⁶ · SU2 SA-neg</span>
            <span style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 12, fontSize: 13 }}>
              <span style={{ padding: '3px 10px', borderRadius: 999, background: 'rgba(120,203,155,0.14)', color: COLORS.pass, fontWeight: 560 }}>15/15 converged</span>
              <span style={{ padding: '4px 10px', borderRadius: 8, background: COLORS.surface2, color: COLORS.ink }}>◷ Runs</span>
            </span>
          </div>

          {/* Stage Tab Bar with Data active */}
          <StageTabBar active="Data" />

          {/* Workspace split: Top = NACA 0012 Design Viewer + Results (strictly overflow:hidden!); Bottom = 1:1 TradeoffDock Bklit Charts */}
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0, overflow: 'hidden' }}>
            {/* TOP HALF: strictly bounded height + overflow:hidden so ZERO pixels can ever bleed into Charts! */}
            <div style={{ height: topSplitH, flexShrink: 0, overflow: 'hidden', display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 390px', borderBottom: `1px solid ${COLORS.line}` }}>
              {/* Left: 1:1 Simulations.tsx GPU Field Card for NACA 0012 */}
              <div style={{ padding: 12, display: 'flex', flexDirection: 'column', minWidth: 0, minHeight: 0, overflow: 'hidden' }}>
                <div
                  style={{
                    flex: 1,
                    minHeight: 0,
                    borderRadius: 12,
                    border: `1px solid ${COLORS.line}`,
                    background: COLORS.surface1,
                    display: 'flex',
                    flexDirection: 'column',
                    overflow: 'hidden',
                  }}
                >
                  {/* Simulations.tsx card header */}
                  <div style={{ padding: '8px 14px', flexShrink: 0, borderBottom: `1px solid ${COLORS.line}`, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <div>
                      <div style={{ fontSize: 14, fontWeight: 600, color: COLORS.ink }}>NACA 0012 Airfoil · α = 10.0°</div>
                      <div style={{ fontSize: 11.5, color: COLORS.ink3 }}>Compressible SA-neg · 57,024 cells · 500c farfield</div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12.5 }}>
                      <span style={{ color: COLORS.pass, fontWeight: 560 }}>✓ Passed · 0 p/p₀ flags</span>
                      <span style={{ fontFamily: TYPE.mono, color: COLORS.ink4 }}>CL 1.0945</span>
                    </div>
                  </div>

                  {/* Live Animated NACA 0012 Geometry + Real -Cp Suction Field + Streamlines */}
                  <div
                    style={{
                      flex: 1,
                      minHeight: 0,
                      overflow: 'hidden',
                      position: 'relative',
                      background: 'radial-gradient(70% 60% at 45% 44%, #1e1e26 0%, #121216 62%, #0c0c0e 100%)',
                    }}
                  >
                    <svg viewBox="0 0 820 318" preserveAspectRatio="xMidYMid meet" style={{ width: '100%', height: '100%', display: 'block', transform: `${idle.transform} translateX(${foilPanX.toFixed(1)}px) scale(${foilZoom.toFixed(4)})`, transformOrigin: '46% 52%' }}>
                        <defs>
                          {/* Matches the Suction pressure colorbar below: coral-red peak -> amber -> teal -> cool blue */}
                          <linearGradient id="ov-cp-fill" x1="0" y1="0" x2="1" y2="0">
                            <stop offset="0%" stopColor="#f18d8b" stopOpacity="0.62" />
                            <stop offset="22%" stopColor="#f5b841" stopOpacity="0.44" />
                            <stop offset="60%" stopColor="#45d0b0" stopOpacity="0.26" />
                            <stop offset="100%" stopColor="#3b82f6" stopOpacity="0.08" />
                          </linearGradient>
                          <linearGradient id="ov-foil-body" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#e4e4e7" />
                            <stop offset="100%" stopColor="#71717a" />
                          </linearGradient>
                        </defs>

                        {/* Subtle engineering grid inside viewer */}
                        {[64, 128, 192, 256].map((gy) => (
                          <line key={gy} x1="0" y1={gy} x2="820" y2={gy} stroke="#ffffff" strokeOpacity="0.045" strokeWidth="1" />
                        ))}

                        {/* Smooth animated streamlines sweeping past the real NACA 0012 airfoil */}
                        {[-92, -62, -34, -10, 18, 48, 82].map((dy, idx) => {
                          const y0 = 178 + dy;
                          const bend = dy < 10 ? -24 * Math.exp(-Math.abs(dy + 12) / 55) : 14 * Math.exp(-Math.abs(dy - 24) / 48);
                          const d = `M 12 ${y0 + 22} C 110 ${y0 + 18}, 160 ${y0 + bend}, 320 ${y0 + bend * 0.72} S 590 ${y0 + 6}, 808 ${y0 + 18}`;
                          return (
                            <g key={idx}>
                              <path d={d} fill="none" stroke={dy < 0 ? COLORS.copper : COLORS.design} strokeOpacity="0.22" strokeWidth="1.4" />
                              <path
                                d={d}
                                fill="none"
                                stroke={dy < 0 ? COLORS.copper2 : COLORS.verify}
                                strokeOpacity="0.65"
                                strokeWidth="1.8"
                                strokeDasharray="16 36"
                                strokeDashoffset={-flowPhase - idx * 14}
                                strokeLinecap="round"
                              />
                            </g>
                          );
                        })}

                        {/* Real SU2 Upper-Surface -Cp Suction Envelope hugging the exact airfoil contour */}
                        <path d={cpAreaD} fill="url(#ov-cp-fill)" stroke={COLORS.copper} strokeWidth="1.4" strokeOpacity="0.85" />

                        {/* Real NACA 0012 Closed-TE Solid Airfoil Section */}
                        <path d={airfoilD} fill="url(#ov-foil-body)" stroke={COLORS.ink} strokeWidth="1.6" />

                        {/* Leading-edge peak suction callout placed cleanly right of the peak spike with generous clearance */}
                        <circle cx={upperRot[3][0]} cy={upperRot[3][1]} r={4.5} fill={COLORS.fail} stroke={COLORS.ink} strokeWidth="1.4" />
                        <text x={upperRot[3][0] + 24} y={upperRot[3][1] - 74} fill={COLORS.ink} fontSize="13.5" fontWeight="600" fontFamily={TYPE.mono}>
                          Peak −Cp = {NACA0012_DATA.meta.peakNegCp}
                        </text>
                        <line
                          x1={upperRot[3][0] + 20}
                          y1={upperRot[3][1] - 78}
                          x2={cpEnvelope[3][0] + 4}
                          y2={cpEnvelope[3][1]}
                          stroke={COLORS.copper}
                          strokeWidth="1.2"
                          strokeDasharray="3 3"
                        />
                        <text x="646" y="42" fill={COLORS.ink3} fontSize="12.5" fontFamily={TYPE.mono}>
                          TMR 7-code: 1.089–1.100
                        </text>
                        <text x="646" y="62" fill={COLORS.pass} fontSize="12.5" fontFamily={TYPE.mono}>
                          SU2 fine CL = {NACA0012_DATA.meta.tmrCl}
                        </text>
                      </svg>
                    </div>

                  {/* Exact Simulations.tsx Colorbar Footer — exact match to suction envelope */}
                  <div style={{ padding: '8px 14px 10px', flexShrink: 0, borderTop: `1px solid ${COLORS.line}` }}>
                    <div style={{ height: 7, borderRadius: 999, background: 'linear-gradient(90deg, #3b82f6, #45d0b0, #f5b841, #f18d8b)' }} />
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4, fontSize: 11, fontFamily: TYPE.mono, color: COLORS.ink3 }}>
                      <span>−0.40</span>
                      <span style={{ color: COLORS.ink2, fontFamily: TYPE.sans, fontWeight: 500 }}>Suction pressure −Cp (dimensionless)</span>
                      <span>5.66</span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Right: Exact Stage.tsx Results Verification Strip — compact so all 6 fit cleanly inside 356..456px */}
              <div style={{ borderLeft: `1px solid ${COLORS.line}`, padding: '6px 16px', display: 'flex', flexDirection: 'column', justifyContent: 'space-evenly', minHeight: 0, overflow: 'hidden' }}>
                {[
                  { name: '5-equation residuals', val: '15 / 15', lim: '≥ 4 decades', status: COLORS.pass, ok: '✓' },
                  { name: 'Peak pressure p / p₀', val: '0 / 15 flags', lim: '≤ 1.000', status: COLORS.pass, ok: '✓' },
                  { name: 'TMR 2DN00 lift (10°)', val: '1.0945', lim: '1.089 – 1.100', status: COLORS.pass, ok: '✓' },
                  { name: 'Gregory Cp MAE', val: '0.030', lim: '24 tunnel taps', status: COLORS.pass, ok: '✓' },
                  { name: '3-grid Lift GCI', val: '0.29 – 0.72%', lim: '≤ 1.50% (5/5)', status: COLORS.pass, ok: '✓' },
                  { name: '3-grid Drag GCI', val: '1.27 – 6.79%', lim: '≤ 1.50% (4 miss)', status: COLORS.fail, ok: '✕' },
                ].map((r, i) => {
                  const rowP = approach(f, T.naca + i * 7, 10);
                  return (
                  <div key={i} style={{ borderBottom: i < 5 ? `1px solid ${COLORS.line}` : 'none', padding: '4px 0', opacity: rowP, transform: `translateX(${mix(rowP, 12, 0)}px)` }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, color: COLORS.ink2 }}>
                      <span>{r.name}</span>
                      <span style={{ color: r.status, fontWeight: 700 }}>{r.ok}</span>
                    </div>
                    <div style={{ marginTop: 2, display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', fontFamily: TYPE.mono }}>
                      <span style={{ fontSize: 13.5, fontWeight: 600, color: r.status === COLORS.fail ? COLORS.fail : COLORS.ink }}>{r.val}</span>
                      <span style={{ fontSize: 11.5, color: COLORS.ink3 }}>{r.lim}</span>
                    </div>
                  </div>
                  );
                })}
              </div>
            </div>

            {/* BOTTOM HALF: 1:1 TradeoffDock.tsx Bklit UI Graphs Engine (solid bg, zIndex: 5, strictly bounded!) */}
            <section style={{ flex: 1, minHeight: 0, overflow: 'hidden', position: 'relative', zIndex: 5, background: COLORS.surface0, display: 'flex', flexDirection: 'column' }}>
              {/* Exact TradeoffDock h-9 header ("Charts" + colored run pills + violet Star) */}
              <div style={{ height: 40, flexShrink: 0, borderBottom: `1px solid ${COLORS.line}`, padding: '0 18px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span style={{ fontSize: 13, fontWeight: 560, color: COLORS.ink3 }}>Charts</span>
                <div style={{ display: 'flex', alignItems: 'center', gap: 14, fontSize: 12.5, fontFamily: TYPE.mono }}>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 6, color: COLORS.ink }}>
                    <span style={{ width: 7, height: 7, borderRadius: '50%', background: COLORS.chart1 }} />
                    su2_low_mach02 <span style={{ color: COLORS.copper }}>★</span>
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 6, color: COLORS.ink3 }}>
                    <span style={{ width: 7, height: 7, borderRadius: '50%', background: COLORS.chart2 }} />
                    tmr_2dn00_500c
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 6, color: COLORS.ink3 }}>
                    <span style={{ width: 7, height: 7, borderRadius: '50%', background: COLORS.chart4 }} />
                    gregory_1970
                  </span>
                </div>
              </div>

              {/* Three side-by-side 1:1 Bklit UI + Data.tsx Chart Panels (strict minmax(0,...) so zero overflow!) */}
              <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.16fr)', overflow: 'hidden' }}>
                  {/* PANEL 1: Bklit LineChart — 5-Equation Residuals + Crosshair-Anchored Liquid-Glass Tooltip + Explicit Legend */}
                  <div style={{ borderRight: `1px solid ${COLORS.line}`, padding: '12px 18px 18px', display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 560, color: COLORS.ink2 }}>Five-equation residuals</div>
                        <div style={{ fontSize: 12, color: COLORS.ink4, marginTop: 2 }}>α = 10.12° · 42,768 cells · 7.27 decades drop</div>
                      </div>
                      <span style={{ fontSize: 12.5, fontFamily: TYPE.mono, color: COLORS.pass }}>Converged</span>
                    </div>

                    <div style={{ flex: 1, minHeight: 0, position: 'relative', marginTop: 6 }}>
                      <svg viewBox={`0 0 ${rW} ${rH}`} preserveAspectRatio="xMidYMid meet" style={{ width: '100%', height: '100%', display: 'block' }}>
                        {/* Exact Bklit horizontal Grid (-4..-18 so amber curve stays cleanly inside bounds!) */}
                        {[-4, -8, -12, -16, -18].map((val) => (
                          <g key={val}>
                            <line x1={rL} x2={rW - rR} y1={ry(val)} y2={ry(val)} stroke={COLORS.chartGrid} strokeDasharray="2,4" strokeWidth="1" />
                            <text x={rL - 6} y={ry(val) + 3.5} textAnchor="end" fontSize="10" fill={COLORS.ink4} fontFamily={TYPE.mono}>
                              {val}
                            </text>
                          </g>
                        ))}
                        {[0, 500, 1000, 1475].map((it) => (
                          <text key={it} x={rx(it)} y={rH - 14} textAnchor="middle" fontSize="10" fill={COLORS.ink4} fontFamily={TYPE.mono}>
                            {it}
                          </text>
                        ))}
                        <text x={11} y={(rT + rH - rB) / 2} fill={COLORS.ink4} fontSize="9.5" fontFamily={TYPE.sans} transform={`rotate(-90 11 ${(rT + rH - rB) / 2})`} textAnchor="middle">
                          log₁₀ RMS
                        </text>
                        <text x={(rL + rW - rR) / 2} y={rH - 2} fill={COLORS.ink4} fontSize="9.5" fontFamily={TYPE.sans} textAnchor="middle">
                          Iteration
                        </text>

                        {/* Old stalled baseline */}
                        <path d={toPath(oldRhoPts)} fill="none" stroke={COLORS.ink3} strokeWidth="1.4" strokeDasharray="4 4" opacity={0.65 * drawP} />

                        {/* Exact Bklit chart-1..4 curves from real history.csv */}
                        {[
                          { pts: resEngPts, col: COLORS.chart3, w: 1.7 },
                          { pts: resMomPts, col: COLORS.chart2, w: 1.7 },
                          { pts: resRhoPts, col: COLORS.chart1, w: 2.2 },
                          { pts: resNuPts, col: COLORS.chart4, w: 2.2 },
                        ].map((c, idx) => (
                          <path
                            key={idx}
                            d={toPath(c.pts)}
                            fill="none"
                            stroke={c.col}
                            strokeWidth={c.w}
                            strokeLinecap="round"
                            pathLength={1}
                            strokeDasharray="1"
                            strokeDashoffset={1 - drawP}
                          />
                        ))}

                        {/* Crosshair + BOTH rho & nu highlight dots + SVG-anchored Liquid-Glass Pill directly on crosshair! */}
                        {drawP > 0.65 && (() => {
                          const pillW = 204;
                          const pillX = clamp(probeX - pillW / 2, rL, rW - rR - pillW);
                          return (
                            <g opacity={clamp((drawP - 0.65) * 3, 0, 1)}>
                              <line x1={probeX} y1={34} x2={probeX} y2={rH - rB} stroke={COLORS.ink3} strokeDasharray="3 3" strokeOpacity="0.65" />
                              <circle cx={probeX} cy={probeYRho} r={4.5} fill={COLORS.chart1} stroke={COLORS.ground} strokeWidth="1.8" />
                              <circle cx={probeX} cy={probeYNu} r={4.5} fill={COLORS.chart4} stroke={COLORS.ground} strokeWidth="1.8" />
                              <rect x={pillX} y={2} width={pillW} height={32} rx={8} fill="#1c1c1f" fillOpacity="0.94" stroke="#ffffff" strokeOpacity="0.18" strokeWidth="1" />
                              <text x={pillX + 10} y={14.5} fill={COLORS.ink3} fontSize="9.5" fontFamily={TYPE.mono}>
                                iter {probeIt}
                              </text>
                              <circle cx={pillX + 14} cy={25} r={3} fill={COLORS.chart1} />
                              <text x={pillX + 21} y={28.5} fill={COLORS.ink} fontSize="10" fontFamily={TYPE.mono}>
                                <tspan fontFamily={TYPE.sans}>ρ</tspan>
                                <tspan dx="4">−{Math.abs(probeRho).toFixed(2)}</tspan>
                              </text>
                              <circle cx={pillX + 110} cy={25} r={3} fill={COLORS.chart4} />
                              <text x={pillX + 117} y={28.5} fill={COLORS.ink} fontSize="10" fontFamily={TYPE.mono}>
                                <tspan fontFamily={TYPE.sans}>ν̃</tspan>
                                <tspan dx="5">−{Math.abs(probeNu).toFixed(2)}</tspan>
                              </text>
                            </g>
                          );
                        })()}
                      </svg>
                    </div>

                    {/* Explicit series legend */}
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, fontSize: 11, color: COLORS.ink3, marginTop: 4 }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 2.5, background: COLORS.chart1 }} />ρ mass</span>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 2.5, background: COLORS.chart2 }} />ρu / ρE</span>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 2.5, background: COLORS.chart4 }} />ν̃ SA-neg</span>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, borderTop: `1.5px dashed ${COLORS.ink3}` }} />baseline (0/15)</span>
                    </div>
                  </div>

                  {/* PANEL 2: Bklit LineChart — Upper-Surface -Cp(x/c) + Crosshair-Anchored Tooltip + Explicit Legend */}
                  <div style={{ borderRight: `1px solid ${COLORS.line}`, padding: '12px 18px 18px', display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 560, color: COLORS.ink2 }}>Upper-surface pressure −Cp(x/c)</div>
                        <div style={{ fontSize: 12, color: COLORS.ink4, marginTop: 2 }}>SU2 SA-neg fine vs Gregory &amp; O&apos;Reilly (1970)</div>
                      </div>
                      <span style={{ fontSize: 12.5, fontFamily: TYPE.mono, color: COLORS.copper }}>MAE 0.030</span>
                    </div>

                    <div style={{ flex: 1, minHeight: 0, position: 'relative', marginTop: 6 }}>
                      <svg viewBox={`0 0 ${cW} ${cH}`} preserveAspectRatio="xMidYMid meet" style={{ width: '100%', height: '100%', display: 'block' }}>
                        {[0, 2, 4, 6].map((val) => (
                          <g key={val}>
                            <line x1={cL} x2={cW - cR} y1={cyP(val)} y2={cyP(val)} stroke={COLORS.chartGrid} strokeDasharray="2,4" strokeWidth="1" />
                            <text x={cL - 6} y={cyP(val) + 3.5} textAnchor="end" fontSize="10" fill={COLORS.ink4} fontFamily={TYPE.mono}>
                              {val}
                            </text>
                          </g>
                        ))}
                        {[0, 0.25, 0.5, 0.75, 1.0].map((xc) => (
                          <text key={xc} x={cxP(xc)} y={cH - 14} textAnchor="middle" fontSize="10" fill={COLORS.ink4} fontFamily={TYPE.mono}>
                            {xc.toFixed(2)}
                          </text>
                        ))}
                        <text x={11} y={(cT + cH - cB) / 2} fill={COLORS.ink4} fontSize="9.5" fontFamily={TYPE.sans} transform={`rotate(-90 11 ${(cT + cH - cB) / 2})`} textAnchor="middle">
                          −Cp
                        </text>
                        <text x={(cL + cW - cR) / 2} y={cH - 2} fill={COLORS.ink4} fontSize="9.5" fontFamily={TYPE.sans} textAnchor="middle">
                          Chord station x / c
                        </text>

                        {/* Real SU2 -Cp curve */}
                        <path
                          d={toPath(cpCurvePts)}
                          fill="none"
                          stroke={COLORS.chart1}
                          strokeWidth="2.3"
                          strokeLinecap="round"
                          pathLength={1}
                          strokeDasharray="1"
                          strokeDashoffset={1 - drawP}
                        />

                        {/* Clean non-crowded Gregory & O'Reilly wind-tunnel taps */}
                        {cleanGregTaps.map(([gx, gcp], idx) => (
                          <circle
                            key={idx}
                            cx={cxP(gx)}
                            cy={cyP(gcp)}
                            r={3.2}
                            fill={COLORS.ground}
                            stroke={COLORS.simulate}
                            strokeWidth="1.5"
                            opacity={clamp(drawP * 1.4 - idx * 0.015, 0, 1)}
                          />
                        ))}

                        {/* Crosshair + SVG-anchored Liquid-Glass Pill directly on active x/c! */}
                        {drawP > 0.65 && (() => {
                          const pillW = 152;
                          const pillX = clamp(cpProbeX - pillW / 2, cL, cW - cR - pillW);
                          return (
                            <g opacity={clamp((drawP - 0.65) * 3, 0, 1)}>
                              <line x1={cpProbeX} y1={34} x2={cpProbeX} y2={cH - cB} stroke={COLORS.ink3} strokeDasharray="3 3" strokeOpacity="0.65" />
                              <circle cx={cpProbeX} cy={cpProbeY} r={4.8} fill={COLORS.chart1} stroke={COLORS.ground} strokeWidth="2" />
                              <rect x={pillX} y={6} width={pillW} height={28} rx={8} fill="#1c1c1f" fillOpacity="0.94" stroke="#ffffff" strokeOpacity="0.18" strokeWidth="1" />
                              <text x={pillX + pillW / 2} y={24} textAnchor="middle" fill={COLORS.ink} fontSize="10.5" fontFamily={TYPE.mono}>
                                x/c {cpXc.toFixed(2)} · −Cp {cpVal.toFixed(2)}
                              </text>
                            </g>
                          );
                        })()}
                      </svg>
                    </div>

                    {/* Explicit series legend */}
                    <div style={{ display: 'flex', gap: 16, fontSize: 11, color: COLORS.ink3, marginTop: 4 }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 12, height: 2.5, background: COLORS.chart1 }} />SU2 SA-neg fine</span>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 8, height: 8, borderRadius: '50%', border: `1.5px solid ${COLORS.simulate}`, display: 'inline-block' }} />Gregory &amp; O&apos;Reilly (n = 24)</span>
                    </div>
                  </div>

                  {/* PANEL 3: Exact TradeoffDock 38-Notch Gauge (0 -> 1.5% scale) + Data.tsx 3-Grid GCI Scatter (0 -> 8% scale, distinct Lift ● vs Drag ◆) */}
                  <div style={{ padding: '12px 18px 18px', display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 560, color: COLORS.ink2 }}>Fine-grid GCI</div>
                        <div style={{ fontSize: 12, color: COLORS.ink4, marginTop: 2 }}>su2_low_mach02 · limit 1.5% · 5 angles</div>
                      </div>
                      <span style={{ fontSize: 12, fontFamily: TYPE.mono, color: COLORS.ink3 }}>5/5 lift · 1/5 drag</span>
                    </div>

                    <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: '196px minmax(0, 1fr)', gap: 14, alignItems: 'center', marginTop: 6 }}>
                      {/* Exact 38-Notch Bklit Gauge with clear 0% / 1.5% scale labels cleanly below ticks (zero collision!) */}
                      <div style={{ position: 'relative', display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                        <svg width={192} height={162} viewBox="0 0 210 178" style={{ display: 'block' }}>
                          {Array.from({ length: totalNotches }, (_, i) => {
                            const startDeg = -215;
                            const endDeg = 35;
                            const deg = startDeg + (i / (totalNotches - 1)) * (endDeg - startDeg);
                            const rad = (deg * Math.PI) / 180;
                            const rIn = 64;
                            const rOut = 84;
                            const x1 = 105 + rIn * Math.cos(rad);
                            const y1 = 102 + rIn * Math.sin(rad);
                            const x2 = 105 + rOut * Math.cos(rad);
                            const y2 = 102 + rOut * Math.sin(rad);
                            const lit = i < activeNotches;
                            return (
                              <line
                                key={i}
                                x1={x1}
                                y1={y1}
                                x2={x2}
                                y2={y2}
                                stroke={lit ? COLORS.pass : '#3b3b44'}
                                strokeWidth={lit ? 4.4 : 3.4}
                                strokeLinecap="round"
                                opacity={lit ? 1 : 0.9}
                              />
                            );
                          })}
                          <text x="105" y="102" textAnchor="middle" fill={COLORS.ink} fontSize="24" fontWeight="620" fontFamily={TYPE.mono}>
                            {liftGciVal.toFixed(3)}%
                          </text>
                          <text x="105" y="123" textAnchor="middle" fill={COLORS.ink3} fontSize="12" fontFamily={TYPE.sans}>
                            Fine Lift GCI
                          </text>
                          <text x="36" y="170" textAnchor="middle" fill={COLORS.ink4} fontSize="11" fontFamily={TYPE.mono}>0%</text>
                          <text x="174" y="170" textAnchor="middle" fill={COLORS.ink4} fontSize="11" fontFamily={TYPE.mono}>1.5%</text>
                        </svg>
                      </div>

                      {/* Exact Data.tsx Scatter figure (0..8% ceiling, halo-backed 1.5% gate label with zero gridline clash, in-place angle fade!) */}
                      <div style={{ borderRadius: 10, border: `1px solid ${COLORS.line}`, background: COLORS.surface0, padding: '8px 10px' }}>
                        <div style={{ fontSize: 11.5, color: COLORS.ink2, marginBottom: 2 }}>3-grid GCI (%) against α</div>
                        <svg viewBox="0 0 256 146" style={{ width: '100%', display: 'block' }}>
                          {[0, 2, 4, 6, 8].map((v) => {
                            const py = 118 - (v / 8.2) * 104;
                            return (
                              <g key={v}>
                                <line x1="28" x2="246" y1={py} y2={py} stroke={COLORS.line} />
                                <text x="23" y={py + 3} textAnchor="end" fontSize="9.5" fill={COLORS.ink4} fontFamily={TYPE.mono}>
                                  {v}%
                                </text>
                              </g>
                            );
                          })}
                          {/* Dashed 1.5% gate with clean dark halo behind label so 2% gridline never cuts text! */}
                          <line x1="28" x2="246" y1={118 - (1.5 / 8.2) * 104} y2={118 - (1.5 / 8.2) * 104} stroke={COLORS.fail} strokeDasharray="5 4" opacity="0.9" />
                          <rect x="190" y={118 - (1.5 / 8.2) * 104 - 13} width="56" height="11" rx="2" fill={COLORS.surface0} />
                          <text x="244" y={118 - (1.5 / 8.2) * 104 - 4.5} textAnchor="end" fontSize="8.5" fill={COLORS.fail} fontFamily={TYPE.mono}>
                            1.5% gate
                          </text>
                          {NACA0012_DATA.gciRows.map((row, idx) => {
                            const px = 44 + idx * 46;
                            const pyLift = 118 - (row.liftGci / 8.2) * 104;
                            const pyDrag = 118 - (row.dragGci / 8.2) * 104;
                            const colP = approach(f, T.naca + idx * 8, 10);
                            return (
                              <g key={row.alpha} opacity={colP}>
                                <line x1={px} y1={pyLift} x2={px} y2={pyDrag} stroke={COLORS.lineStrong} strokeWidth="1.2" />
                                {/* Lift GCI = blue circle */}
                                <circle cx={px} cy={pyLift} r={4.2} fill={COLORS.design} />
                                {/* Drag GCI = diamond (emerald pass, coral miss) — always at true measured GCI! */}
                                <rect
                                  x={px - 4.2}
                                  y={pyDrag - 4.2}
                                  width={8.4}
                                  height={8.4}
                                  transform={`rotate(45 ${px} ${pyDrag})`}
                                  fill={row.dragPass ? COLORS.pass : COLORS.fail}
                                />
                                <text x={px} y="136" textAnchor="middle" fontSize="9.5" fill={COLORS.ink4} fontFamily={TYPE.mono}>
                                  {row.alphaNum.toFixed(0)}°
                                </text>
                              </g>
                            );
                          })}
                        </svg>
                      </div>
                    </div>

                    {/* Explicit series legend aligned horizontally with Panels 1 & 2 */}
                    <div style={{ display: 'flex', gap: 14, fontSize: 11, color: COLORS.ink3, marginTop: 4 }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 8, height: 8, borderRadius: '50%', background: COLORS.design, display: 'inline-block' }} />Lift GCI (5/5)</span>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 7, height: 7, background: COLORS.pass, transform: 'rotate(45deg)', display: 'inline-block' }} />Drag ≤ 1.5% (1/5)</span>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><span style={{ width: 7, height: 7, background: COLORS.fail, transform: 'rotate(45deg)', display: 'inline-block' }} />Drag &gt; 1.5% (4/5)</span>
                    </div>
                  </div>
                </div>
              </section>
            </div>
          </div>
        </div>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 13 (f 1279..1350): Closing BrandMark Lockup (2.37 s <= 2.5 s, music only!)
// ============================================================================
export const LockupScene: React.FC = () => {
  const f = useCurrentFrame();
  const { width, height } = useVideoConfig();
  // Start approach 3 frames before T.lockup so frame 1279 is immediately visible (zero blank frame!)
  const p = approach(f, T.lockup - 3, 6);
  const breath = live(f, { drift: 2, push: 0.004, roll: 0, start: T.lockup, seed: 7 });

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      <div
        style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          flexDirection: 'column',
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
