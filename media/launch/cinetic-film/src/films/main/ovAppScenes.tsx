// 1:1 pixel-faithful OpenVertical App Scenes (Bench, NewGoal + Composer + Models, Workflow with wires, Viewer GPU Wall)
import React from 'react';
import { AbsoluteFill, OffthreadVideo, staticFile, useCurrentFrame } from 'remotion';
import {
  Camera,
  Pointer,
  approach,
  at,
  clamp,
  ease,
  live,
  logScale,
  mix,
  settle,
  softShadow,
  useTyped,
} from '../../kit';
import { COLORS, T, TYPE } from './tokens';
import {
  AgentLogo,
  AppSidebar,
  CliKitSegmentedBar,
  CliKitToySvg,
  ExactBloub,
  MakerLogo,
  StageTabBar,
  type CliToyId,
} from './ovParts';

// ============================================================================
// BEAT 1 (f 0..124): 1:1 OpenVertical Bench.tsx Startup Modal + cli-kit Live Toy
// ============================================================================
const BENCH_TOOLS: { id: string; title: string; tag: string; label: string; toy: CliToyId; accent: string; idx: string }[] = [
  { id: 'string', title: 'String World', tag: 'MPM grains & liquid', label: 'Motion, contact, sand, liquid, sound, touch', toy: 'grains', accent: '#f28e48', idx: '01/21' },
  { id: 'ovair', title: 'ovair', tag: 'Vulkan/Metal D3Q27 LBM', label: 'Cross-vendor GPU wakes & turbulent aerodynamics', toy: 'eddies', accent: '#e08456', idx: '04/21' },
  { id: 'su2', title: 'SU2', tag: 'Mach shocks & wings', label: 'Compressible RANS, transonic airfoils & adjoints', toy: 'shock', accent: '#f5b841', idx: '08/21' },
];

export const BenchStartupScene: React.FC = () => {
  const f = useCurrentFrame();
  const toolIdx = f >= T.benchSwitch2 ? 2 : f >= T.benchSwitch1 ? 1 : 0;
  const activeTool = BENCH_TOOLS[toolIdx];
  const pressed = at(f, T.benchStart - 2, 3, ease.out) - at(f, T.benchStart + 1, 6, ease.out);
  const idle = live(f, { drift: 2.5, push: 0.005, roll: 0, start: 0, seed: 2 });

  // Bench modal centered at (960, 540), width 840px (scaled cleanly for crisp 1080p legibility)
  // Start button sits at bottom-right of the 840px card
  const startBtnX = 960 + 420 - 52;
  const startBtnY = 540 + 305;

  const agents = [
    { id: 'claude', label: 'Claude Code', state: 'ready' as const },
    { id: 'codex', label: 'Codex', state: 'ready' as const },
    { id: 'opencode', label: 'OpenCode', state: 'ready' as const },
    { id: 'pi', label: 'Pi', state: 'ready' as const },
    { id: 'agy', label: 'Antigravity', state: 'signin' as const },
    { id: 'dsh', label: 'DeepSeek', state: 'install' as const },
  ];

  const teamSpec = [
    { color: COLORS.design, mood: 'done' as const, seed: 0 },
    { color: COLORS.simulate, mood: 'done' as const, seed: 1 },
    { color: COLORS.verify, mood: 'done' as const, seed: 2 },
    { color: COLORS.audit, mood: 'done' as const, seed: 3 },
    { color: COLORS.chalk, mood: 'idle' as const, seed: 4, glasses: true },
  ];

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      <Camera
        keys={[
          { f: 0, x: 0, y: 10, zoom: 1.04, rx: 1.8, ry: -0.8 },
          { f: 56, x: 0, y: -12, zoom: 1.09, rx: 0.5, ry: 0, curve: ease.glide },
          { f: T.joinHome, x: 0, y: 0, zoom: 1.0, rx: 0, ry: 0, curve: ease.out },
        ]}
      >
        <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ width: 840, transform: idle.transform }}>
            {/* Exact 5 OpenVertical Bloub workers (matching app-bench-updated.png) */}
            <div style={{ display: 'flex', justifyContent: 'space-around', alignItems: 'flex-end', padding: '0 28px', height: 82 }}>
              {teamSpec.map((b) => (
                <ExactBloub key={b.seed} color={b.color} size={74} frame={f} seed={b.seed} mood={b.mood} glasses={b.glasses} />
              ))}
            </div>

            <h1
              style={{
                margin: '20px 0 22px',
                textAlign: 'center',
                fontSize: 30,
                fontWeight: 600,
                letterSpacing: '-0.025em',
                color: COLORS.ink,
              }}
            >
              Your team is ready. <span style={{ color: COLORS.ink4 }}>4 agents connected.</span>
            </h1>

            {/* Band 1: Agents */}
            <div style={{ display: 'grid', gridTemplateColumns: '148px 1fr', gap: 28, borderTop: `1px solid ${COLORS.line}`, padding: '12px 0' }}>
              <div style={{ fontSize: 15, lineHeight: '42px', color: COLORS.ink3 }}>Agents</div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', columnGap: 32 }}>
                {agents.map((a) => (
                  <div key={a.id} style={{ height: 42, display: 'flex', alignItems: 'center', gap: 12, fontSize: 16 }}>
                    <AgentLogo id={a.id} size={22} dimmed={false} />
                    <span style={{ flex: 1, fontWeight: 500, color: a.state === 'install' ? COLORS.ink3 : COLORS.ink }}>{a.label}</span>
                    {a.state === 'ready' ? (
                      <span
                        style={{
                          width: 22,
                          height: 22,
                          borderRadius: '50%',
                          background: 'rgba(120,203,155,0.16)',
                          color: COLORS.pass,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          fontSize: 12,
                          fontWeight: 700,
                        }}
                      >
                        ✓
                      </span>
                    ) : a.state === 'signin' ? (
                      <span style={{ padding: '5px 14px', borderRadius: 9, background: COLORS.ink, color: COLORS.ground, fontSize: 13.5, fontWeight: 550 }}>
                        Sign in
                      </span>
                    ) : (
                      <span
                        style={{
                          padding: '5px 14px',
                          borderRadius: 9,
                          border: `1px solid ${COLORS.lineStrong}`,
                          color: COLORS.ink2,
                          fontSize: 13.5,
                          fontWeight: 500,
                        }}
                      >
                        Install
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {/* Band 2: This computer */}
            <div style={{ display: 'grid', gridTemplateColumns: '148px 1fr', gap: 28, borderTop: `1px solid ${COLORS.line}`, padding: '10px 0' }}>
              <div style={{ fontSize: 15, lineHeight: '40px', color: COLORS.ink3 }}>This computer</div>
              <div style={{ height: 40, display: 'flex', alignItems: 'center', gap: 14, fontSize: 15, color: COLORS.ink2 }}>
                <span>Windows 11 x64</span>
                <span style={{ width: 1, height: 14, background: COLORS.line }} />
                <span>Ryzen 5 5600H 6c/12t</span>
                <span style={{ width: 1, height: 14, background: COLORS.line }} />
                <span style={{ color: COLORS.ink, fontWeight: 550 }}>RTX 3060 6 GB</span>
                <span style={{ width: 1, height: 14, background: COLORS.line }} />
                <span>16 GB RAM</span>
              </div>
            </div>

            {/* Band 3: Toolbox (exact cli-kit 44x8 animated dot-matrix stage!) */}
            <div style={{ display: 'grid', gridTemplateColumns: '148px 1fr', gap: 28, borderTop: `1px solid ${COLORS.line}`, padding: '14px 0 18px' }}>
              <div style={{ fontSize: 15, lineHeight: '40px', color: COLORS.ink3 }}>Toolbox</div>
              <div>
                <div style={{ borderRadius: 14, border: `1px solid ${COLORS.line}`, background: COLORS.surface1, padding: '15px 16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <span
                      style={{
                        width: 22,
                        height: 22,
                        borderRadius: '50%',
                        background: 'rgba(120,203,155,0.16)',
                        color: COLORS.pass,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        fontSize: 12,
                        fontWeight: 700,
                      }}
                    >
                      ✓
                    </span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10 }}>
                        <span style={{ fontSize: 16, fontWeight: 600, color: COLORS.ink }}>{activeTool.title}</span>
                        <span style={{ fontSize: 13, fontFamily: TYPE.mono, color: COLORS.ink4 }}>{activeTool.tag}</span>
                      </div>
                      <div style={{ fontSize: 13.5, color: COLORS.ink3, marginTop: 2 }}>{activeTool.label}</div>
                    </div>
                    <span style={{ fontFamily: TYPE.mono, fontSize: 13, color: COLORS.ink3 }}>{activeTool.idx}</span>
                    <span style={{ width: 26, height: 26, borderRadius: 7, background: COLORS.surface2, color: COLORS.ink, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 14, fontWeight: 600 }}>‹</span>
                    <span style={{ width: 26, height: 26, borderRadius: 7, background: COLORS.surface2, color: COLORS.ink, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 14, fontWeight: 600 }}>›</span>
                  </div>

                  <div style={{ marginTop: 14, display: 'flex', alignItems: 'center', gap: 18 }}>
                    <div style={{ borderRadius: 10, border: `1px solid ${COLORS.line}`, background: COLORS.ground, padding: '8px 10px' }}>
                      <CliKitToySvg toy={activeTool.toy} accent={activeTool.accent} frame={f} width={330} height={58} />
                    </div>
                    <div style={{ flex: 1 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontFamily: TYPE.mono, fontSize: 13, marginBottom: 8 }}>
                        <span style={{ color: COLORS.pass }}>Ready</span>
                        <span style={{ color: COLORS.ink4 }}>verified</span>
                      </div>
                      <CliKitSegmentedBar frame={f} color="#4ade80" wave={toolIdx === 1} />
                    </div>
                  </div>
                </div>

                {/* 21-dot Toolbox strip */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 12 }}>
                  <div style={{ flex: 1, display: 'flex', alignItems: 'center', gap: 5 }}>
                    {Array.from({ length: 21 }, (_, i) => {
                      const activePos = toolIdx === 0 ? 0 : toolIdx === 1 ? 3 : 7;
                      const on = i === activePos;
                      return (
                        <span
                          key={i}
                          style={{
                            height: 7,
                            width: on ? 26 : 9,
                            borderRadius: 999,
                            background: on ? activeTool.accent : 'rgba(74,222,128,0.45)',
                          }}
                        />
                      );
                    })}
                  </div>
                  <span style={{ fontSize: 13.5, color: COLORS.ink4 }}>21/21 ready · 6.2 GB</span>
                  <span style={{ fontSize: 13.5, color: COLORS.ink3 }}>All 21</span>
                </div>
              </div>
            </div>

            {/* Bottom border + pill Start button matching Bench.tsx */}
            <div style={{ borderTop: `1px solid ${COLORS.line}`, paddingTop: 22, display: 'flex', justifyContent: 'flex-end' }}>
              <div
                style={{
                  height: 44,
                  padding: '0 28px',
                  borderRadius: 999,
                  background: COLORS.ink,
                  color: COLORS.ground,
                  fontSize: 15,
                  fontWeight: 560,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  transform: `scale(${1 - pressed * 0.1})`,
                  boxShadow: pressed > 0.1 ? `0 0 24px ${COLORS.copper}66` : 'none',
                }}
              >
                Start
              </div>
            </div>
          </div>
        </AbsoluteFill>

        {/* Pointer clicks Start */}
        <Pointer
          start={66}
          exitAt={106}
          size={58}
          clicks={[T.benchStart]}
          keys={[
            { f: 66, x: 1120, y: 920 },
            { f: T.benchStart - 2, x: startBtnX, y: startBtnY },
            { f: T.benchStart + 6, x: startBtnX + 4, y: startBtnY + 4 },
          ]}
        />
      </Camera>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 2 (f 108..288): 1:1 OpenVertical NewGoal + Composer.tsx + Models.tsx
// ============================================================================
export const NewGoalComposerScene: React.FC = () => {
  const f = useCurrentFrame();
  const fullGoal = 'Desk press dimmer: force touch pad, 5 V to 3.3 V board';
  // Typing finishes cleanly at f=194 BEFORE Models popover opens at f=196!
  const { shown } = useTyped(fullGoal, T.home - 2, 23.5);

  // Models.tsx popover opens cleanly BELOW the chip so headline & typed prompt stay 100% unobstructed!
  const popOpenP = approach(f, T.modelsOpen, 4) * (1 - approach(f, T.modelsClose, 4));
  const slideP = settle(f, T.modelsSlide, 7);
  const effortLabel = slideP > 0.45 ? 'Extra high' : 'High';
  const effortAbout = slideP > 0.45 ? 'Extensive. For conflicting limits.' : 'Thorough. For demanding goals.';
  const knobLeftPct = mix(slideP, 62, 86);

  const pressed = at(f, T.sendClick - 2, 3, ease.out) - at(f, T.sendClick + 1, 6, ease.out);
  const sent = f >= T.sendClick;

  // Coordinates inside the right workspace column (width 1652, height 1080):
  // Composer card (width 840, height 208) sits at left=406, top=296 inside main canvas (y=54+296=350)
  const sendX = 406 + 840 - 30;
  const sendY = 350 + 208 - 28;
  const modelPillX = 406 + 148;
  const modelPillY = 350 + 208 - 28;
  // Exact pointer landing cleanly beside the right edge of the "Extra high" violet pill (never touches text!)
  const sliderTargetX = 406 + 44 + 394;
  const sliderTargetY = 350 + 208 + 266;

  const stages = [
    { label: 'Design', does: 'Geometry and sizing', color: COLORS.design, seed: 0 },
    { label: 'Simulate', does: 'Physics and loads', color: COLORS.simulate, seed: 1 },
    { label: 'Verify', does: 'Results against limits', color: COLORS.verify, seed: 2 },
    { label: 'Audit', does: 'Independent review', color: COLORS.audit, seed: 3 },
  ];

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      <div style={{ display: 'flex', width: 1920, height: 1080 }}>
        {/* Exact left App.tsx Sidebar stays 100% razor-sharp & uncropped while workspace camera pushes into Composer & Models! */}
        <AppSidebar activeThread="new" />

        {/* Right workspace column (1652 x 1080) with smooth Cinetic Camera push into typing & Reasoning slider */}
        <div style={{ flex: 1, position: 'relative', overflow: 'hidden' }}>
          <Camera
            keys={[
              { f: T.joinHome, x: 0, y: 0, zoom: 1.0, rx: 0, ry: 0 },
              { f: T.home + 40, x: 0, y: -36, zoom: 1.13, rx: 1.0, ry: -0.6, curve: ease.inOut },
              { f: T.modelsOpen + 20, x: -24, y: 58, zoom: 1.16, rx: 1.4, ry: -0.4, curve: ease.inOut },
              { f: T.modelsClose + 6, x: -8, y: 12, zoom: 1.05, rx: 0.4, ry: 0, curve: ease.inOut },
              { f: T.joinWorkflow - 1, x: 0, y: 0, zoom: 1.0, rx: 0, ry: 0, curve: ease.out },
            ]}
          >
            {/* Main right column */}
            <div style={{ width: 1652, height: 1080, display: 'flex', flexDirection: 'column', minWidth: 0 }}>
            {/* Top header (h-12) */}
            <div style={{ height: 54, borderBottom: `1px solid ${COLORS.line}`, padding: '0 16px', display: 'flex', alignItems: 'center' }}>
              <div style={{ width: 32, height: 32, borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center', color: COLORS.ink3 }}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                  <rect width="18" height="18" x="3" y="3" rx="2" />
                  <path d="M9 3v18" />
                </svg>
              </div>
            </div>

            {/* Exact NewGoal main canvas with smooth multi-stop dark studio radial glow (zero banding) */}
            <div
              style={{
                flex: 1,
                position: 'relative',
                background: 'radial-gradient(65% 55% at 50% 30%, #16161a 0%, #111114 48%, #0c0c0e 100%)',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
              }}
            >
              {/* Exact headline "What are we building?" */}
              <h1
                style={{
                  position: 'absolute',
                  top: 214,
                  margin: 0,
                  fontSize: 42,
                  fontWeight: 600,
                  letterSpacing: '-0.025em',
                  color: COLORS.ink,
                }}
              >
                What are we building?
              </h1>

              {/* EXACT 1:1 Composer.tsx card at center (1094, 454) in screen coords -> left=406, top=296 inside main */}
              <div
                style={{
                  position: 'absolute',
                  left: 406,
                  top: 296,
                  width: 840,
                  height: 208,
                  borderRadius: 20,
                  border: `1.5px solid ${sent ? COLORS.copper : COLORS.lineStrong}`,
                  background: COLORS.surface1,
                  boxShadow: '0 16px 40px -20px #000',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  boxSizing: 'border-box',
                }}
              >
                {/* Textarea region */}
                <div style={{ padding: '20px 22px 8px', fontSize: 19, lineHeight: 1.55, color: shown ? COLORS.ink : COLORS.ink4, minHeight: 120 }}>
                  {shown ? (
                    <>
                      <span>{shown}</span>
                      {!sent && (
                        <span
                          style={{
                            display: 'inline-block',
                            width: 2.5,
                            height: 22,
                            marginLeft: 3,
                            verticalAlign: '-4px',
                            borderRadius: 1,
                            background: COLORS.copper,
                            opacity: Math.sin(f * 0.36) > -0.2 ? 1 : 0.2,
                          }}
                        />
                      )}
                    </>
                  ) : (
                    <span>Function, loads, dimensions, limits, materials</span>
                  )}
                </div>

                {/* Exact Composer.tsx bottom toolbar: [Paperclip] [Maker + Model + Effort] ... [↑ Send] */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '10px 12px', position: 'relative' }}>
                  {/* Paperclip button */}
                  <div style={{ width: 38, height: 38, borderRadius: 999, display: 'flex', alignItems: 'center', justifyContent: 'center', color: COLORS.ink2 }}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                      <path d="m16 6-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551" />
                    </svg>
                  </div>

                  {/* Exact Models.tsx trigger chip */}
                  <div
                    style={{
                      height: 38,
                      borderRadius: 999,
                      padding: '0 13px',
                      background: popOpenP > 0.1 ? COLORS.surface3 : 'transparent',
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                      fontSize: 14.5,
                      color: COLORS.ink2,
                    }}
                  >
                    <MakerLogo id="anthropic" size={18} />
                    <span style={{ color: COLORS.ink, fontWeight: 500 }}>Claude Opus 4.7</span>
                    <span style={{ color: COLORS.ink3 }}>{effortLabel}</span>
                  </div>

                  {/* Exact Models.tsx Popover opening cleanly BELOW the Composer with breathing gap */}
                  {popOpenP > 0.02 && (
                    <div
                      style={{
                        position: 'absolute',
                        top: 66,
                        left: 44,
                        width: 430,
                        borderRadius: 16,
                        border: `1px solid ${COLORS.lineStrong}`,
                        background: COLORS.surface1,
                        boxShadow: softShadow(5, COLORS.ground),
                        overflow: 'hidden',
                        opacity: popOpenP,
                        transform: `translateY(${mix(popOpenP, -8, 0)}px) scale(${mix(popOpenP, 0.96, 1)})`,
                        transformOrigin: '0% 0%',
                        zIndex: 30,
                      }}
                    >
                      <div style={{ height: 42, padding: '0 14px', display: 'flex', alignItems: 'center', gap: 9, color: COLORS.ink3, fontSize: 14 }}>
                        <span>⌕</span>
                        <span>Search 24 models</span>
                      </div>
                      <div style={{ display: 'flex', gap: 8, padding: '0 12px 10px', borderBottom: `1px solid ${COLORS.line}` }}>
                        {['anthropic', 'openai', 'google'].map((mk, idx) => (
                          <div
                            key={mk}
                            style={{
                              width: 30,
                              height: 30,
                              borderRadius: 8,
                              background: idx === 0 ? COLORS.surface3 : 'transparent',
                              border: idx === 0 ? `1px solid ${COLORS.lineStrong}` : 'none',
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                            }}
                          >
                            <MakerLogo id={mk} size={17} />
                          </div>
                        ))}
                      </div>
                      <div style={{ padding: 6 }}>
                        {[
                          { mk: 'anthropic', name: 'Claude Opus 4.7', agent: 'Claude Code', sel: true },
                          { mk: 'openai', name: 'GPT-5.4', agent: 'Codex', sel: false },
                          { mk: 'google', name: 'Gemini 4 Neon', agent: 'Antigravity', sel: false },
                        ].map((m) => (
                          <div
                            key={m.name}
                            style={{
                              height: 36,
                              borderRadius: 8,
                              padding: '0 10px',
                              background: m.sel ? COLORS.surface2 : 'transparent',
                              display: 'flex',
                              alignItems: 'center',
                              gap: 9,
                              fontSize: 14,
                            }}
                          >
                            <MakerLogo id={m.mk} size={16} />
                            <span style={{ color: COLORS.ink, fontWeight: m.sel ? 550 : 450 }}>{m.name}</span>
                            <span style={{ color: COLORS.ink3, fontSize: 13, flex: 1 }}>{m.agent}</span>
                            {m.sel && <span style={{ color: COLORS.copper, fontWeight: 700 }}>✓</span>}
                          </div>
                        ))}
                      </div>
                      {/* Exact Models.tsx Reasoning slider footer */}
                      <div style={{ borderTop: `1px solid ${COLORS.line}`, background: COLORS.surface0, padding: '12px 14px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, marginBottom: 10 }}>
                          <span style={{ fontWeight: 560, color: COLORS.ink }}>Reasoning</span>
                          <span style={{ color: COLORS.ink3 }}>{effortAbout}</span>
                        </div>
                        <div style={{ position: 'relative', height: 34, borderRadius: 999, background: COLORS.surface2, overflow: 'hidden' }}>
                          <div
                            style={{
                              position: 'absolute',
                              inset: '0 auto 0 0',
                              width: `${knobLeftPct}%`,
                              background: 'linear-gradient(90deg, rgba(180,169,250,0.06), rgba(180,169,250,0.42))',
                            }}
                          />
                          {[14, 38, 62, 86].map((pct) => (
                            <span
                              key={pct}
                              style={{
                                position: 'absolute',
                                top: '50%',
                                left: `${pct}%`,
                                width: 5,
                                height: 5,
                                borderRadius: '50%',
                                transform: 'translate(-50%, -50%)',
                                background: pct <= knobLeftPct ? COLORS.copper : COLORS.ink4,
                              }}
                            />
                          ))}
                          <div
                            style={{
                              position: 'absolute',
                              top: 3,
                              bottom: 3,
                              left: `${knobLeftPct}%`,
                              width: 102,
                              transform: 'translateX(-50%)',
                              borderRadius: 999,
                              background: COLORS.copper,
                              color: COLORS.ground,
                              fontSize: 13,
                              fontWeight: 620,
                              padding: '0 10px',
                              boxSizing: 'border-box',
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              boxShadow: '0 2px 8px #000a',
                            }}
                          >
                            {effortLabel}
                          </div>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Circular white ArrowUp Send button (exact Composer.tsx size-8 -> scaled crisp 38px) */}
                  <div
                    style={{
                      marginLeft: 'auto',
                      width: 38,
                      height: 38,
                      borderRadius: '50%',
                      background: sent ? COLORS.copper : shown ? COLORS.ink : COLORS.surface3,
                      color: shown ? COLORS.ground : COLORS.ink4,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      transform: `scale(${1 - pressed * 0.14})`,
                      boxShadow: sent ? `0 0 22px ${COLORS.copper}77` : 'none',
                    }}
                  >
                    <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M12 19V5" />
                      <path d="M5 12l7-7 7 7" />
                    </svg>
                  </div>
                </div>
              </div>

              {/* Exact 4 Bloub workers + 4-column stage descriptions directly beneath Composer — fade cleanly to 0 while popover opens so zero mid-word ghosts peek out! */}
              <div
                style={{
                  position: 'absolute',
                  top: 572,
                  width: 840,
                  display: 'grid',
                  gridTemplateColumns: 'repeat(4, 1fr)',
                  opacity: 1 - popOpenP,
                }}
              >
                {stages.map((s, idx) => (
                  <div key={s.label} style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center' }}>
                    <ExactBloub color={s.color} size={62} frame={f} seed={s.seed} mood={sent && idx === 0 ? 'work' : 'idle'} />
                    <div style={{ marginTop: 12, fontSize: 16, fontWeight: 560, color: COLORS.ink }}>{s.label}</div>
                    <div style={{ marginTop: 3, maxWidth: 155, fontSize: 14, lineHeight: 1.35, color: COLORS.ink3 }}>{s.does}</div>
                  </div>
                ))}
              </div>

              {/* Exact footer line from App.tsx line 43 */}
              <div
                style={{
                  position: 'absolute',
                  top: 734,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  fontSize: 14.5,
                  color: COLORS.ink3,
                  opacity: 1 - popOpenP,
                }}
              >
                <span>↩</span>
                <span>Failures go back to their source and rerun until they pass.</span>
              </div>
            </div>
            </div>

            {/* Crafted arcing pointer inside workspace coordinate space: clicks Model chip -> drags Reasoning slider -> clicks Send */}
            <Pointer
              start={182}
              exitAt={268}
              size={56}
              clicks={[T.modelsOpen, T.sendClick]}
              keys={[
                { f: 182, x: 700, y: 740 },
                { f: T.modelsOpen - 2, x: modelPillX, y: modelPillY },
                { f: T.modelsSlide - 4, x: sliderTargetX - 80, y: sliderTargetY },
                { f: T.modelsSlide + 14, x: sliderTargetX, y: sliderTargetY },
                { f: T.sendClick - 3, x: sendX, y: sendY },
                { f: T.sendClick + 4, x: sendX + 4, y: sendY + 4 },
              ]}
            />
          </Camera>
        </div>
      </div>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 3 (f 270..478): 1:1 App Shell — Chat.tsx + Stage.tsx (Workflow) + Canvas.tsx Wires
// ============================================================================
export const WorkflowAppScene: React.FC = () => {
  const f = useCurrentFrame();
  const lf = Math.max(0, f - T.workflow); // 0..184 inside Workflow beat
  const isFail = f >= T.wfFail && f < T.wfFix;
  const isFix = f >= T.wfFix;
  const failP = approach(f, T.wfFail, 6);
  const fixP = approach(f, T.wfFix, 6);
  const archDraw = isFail || isFix ? clamp(approach(f, T.wfFail, 8) * 1.12, 0, 1) : 0;
  const archCol = isFix ? COLORS.pass : COLORS.fail;
  const pkt = ((f - T.workflow) * 0.048) % 1;

  // Stage & card coordinates centered identically so every card column aligns pixel-for-pixel under its stage disc!
  const Y = 212;
  const xs = { goal: 72, design: 278, simulate: 544, verify: 810, audit: 1076, end: 1284 };
  const cardW = 228;
  const cardLeft = {
    design: xs.design - cardW / 2,     // 164 .. 392
    simulate: xs.simulate - cardW / 2, // 430 .. 658
    verify: xs.verify - cardW / 2,     // 696 .. 924
    audit: xs.audit - cardW / 2,       // 962 .. 1190
  };

  // Progressive live arrival so cards & Chat rail build purposefully as OpenVertical runs
  const simTurnP = approach(f, T.workflow + 12, 12);
  const runCardP = approach(f, T.workflow + 26, 12);
  const cardSim1P = approach(f, T.workflow + 6, 11);
  const cardSim2P = approach(f, T.workflow + 16, 11);
  const cardSim3P = approach(f, T.workflow + 26, 11);
  const cardVerP = approach(f, T.workflow + 36, 12);
  const cardAudP = approach(f, T.workflow + 46, 12);

  // Live animated telemetry values while Simulate runs
  const runP = clamp(lf / 54, 0, 1);
  const regTemp = mix(runP, 31.4, 44.17).toFixed(2);
  const coilTemp = mix(runP, 29.8, 42.3).toFixed(1);
  const lidStress = mix(runP, 4.12, 8.026).toFixed(3);
  const simSecs = Math.round(mix(runP, 12, 54));
  const spinDeg = (f * 7.5) % 360;

  const stations = [
    { id: 'design', label: 'Design', x: xs.design, color: COLORS.design, seed: 0, sub: isFix ? 'Done' : isFail ? 'Round 3' : 'Done', count: isFix || isFail ? 3 : 1, done: !isFail, fail: false, active: isFail, mood: (isFail ? 'work' : 'done') as 'work' | 'done' | 'oops' | 'idle' },
    { id: 'simulate', label: 'Simulate', x: xs.simulate, color: COLORS.simulate, seed: 1, sub: isFail ? 'Sent back' : isFix ? '61 of 61 pass' : `Running · ${simSecs}s`, count: isFix ? 4 : isFail ? 2 : 1, done: isFix, fail: isFail, active: !isFail && !isFix, mood: (isFail ? 'oops' : isFix ? 'done' : 'work') as 'work' | 'done' | 'oops' | 'idle' },
    { id: 'verify', label: 'Verify', x: xs.verify, color: COLORS.verify, seed: 2, sub: isFix ? '45 of 49 pass' : 'Results against limits', count: isFix ? 2 : 1, done: isFix && f >= T.wfFix + 8, fail: false, active: isFix && f < T.wfFix + 16, mood: (isFix ? 'done' : 'idle') as 'work' | 'done' | 'oops' | 'idle' },
    { id: 'audit', label: 'Audit', x: xs.audit, color: COLORS.audit, seed: 3, sub: isFix && f >= T.wfFix + 18 ? '7 of 7 accepted' : 'Independent review', count: 1, done: isFix && f >= T.wfFix + 18, fail: false, active: isFix && f >= T.wfFix + 8 && f < T.wfFix + 26, mood: (isFix && f >= T.wfFix + 18 ? 'done' : 'idle') as 'work' | 'done' | 'oops' | 'idle' },
  ];

  const arch1 = `M ${xs.simulate - 28} ${Y - 40} C ${xs.simulate - 28} ${Y - 122}, ${xs.design + 28} ${Y - 122}, ${xs.design + 28} ${Y - 40}`;
  const arch2 = `M ${xs.verify - 18} ${Y - 44} C ${xs.verify - 18} ${Y - 178}, ${xs.design + 18} ${Y - 178}, ${xs.design + 18} ${Y - 44}`;
  const idle = live(f, { drift: 4, push: 0.006, roll: 0, start: T.workflow, seed: 13 });

  // Continuous smooth camera choreography inside the clipped Workflow canvas — keeps BOTH Goal & Finish cleanly inside bounds on every frame!
  const pIntro = at(f, T.workflow, 58, ease.inOut);
  const pFail = at(f, T.wfFail - 6, 48, ease.inOut);
  const pFix = at(f, T.wfFix - 4, 54, ease.inOut);
  const canvasScale = 0.985 + 0.022 * pIntro + 0.018 * pFail - 0.016 * pFix;
  const canvasShiftX = 12 * (1 - pIntro) + 10 * pFail - 16 * pFix;
  const canvasShiftY = 4 * (1 - pIntro) + 8 * pFail - 6 * pFix;
  const dotBgX = (canvasShiftX * 0.45 - lf * 0.14).toFixed(1);
  const dotBgY = (canvasShiftY * 0.45 - lf * 0.06).toFixed(1);

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      {/* Outer desktop app stays 100% unclipped inside 1920x1080 so zero Chat text or right gate is ever sliced! */}
      <div style={{ display: 'flex', flexDirection: 'column', width: 1920, height: 1080 }}>
          {/* Exact App.tsx top header showing active run title, cost, Runs button */}
          <div style={{ height: 50, borderBottom: `1px solid ${COLORS.line}`, padding: '0 16px', display: 'flex', alignItems: 'center', gap: 12, background: COLORS.ground }}>
            <span style={{ color: COLORS.ink3, fontSize: 16 }}>◫</span>
            <span style={{ fontSize: 15, fontWeight: 550, color: COLORS.ink }}>Desk press dimmer</span>
            <span style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 14, fontSize: 13.5, color: COLORS.ink3 }}>
              <span style={{ fontFamily: TYPE.mono }}>${(1.12 + 0.72 * clamp(lf / 160, 0, 1)).toFixed(2)}</span>
              <span style={{ padding: '4px 10px', borderRadius: 8, background: COLORS.surface2, color: COLORS.ink }}>◷ Runs</span>
            </span>
          </div>

          <div style={{ flex: 1, display: 'grid', gridTemplateColumns: '430px 1fr', minHeight: 0 }}>
            {/* EXACT 1:1 Chat.tsx Left Rail */}
            <section style={{ borderRight: `1px solid ${COLORS.line}`, display: 'flex', flexDirection: 'column', background: COLORS.ground }}>
              <div style={{ flex: 1, padding: '18px 18px', display: 'flex', flexDirection: 'column', gap: 16, overflow: 'hidden' }}>
                {/* User goal bubble (exact bg-surface-3 rounded-2xl) */}
                <div style={{ borderRadius: 16, background: COLORS.surface3, padding: '12px 15px', fontSize: 14.5, lineHeight: 1.5, color: COLORS.ink }}>
                  Desk press dimmer: force touch pad, 5 V to 3.3 V board, printed case
                </div>

                {/* Live agent turn blocks */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13.5, fontWeight: 560 }}>
                    <ExactBloub color={COLORS.design} size={20} frame={f} seed={0} mood="done" />
                    <span style={{ color: COLORS.design }}>Design</span>
                    <span style={{ display: 'flex', alignItems: 'center', gap: 5, color: COLORS.ink4, fontWeight: 450 }}>
                      <MakerLogo id="anthropic" size={13} /> Claude Opus 4.7
                    </span>
                  </div>
                  <div style={{ fontSize: 14, lineHeight: 1.48, color: COLORS.ink2 }}>
                    Built 98 × 68 × 24 mm PETG case (3 mm walls), brass force pad, and 2-layer STM32G030 + TLV62569 board.
                  </div>
                </div>

                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 8,
                    opacity: simTurnP,
                    transform: `translateY(${mix(simTurnP, 12, 0)}px)`,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13.5, fontWeight: 560 }}>
                    <ExactBloub color={COLORS.simulate} size={20} frame={f} seed={1} mood={isFail ? 'oops' : isFix ? 'done' : 'work'} />
                    <span style={{ color: COLORS.simulate }}>Simulate</span>
                    <span style={{ color: COLORS.ink4, fontWeight: 450 }}>ovfem (GPU) · ngspice</span>
                  </div>
                  <div style={{ fontSize: 14, lineHeight: 1.48, color: isFail ? COLORS.fail : COLORS.ink2 }}>
                    {isFail
                      ? 'Hard-stop clearance measured −0.045 mm at 50 N load. Returning failure to Design.'
                      : isFix
                        ? 'Round 2 verified: +0.150 mm clearance, 44.17 °C regulator, 8.026 MPa lid stress (61/61 pass).'
                        : 'Running parallel GPU structural stress, thermal balance, and 3.3 V regulator sweep…'}
                  </div>
                </div>

                {/* Exact RunCard from Chat.tsx */}
                <div
                  style={{
                    borderRadius: 16,
                    border: `1px solid ${isFail ? `${COLORS.fail}77` : isFix ? `${COLORS.pass}66` : COLORS.lineStrong}`,
                    background: COLORS.surface1,
                    padding: '14px 15px',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 14,
                    opacity: runCardP,
                    transform: `translateY(${mix(runCardP, 14, 0)}px)`,
                  }}
                >
                  <ExactBloub color={isFail ? COLORS.simulate : isFix ? COLORS.audit : COLORS.design} size={52} frame={f} seed={7} mood={isFail ? 'oops' : isFix ? 'done' : 'work'} />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ fontSize: 14.5, fontWeight: 600, color: COLORS.ink }}>Run 1 · Desk press dimmer</span>
                      <span style={{ fontSize: 12.5, fontWeight: 560, color: isFail ? COLORS.fail : isFix ? COLORS.warn : COLORS.copper }}>
                        {isFail ? 'Fixing' : isFix ? 'Partly ok' : 'Running'}
                      </span>
                    </div>
                    <div style={{ marginTop: 3, display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, color: COLORS.ink4 }}>
                      <MakerLogo id="anthropic" size={14} /> Claude Opus 4.7, extra high
                    </div>
                    <div style={{ marginTop: 6, display: 'flex', justifyContent: 'space-between', fontSize: 13, color: COLORS.ink3 }}>
                      <span>▸ Plan: 9 steps, 4 skills</span>
                      <span>{isFix ? '45/49 pass' : `${Math.round(mix(runP, 14, 61))} checks`}</span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Docked bottom Composer (exact Chat.tsx) */}
              <div style={{ padding: '0 16px 14px' }}>
                <div style={{ borderRadius: 18, border: `1px solid ${COLORS.lineStrong}`, background: COLORS.surface1, padding: '12px 14px 10px' }}>
                  <div style={{ fontSize: 14, color: COLORS.ink4, minHeight: 34 }}>Ask for a change to Desk press dimmer</div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
                    <span style={{ color: COLORS.ink3, fontSize: 14 }}>📎</span>
                    <MakerLogo id="anthropic" size={15} />
                    <span style={{ fontSize: 13, color: COLORS.ink2 }}>Claude Opus 4.7</span>
                    <span style={{ fontSize: 12.5, color: COLORS.ink3 }}>Extra high</span>
                    <span style={{ marginLeft: 'auto', width: 30, height: 30, borderRadius: '50%', background: COLORS.surface3, color: COLORS.ink4, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 14 }}>↑</span>
                  </div>
                </div>
              </div>
            </section>

            {/* EXACT 1:1 Stage.tsx + Canvas.tsx Right Pane */}
            <main style={{ display: 'flex', flexDirection: 'column', minWidth: 0, overflow: 'hidden' }}>
              <StageTabBar active="Workflow" />

              {/* Exact ov-dots dot grid canvas with live parallax */}
              <div
                style={{
                  flex: 1,
                  position: 'relative',
                  overflow: 'hidden',
                  background: `radial-gradient(circle, #27272e 1.25px, transparent 1.25px) ${dotBgX}px ${dotBgY}px / 24px 24px`,
                  backgroundColor: COLORS.ground,
                }}
              >
                <div
                  style={{
                    position: 'absolute',
                    left: 62,
                    top: 16,
                    width: 1360,
                    height: 920,
                    transform: `${idle.transform} translate(${canvasShiftX}px, ${canvasShiftY}px) scale(${canvasScale})`,
                    transformOrigin: '45% 40%',
                  }}
                >
                  {/* SVG Pipes, Return Arches, AND Curved Parameter Wire Noodles (matching workflow-loop-crop.png!) */}
                  <svg width={1360} height={920} style={{ position: 'absolute', inset: 0 }} fill="none">
                    {/* Forward track pipes */}
                    {[
                      [xs.goal + 32, xs.design - 49, true],
                      [xs.design + 49, xs.simulate - 49, true],
                      [xs.simulate + 49, xs.verify - 49, isFix],
                      [xs.verify + 49, xs.audit - 49, isFix],
                      [xs.audit + 49, xs.end - 32, isFix && f >= T.wfFix + 18],
                    ].map(([x1, x2, lit], idx) => (
                      <g key={idx}>
                        <rect x={x1 as number} y={Y - 3.5} width={(x2 as number) - (x1 as number)} height={7} rx={3.5} fill={COLORS.surface2} />
                        {lit && (
                          <>
                            <rect x={x1 as number} y={Y - 2.2} width={(x2 as number) - (x1 as number)} height={4.4} rx={2.2} fill={COLORS.pass} />
                            <circle cx={(x1 as number) + ((x2 as number) - (x1 as number)) * ((pkt + idx * 0.21) % 1)} cy={Y} r={3.8} fill={COLORS.ink} />
                          </>
                        )}
                      </g>
                    ))}

                    {/* Return Arch 1: Simulate -> Design (flips coral red -> emerald green!) */}
                    {archDraw > 0.01 && (
                      <g stroke={archCol} strokeWidth={2.6} strokeLinecap="round">
                        <path d={arch1} pathLength={1} strokeDasharray="1" strokeDashoffset={1 - archDraw} />
                        {archDraw > 0.85 && <path d="M -6 -7 L 0 0 L 6 -7" transform={`translate(${xs.design + 28}, ${Y - 40})`} />}
                      </g>
                    )}

                    {/* Return Arch 2: Verify -> Design (emerald once fixed, matching workflow-loop-crop.png!) */}
                    {isFix && (
                      <g stroke={COLORS.pass} strokeWidth={2.2} strokeLinecap="round" opacity={fixP}>
                        <path d={arch2} pathLength={1} strokeDasharray="1" strokeDashoffset={1 - fixP} />
                        {fixP > 0.85 && <path d="M -6 -7 L 0 0 L 6 -7" transform={`translate(${xs.design + 18}, ${Y - 44})`} />}
                      </g>
                    )}

                    {/* Real curved bezier parameter wire noodles — every endpoint locked to its exact parameter row centerline! */}
                    {[
                      // Hand calc Row 0 (Cable window, 445) -> Simulate 3.3 V Row 0 (445)
                      { d: `M ${cardLeft.design + cardW} 445 C ${cardLeft.design + cardW + 20} 445, ${cardLeft.simulate - 20} 445, ${cardLeft.simulate} 445`, col: '#8f8f99', active: true, pulseCol: COLORS.copper2 },
                      // Hand calc Row 1 (Case length, 468) -> Simulate board thermal Row 1 (603)
                      { d: `M ${cardLeft.design + cardW} 468 C ${cardLeft.design + cardW + 20} 468, ${cardLeft.simulate - 20} 603, ${cardLeft.simulate} 603`, col: isFail ? COLORS.simulate : '#8f8f99', active: true, pulseCol: isFail ? COLORS.simulate : COLORS.copper2 },
                      // Hand calc Row 4 (Pocket gap -0.045 mm, 537) -> Simulate case stress Row 0 (Hard stop gap, 738)
                      { d: `M ${cardLeft.design + cardW} 537 C ${cardLeft.design + cardW + 16} 537, ${cardLeft.simulate - 16} 738, ${cardLeft.simulate} 738`, col: isFail ? COLORS.fail : '#8f8f99', active: true, pulseCol: isFail ? COLORS.fail : COLORS.copper2 },
                      // Simulate 3.3 V Row 0 (445) -> Verify Row 0 (Main board opens, 445)
                      { d: `M ${cardLeft.simulate + cardW} 445 C ${cardLeft.simulate + cardW + 20} 445, ${cardLeft.verify - 20} 445, ${cardLeft.verify} 445`, col: isFix ? COLORS.pass : '#71717a', active: isFix, pulseCol: COLORS.pass },
                      // Simulate thermal Row 1 (Regulator temp, 603) -> Verify Row 1 (Copper gap, 468)
                      { d: `M ${cardLeft.simulate + cardW} 603 C ${cardLeft.simulate + cardW + 20} 603, ${cardLeft.verify - 20} 468, ${cardLeft.verify} 468`, col: isFix ? COLORS.pass : '#71717a', active: isFix, pulseCol: COLORS.pass },
                      // Simulate GPU stress Row 0 (Hard stop gap, 738) -> Verify Row 2 (Hard-stop check, 491)
                      { d: `M ${cardLeft.simulate + cardW} 738 C ${cardLeft.simulate + cardW + 24} 738, ${cardLeft.verify - 24} 491, ${cardLeft.verify} 491`, col: isFix ? COLORS.pass : isFail ? COLORS.fail : '#71717a', active: isFix || isFail, pulseCol: isFix ? COLORS.pass : COLORS.fail },
                      // Verify Row 0 (445) -> Second opinion Row 0 (445)
                      { d: `M ${cardLeft.verify + cardW} 445 C ${cardLeft.verify + cardW + 20} 445, ${cardLeft.audit - 20} 445, ${cardLeft.audit} 445`, col: isFix ? COLORS.pass : '#71717a', active: isFix, pulseCol: COLORS.pass },
                    ].map((w, i) => (
                      <g key={i}>
                        <path d={w.d} stroke={w.col} strokeWidth={1.7} opacity={0.82} />
                        {w.active && (
                          <path
                            d={w.d}
                            stroke={w.pulseCol}
                            strokeWidth={2.2}
                            strokeDasharray="10 38"
                            strokeDashoffset={-(f * 2.1 + i * 11)}
                            opacity={0.92}
                          />
                        )}
                      </g>
                    ))}
                  </svg>

                  {/* Feedback Arch Pill 1 — cleanly centered ON the apex so the line enters left/right, not the bottom! */}
                  {(isFail || isFix) && (
                    <div
                      style={{
                        position: 'absolute',
                        left: (xs.simulate + xs.design) / 2,
                        top: Y - 101,
                        transform: `translate(-50%, -50%) scale(${mix(isFix ? fixP : failP, 0.85, 1)})`,
                        padding: '5px 14px',
                        borderRadius: 999,
                        background: COLORS.ground,
                        border: `1.5px solid ${archCol}`,
                        color: archCol,
                        fontSize: 13.5,
                        fontWeight: 550,
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {isFix ? '✓ Clearance to the hard stop: +0.150 mm' : '↩ Clearance to the hard stop: −0.045 mm'}
                    </div>
                  )}

                  {/* Feedback Arch Pill 2 */}
                  {isFix && (
                    <div
                      style={{
                        position: 'absolute',
                        left: (xs.verify + xs.design) / 2,
                        top: Y - 144,
                        transform: `translate(-50%, -50%) scale(${mix(fixP, 0.88, 1)})`,
                        opacity: fixP,
                        padding: '5px 14px',
                        borderRadius: 999,
                        background: COLORS.ground,
                        border: `1.5px solid ${COLORS.pass}`,
                        color: COLORS.pass,
                        fontSize: 13.5,
                        fontWeight: 550,
                        whiteSpace: 'nowrap',
                      }}
                    >
                      ✓ Light level at 10 N with the firmware curve
                    </div>
                  )}

                  {/* Goal Start Gate */}
                  <div
                    style={{
                      position: 'absolute',
                      left: xs.goal - 32,
                      top: Y - 26,
                      width: 64,
                      height: 52,
                      borderRadius: '26px 12px 12px 26px',
                      background: COLORS.surface2,
                      border: `1.5px solid ${COLORS.design}`,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      color: COLORS.design,
                      fontSize: 18,
                    }}
                  >
                    ◎
                    <div style={{ position: 'absolute', top: 64, textAlign: 'center', width: 92 }}>
                      <div style={{ fontSize: 15, fontWeight: 600, color: COLORS.ink }}>Goal</div>
                      <div style={{ fontSize: 13, color: COLORS.design }}>Start</div>
                    </div>
                  </div>

                  {/* Finish / Partly ok Gate */}
                  <div
                    style={{
                      position: 'absolute',
                      left: xs.end - 32,
                      top: Y - 26,
                      width: 64,
                      height: 52,
                      borderRadius: '12px 26px 26px 12px',
                      background: COLORS.surface2,
                      border: `1.5px solid ${isFix ? COLORS.warn : COLORS.lineStrong}`,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      color: isFix ? COLORS.warn : COLORS.ink3,
                      fontSize: 18,
                    }}
                  >
                    ◐
                    <div style={{ position: 'absolute', top: 64, textAlign: 'center', width: 100 }}>
                      <div style={{ fontSize: 15, fontWeight: 600, color: COLORS.ink }}>{isFix ? 'Partly ok' : 'Finish'}</div>
                      <div style={{ fontSize: 13, color: isFix ? COLORS.warn : COLORS.ink3 }}>{isFix ? 'Review' : 'Stop'}</div>
                    </div>
                  </div>

                  {/* Exact 4 Conic-Rimmed 96px Bloub Stations */}
                  {stations.map((s) => {
                    const rim = s.fail ? COLORS.fail : s.done ? COLORS.pass : s.color;
                    return (
                      <div
                        key={s.id}
                        style={{
                          position: 'absolute',
                          left: s.x - 49,
                          top: Y - 49,
                          width: 98,
                          height: 98,
                          borderRadius: '50%',
                          background: s.active
                            ? `conic-gradient(from ${spinDeg}deg, ${rim} 0deg, ${rim} 115deg, ${COLORS.surface3} 145deg, ${COLORS.surface3} 360deg)`
                            : rim,
                          padding: 4,
                          boxSizing: 'border-box',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          boxShadow: s.fail ? `0 0 30px ${COLORS.fail}44` : s.done ? `0 0 22px ${COLORS.pass}33` : s.active ? `0 0 24px ${rim}33` : 'none',
                        }}
                      >
                        <div style={{ width: '100%', height: '100%', borderRadius: '50%', background: COLORS.surface1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                          <ExactBloub color={s.color} size={52} frame={f} seed={s.seed} mood={s.mood} />
                        </div>
                        {s.count > 1 && (
                          <span
                            style={{
                              position: 'absolute',
                              top: -2,
                              left: -4,
                              width: 24,
                              height: 24,
                              borderRadius: '50%',
                              background: COLORS.surface3,
                              border: `2px solid ${COLORS.ground}`,
                              fontFamily: TYPE.mono,
                              fontSize: 12,
                              color: COLORS.ink2,
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                            }}
                          >
                            {s.count}
                          </span>
                        )}
                        {(s.done || s.fail) && (
                          <span
                            style={{
                              position: 'absolute',
                              bottom: -2,
                              right: -2,
                              width: 24,
                              height: 24,
                              borderRadius: '50%',
                              background: s.fail ? COLORS.fail : COLORS.pass,
                              border: `2px solid ${COLORS.ground}`,
                              color: COLORS.ground,
                              fontSize: 12,
                              fontWeight: 700,
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                            }}
                          >
                            {s.fail ? '↩' : '✓'}
                          </span>
                        )}
                        <div style={{ position: 'absolute', top: 108, width: 150, textAlign: 'center' }}>
                          <div style={{ fontSize: 15.5, fontWeight: 600, color: COLORS.ink }}>{s.label}</div>
                          <div style={{ fontSize: 13, color: s.fail ? COLORS.fail : COLORS.ink3, marginTop: 2 }}>{s.sub}</div>
                        </div>
                      </div>
                    );
                  })}

                  {/* Exact Stacked Parameter Cards with uniform 24px vertical gaps & port dots locked to exact row centerlines! */}
                  {[
                    {
                      x: cardLeft.design, y: 374, w: cardW, title: 'Hand calculations', tool: 'build123d · Runout', time: '2m', status: 'pass' as const, arrive: 1,
                      rows: [
                        ['Cable window', 'none → 5.9 mm', false, true],
                        ['Case length', '98 mm', false, false],
                        ['Case width', '68 mm', false, false],
                        ['Wall', '3 mm', false, false],
                        ['Pocket gap', isFix ? '+0.150 mm' : isFail ? '−0.045 mm' : '0.000 mm', isFail, isFix],
                      ],
                      portsOut: [71, 94, 163],
                    },
                    {
                      x: cardLeft.simulate, y: 374, w: cardW, title: 'Simulate 3.3 V supply', tool: 'ngspice', time: '11s', status: 'pass' as const, arrive: cardSim1P,
                      rows: [
                        ['Min rail (30 mA)', '3.234 V', false, false],
                        ['Max rail (500 mA)', '3.388 V', false, false],
                      ],
                      portsIn: [71], portsOut: [71],
                    },
                    {
                      x: cardLeft.simulate, y: 509, w: cardW, title: 'Simulate board thermal', tool: 'SciPy', time: '16s', status: 'pass' as const, arrive: cardSim2P,
                      rows: [
                        ['Reads', 'Case length, width', false, false],
                        ['Regulator temp', `${regTemp} °C`, false, false],
                        ['Coil (L1) temp', `${coilTemp} °C`, false, false],
                      ],
                      portsIn: [94], portsOut: [94],
                    },
                    {
                      x: cardLeft.simulate, y: 667, w: cardW, title: 'Simulate case stress', tool: 'ovfem (GPU)', time: `${simSecs}s`, status: (isFail ? 'fail' : isFix ? 'pass' : 'wait') as 'pass' | 'fail' | 'wait', arrive: cardSim3P,
                      rows: [
                        ['Hard stop gap', isFix ? '+0.150 mm' : isFail ? '−0.045 mm' : 'solving…', isFail, isFix],
                        ['Lid stress (50 N)', `${lidStress} MPa`, false, false],
                      ],
                      portsIn: [71], portsOut: [71],
                    },
                    {
                      x: cardLeft.verify, y: 374, w: cardW, title: 'Verify supply & clearance', tool: 'scikit-fem', time: '32s', status: (isFix ? 'pass' : 'wait') as 'pass' | 'fail' | 'wait', arrive: cardVerP,
                      rows: [
                        ['Main board opens', '0 count', false, false],
                        ['Copper gap', '0.15 mm', false, false],
                        ['Hard-stop check', isFix ? 'Pass' : isFail ? 'Fail' : 'Waiting', isFail, isFix],
                        ['Main board size', '44 × 34 mm', false, false],
                        ['Lowest 3.3 V', '3.233 V', false, false],
                      ],
                      portsIn: [71, 94, 117], portsOut: [71],
                    },
                    {
                      x: cardLeft.audit, y: 374, w: cardW, title: 'Second opinion', tool: 'Adversarial audit', time: '4m', status: (isFix && f >= T.wfFix + 18 ? 'pass' : 'wait') as 'pass' | 'fail' | 'wait', arrive: cardAudP,
                      rows: [
                        ['Press dimmer', isFix && f >= T.wfFix + 4 ? 'Verified' : 'Queued', false, isFix && f >= T.wfFix + 4],
                        ['5 V → 3.3 V rail', isFix && f >= T.wfFix + 9 ? 'Verified' : 'Queued', false, isFix && f >= T.wfFix + 9],
                        ['3D printed case', isFix && f >= T.wfFix + 14 ? 'Verified' : 'Queued', false, isFix && f >= T.wfFix + 14],
                        ['50 N lid load', isFix && f >= T.wfFix + 18 ? 'Verified' : 'Waiting', false, isFix && f >= T.wfFix + 18],
                      ],
                      portsIn: [71],
                    },
                  ].map((c, idx) => (
                    <div
                      key={idx}
                      style={{
                        position: 'absolute',
                        left: c.x,
                        top: c.y,
                        width: c.w,
                        borderRadius: 10,
                        border: `1px solid ${c.status === 'fail' ? COLORS.fail : COLORS.lineStrong}`,
                        background: COLORS.surface1,
                        fontSize: 12.5,
                        boxShadow: softShadow(2, COLORS.ground),
                        opacity: c.arrive,
                        transform: `translateY(${mix(c.arrive, 14, 0)}px)`,
                      }}
                    >
                      {/* Port dots */}
                      {(c.portsIn ?? []).map((py) => (
                        <span key={`i${py}`} style={{ position: 'absolute', left: -4.5, top: py - 4, width: 8, height: 8, borderRadius: '50%', background: COLORS.ink, border: `1.5px solid ${COLORS.ground}` }} />
                      ))}
                      {(c.portsOut ?? []).map((py) => (
                        <span key={`o${py}`} style={{ position: 'absolute', right: -4.5, top: py - 4, width: 8, height: 8, borderRadius: '50%', background: COLORS.ink, border: `1.5px solid ${COLORS.ground}` }} />
                      ))}
                      <div style={{ padding: '10px 11px 8px', borderBottom: `1px solid ${COLORS.line}` }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                          <span style={{ fontWeight: 600, color: COLORS.ink, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.title}</span>
                          <span style={{ color: c.status === 'fail' ? COLORS.fail : c.status === 'pass' ? COLORS.pass : COLORS.ink4, fontWeight: 700 }}>
                            {c.status === 'fail' ? '✕' : c.status === 'pass' ? '✓' : '•••'}
                          </span>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 3, fontSize: 11.5, color: COLORS.ink4 }}>
                          <span>{c.tool}</span>
                          <span style={{ fontFamily: TYPE.mono }}>{c.time}</span>
                        </div>
                      </div>
                      <div style={{ padding: '6px 13px 8px 13px', display: 'flex', flexDirection: 'column', gap: 5 }}>
                        {c.rows.map(([k, v, bad, hi], rIdx) => (
                          <div key={rIdx} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                            <span style={{ color: COLORS.ink3, flexShrink: k === 'Reads' ? 0 : 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{k as string}</span>
                            <span
                              style={{
                                fontFamily: TYPE.mono,
                                fontSize: 11.5,
                                fontVariantNumeric: 'tabular-nums',
                                color: bad ? COLORS.fail : hi ? COLORS.copper2 : COLORS.ink,
                                whiteSpace: 'nowrap',
                              }}
                            >
                              {v as string}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </main>
          </div>
        </div>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 7 (f 736..806): 1:1 OpenVertical Stage Viewer + Live 9-Tile GPU Wall
// ============================================================================
export const LiveGpuWallAppScene: React.FC = () => {
  const f = useCurrentFrame(); // local frame inside <Sequence from={T.wall}>
  const len = T.wakeCube - T.wall;
  const p = at(f, 0, len, ease.inOut);
  const s = logScale(0.972, 1.008, p);
  const idle = live(f, { drift: 2.5, push: 0.005, roll: 0, start: 0, seed: 29 });

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans, overflow: 'hidden' }}>
      <div style={{ display: 'flex', flexDirection: 'column', width: 1920, height: 1080 }}>
        {/* Exact Stage.tsx Viewer tab bar */}
        <StageTabBar active="Viewer" />

        {/* Centered wrapper sized to exact active 3x3 card grid aspect (1682:1078 -> 1418x912) so toolbar & border align edge-to-edge with zero pillarbox strips! */}
        <div
          style={{
            flex: 1,
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '10px 40px 26px',
            boxSizing: 'border-box',
          }}
        >
          <div style={{ width: 1418, display: 'flex', flexDirection: 'column', gap: 10, transform: `${idle.transform} scale(${s})`, transformOrigin: '50% 50%' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 13.5, color: COLORS.ink2 }}>
              <span style={{ padding: '4px 13px', borderRadius: 999, background: COLORS.surface3, color: COLORS.ink, fontWeight: 560 }}>This run</span>
              <span style={{ padding: '4px 13px', borderRadius: 999, color: COLORS.ink3 }}>All runs</span>
              <span style={{ flex: 1 }} />
              <span style={{ display: 'flex', alignItems: 'center', gap: 7, color: COLORS.ink2 }}>
                <span style={{ width: 15, height: 15, borderRadius: 3, background: COLORS.copper, color: COLORS.ground, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 10, fontWeight: 700 }}>✓</span>
                Turn together
              </span>
              <span style={{ display: 'flex', alignItems: 'center', gap: 7, marginLeft: 12, color: COLORS.ink2 }}>
                <span style={{ width: 15, height: 15, borderRadius: 3, border: `1.5px solid ${COLORS.ink3}`, display: 'inline-block' }} />
                Same scale
              </span>
            </div>

            <div
              style={{
                width: 1418,
                height: 912,
                borderRadius: 16,
                overflow: 'hidden',
                border: `1.5px solid ${COLORS.lineStrong}`,
                background: COLORS.ground,
                boxShadow: softShadow(4, COLORS.ground),
              }}
            >
              {/* playbackRate=0.62 samples frames 0..43 strictly BEFORE the clip's 1.533s freeze; cover crops exact 118px source margins! */}
              <OffthreadVideo
                src={staticFile('footage/updated_fine_mesh_wall.mp4')}
                playbackRate={0.62}
                muted
                style={{ width: '100%', height: '100%', objectFit: 'cover' }}
              />
            </div>
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
