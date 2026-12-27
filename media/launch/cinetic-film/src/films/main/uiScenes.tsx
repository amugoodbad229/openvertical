// Pixel-accurate, interactive React rebuilds of OpenVertical's updated interface & live SVG verification evidence.
// Zero static screenshots, zero eyebrows/kickers, every element moves on exponential curves.
import React from 'react';
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from 'remotion';
import {
  Camera,
  GradientPass,
  Pointer,
  approach,
  at,
  clamp,
  ease,
  live,
  mix,
  settle,
  softShadow,
  useTyped,
} from '../../kit';
import { COLORS, MARK_PATH, T, TYPE } from './tokens';

export const OvMark: React.FC<{ size: number; color?: string }> = ({ size, color = COLORS.ink }) => (
  <svg width={size} height={size} viewBox="-3.093 -3.093 206.186 206.186" fill="none" style={{ display: 'block', flexShrink: 0 }}>
    <path fill={color} fillRule="evenodd" clipRule="evenodd" d={MARK_PATH} />
  </svg>
);

// Authentic OpenVertical Bloub stage character (matching ui/src/lib/bots.ts geometry and moods)
const Bloub: React.FC<{ color: string; size: number; frame: number; phase: number; mood: 'idle' | 'work' | 'oops' | 'done' }> = ({
  color,
  size,
  frame,
  phase,
  mood,
}) => {
  const t = frame / 30 + phase;
  const bobY = mood === 'work' ? -Math.abs(Math.sin(t * 7.2)) * 3.5 : Math.sin(t * 2.5) * 1.6;
  const scaleY = mood === 'work' ? 1 + 0.05 * Math.sin(t * 7.2) : 1 + 0.025 * Math.sin(t * 2.5);
  const blink = (t * 0.9 + phase) % 3.2 > 3.04 ? 0.15 : 1;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      style={{ display: 'block', transform: `translateY(${bobY}px) scaleY(${scaleY})`, transformOrigin: '50% 85%' }}
    >
      <defs>
        <linearGradient id={`blb-${color.slice(1)}-${phase}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#ffffff" stopOpacity="0.28" />
          <stop offset="55%" stopColor={color} stopOpacity="0" />
          <stop offset="100%" stopColor="#000000" stopOpacity="0.24" />
        </linearGradient>
      </defs>
      {/* Bloub silhouette */}
      <path
        d="M24 8 C31.5 8 34.5 14 36.2 24 C37.8 33 38.8 37.5 34.5 39.8 C30.5 41.8 17.5 41.8 13.5 39.8 C9.2 37.5 10.2 33 11.8 24 C13.5 14 16.5 8 24 8 Z"
        fill={color}
      />
      <path
        d="M24 8 C31.5 8 34.5 14 36.2 24 C37.8 33 38.8 37.5 34.5 39.8 C30.5 41.8 17.5 41.8 13.5 39.8 C9.2 37.5 10.2 33 11.8 24 C13.5 14 16.5 8 24 8 Z"
        fill={`url(#blb-${color.slice(1)}-${phase})`}
      />
      {/* Eyes */}
      {mood === 'done' ? (
        <g stroke="#0a0a0b" strokeWidth="2.6" strokeLinecap="round" fill="none">
          <path d="M17 22 Q19.5 18.5 22 22" />
          <path d="M26 22 Q28.5 18.5 31 22" />
        </g>
      ) : mood === 'oops' ? (
        <g>
          <circle cx="19.5" cy="21" r="2.7" fill="#0a0a0b" />
          <circle cx="28.5" cy="21" r="2.7" fill="#0a0a0b" />
          <path d="M21.5 27.5 Q24 25 26.5 27.5" stroke="#0a0a0b" strokeWidth="2.1" strokeLinecap="round" fill="none" />
        </g>
      ) : (
        <g transform={`translate(0, ${21 * (1 - blink)}) scale(1, ${blink})`}>
          <ellipse cx="19.5" cy="21" rx="2.3" ry="3.2" fill="#0a0a0b" />
          <ellipse cx="28.5" cy="21" rx="2.3" ry="3.2" fill="#0a0a0b" />
          <circle cx="20.3" cy="19.8" r="0.85" fill="#ffffff" />
          <circle cx="29.3" cy="19.8" r="0.85" fill="#ffffff" />
        </g>
      )}
    </svg>
  );
};

// ============================================================================
// BEAT 1 (f 0..112): Updated OpenVertical Goal Composer + Live GPU Bench Pill
// ============================================================================
export const GoalPromptScene: React.FC = () => {
  const f = useCurrentFrame();
  const prefix = 'Desk press dimmer: force touch pad, 5 V to 3.3 V ';
  const tail = 'board, printed case';
  // Believable 16.5 cps completion of the goal prompt starting already in progress at frame 0
  const { shown } = useTyped(tail, 2, 16.5);
  const fullText = prefix + shown;

  const pressed = at(f, T.sendClick - 2, 3, ease.out) - at(f, T.sendClick + 1, 7, ease.out);
  const sent = f >= T.sendClick;
  const idle = live(f, { drift: 4, push: 0.008, roll: 0.06, start: 0, seed: 3 });

  // Send button coordinates inside the 1180x284 Composer centered at (960, 560)
  const btnX = 960 + 590 - 48;
  const btnY = 560 + 142 - 48;

  // Animated cli-kit live dots in the top hardware bar (matching updated Bench.tsx)
  const dots = Array.from({ length: 14 }, (_, i) => {
    const wave = 0.55 + 0.45 * Math.sin(f * 0.22 - i * 0.55);
    return wave;
  });

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      <Camera
        keys={[
          { f: 0, x: 0, y: 14, zoom: 0.94, rx: 2.5, ry: -1.0 },
          { f: 64, x: -8, y: 4, zoom: 0.99, rx: 0.6, ry: -0.2, curve: ease.glide },
          { f: T.joinLoop - 2, x: 0, y: 0, zoom: 1.0, rx: 0, ry: 0, curve: ease.out },
        ]}
      >
        {/* Top minimal OpenVertical header bar matching live app */}
        <div
          style={{
            position: 'absolute',
            left: 370,
            top: 296,
            width: 1180,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            transform: idle.transform,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            <OvMark size={34} color={COLORS.ink} />
            <span style={{ fontSize: 28, fontWeight: 540, letterSpacing: '-0.025em', color: COLORS.ink }}>
              OpenVertical
            </span>
          </div>
          {/* Updated GPU + 21/21 Toolbox status pill from Bench.tsx */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 14,
              padding: '9px 18px',
              borderRadius: 999,
              background: COLORS.surface1,
              border: `1px solid ${COLORS.line}`,
              fontSize: 18,
              color: COLORS.ink2,
            }}
          >
            <div style={{ display: 'flex', gap: 3, alignItems: 'center' }}>
              {dots.slice(0, 6).map((w, i) => (
                <span
                  key={i}
                  style={{
                    width: 5,
                    height: Math.round(6 + w * 10),
                    borderRadius: 2,
                    background: COLORS.pass,
                    opacity: 0.45 + 0.55 * w,
                  }}
                />
              ))}
            </div>
            <span style={{ color: COLORS.ink, fontWeight: 500 }}>RTX 3060 GPU</span>
            <span style={{ color: COLORS.lineStrong }}>·</span>
            <span style={{ color: COLORS.pass }}>21/21 ready</span>
          </div>
        </div>

        {/* Pixel-accurate rebuilt OpenVertical Composer card (ui/src/components/studio/Composer.tsx) */}
        <div
          style={{
            position: 'absolute',
            left: 370,
            top: 418,
            width: 1180,
            height: 284,
            borderRadius: 24,
            background: COLORS.surface1,
            border: `1.5px solid ${sent ? COLORS.accent : COLORS.lineStrong}`,
            boxShadow: softShadow(5, COLORS.ground),
            padding: '34px 38px 24px',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between',
            boxSizing: 'border-box',
          }}
        >
          <div
            style={{
              fontSize: 38,
              lineHeight: 1.4,
              fontWeight: 440,
              letterSpacing: '-0.018em',
              color: COLORS.ink,
              minHeight: 112,
            }}
          >
            <span>{fullText}</span>
            {!sent && (
              <span
                style={{
                  display: 'inline-block',
                  width: 3,
                  height: 36,
                  marginLeft: 4,
                  verticalAlign: '-5px',
                  borderRadius: 2,
                  background: COLORS.accent,
                  opacity: Math.sin(f * 0.35) > -0.2 ? 1 : 0.25,
                }}
              />
            )}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 10,
                  padding: '8px 16px',
                  borderRadius: 999,
                  background: COLORS.surface2,
                  border: `1px solid ${COLORS.line}`,
                  fontSize: 18,
                  color: COLORS.ink2,
                }}
              >
                <span style={{ width: 9, height: 9, borderRadius: '50%', background: COLORS.design }} />
                <span>CAD + PCB + GPU Physics</span>
              </div>
              <div
                style={{
                  padding: '8px 16px',
                  borderRadius: 999,
                  background: COLORS.surface2,
                  border: `1px solid ${COLORS.line}`,
                  fontSize: 18,
                  color: COLORS.ink3,
                }}
              >
                100 × 70 × 30 mm · 85 °C · 50 N
              </div>
            </div>

            {/* Real circular white ArrowUp Send button */}
            <div
              style={{
                width: 56,
                height: 56,
                borderRadius: '50%',
                background: sent ? COLORS.accent : COLORS.ink,
                color: COLORS.ground,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                transform: `scale(${1 - pressed * 0.14})`,
                boxShadow: sent ? `0 0 28px ${COLORS.accent}66` : 'none',
              }}
            >
              <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 19V5" />
                <path d="M5 12l7-7 7 7" />
              </svg>
            </div>
          </div>
        </div>

        {/* Crafted arcing Cinetic Pointer pressing Send */}
        <Pointer
          start={44}
          exitAt={88}
          size={64}
          clicks={[T.sendClick]}
          keys={[
            { f: 44, x: 1180, y: 780 },
            { f: T.sendClick - 2, x: btnX, y: btnY },
            { f: T.sendClick + 10, x: btnX + 8, y: btnY + 6 },
          ]}
        />
      </Camera>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 2 (f 112..308): Updated Live Bloub Workflow — Catches -0.045 mm -> Fixes +0.150 mm
// ============================================================================
export const ClosedLoopScene: React.FC = () => {
  const f = useCurrentFrame();
  const isFailed = f >= T.loopFail && f < T.loopFix;
  const isFixed = f >= T.loopFix;
  const failP = approach(f, T.loopFail, 5);
  const fixP = approach(f, T.loopFix, 6);
  const enterP = settle(f, T.loop, 8);

  // Stage coordinates in 1920x1080 world
  const Y = 415;
  const stages = [
    {
      id: 'design',
      label: 'Design',
      x: 490,
      color: COLORS.design,
      phase: 0,
      mood: (isFailed ? 'work' : isFixed ? 'done' : f < 148 ? 'work' : 'done') as 'idle' | 'work' | 'oops' | 'done',
      sub: isFixed ? 'Round 2 · +0.195 mm' : isFailed ? 'Adjusting pocket' : '98 × 68 × 24 mm',
      ringDone: f >= 145 && !isFailed,
      ringFail: false,
      count: isFixed || isFailed ? 2 : 1,
    },
    {
      id: 'simulate',
      label: 'Simulate',
      x: 805,
      color: COLORS.simulate,
      phase: 1.4,
      mood: (isFailed ? 'oops' : isFixed ? 'done' : f >= 145 ? 'work' : 'idle') as 'idle' | 'work' | 'oops' | 'done',
      sub: isFailed ? '−0.045 mm clash' : isFixed ? '61 of 61 pass' : 'GPU stress & heat',
      ringDone: isFixed,
      ringFail: isFailed,
      count: isFixed ? 2 : 1,
    },
    {
      id: 'verify',
      label: 'Verify',
      x: 1120,
      color: COLORS.verify,
      phase: 2.7,
      mood: (isFixed ? 'done' : 'idle') as 'idle' | 'work' | 'oops' | 'done',
      sub: isFixed ? '45 checks pass' : 'Waiting for fix',
      ringDone: isFixed && f >= T.loopFix + 14,
      ringFail: false,
      count: 1,
    },
    {
      id: 'audit',
      label: 'Audit',
      x: 1435,
      color: COLORS.audit,
      phase: 3.9,
      mood: (isFixed && f >= T.loopFix + 22 ? 'done' : 'idle') as 'idle' | 'work' | 'oops' | 'done',
      sub: isFixed && f >= T.loopFix + 22 ? '7 of 7 accepted' : 'Second opinion',
      ringDone: isFixed && f >= T.loopFix + 22,
      ringFail: false,
      count: 1,
    },
  ];

  // Return feedback arch from Simulate (805) back to Design (490)
  const archPath = `M 768 ${Y - 46} C 768 ${Y - 178}, 527 ${Y - 178}, 527 ${Y - 46}`;
  const archLen = 490;
  const archDraw = isFailed || isFixed ? clamp(approach(f, T.loopFail, 5) * 1.12, 0, 1) : 0;
  const archColor = isFixed ? COLORS.pass : COLORS.fail;

  // Moving signal dot along forward pipes
  const pkt1 = ((f - T.loop) * 0.045) % 1;
  const idle = live(f, { drift: 3, push: 0.004, roll: 0.04, start: T.loop, seed: 11 });

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      {/* Composed camera keeps all nodes, feedback arch, and parameter cards cleanly inside safe margins */}
      <Camera
        keys={[
          { f: T.loop, x: 52, y: 12, zoom: 1.07, rx: 2.2, ry: -1.0 },
          { f: T.loopFail - 4, x: 34, y: 10, zoom: 1.11, rx: 1.0, ry: 0, curve: ease.glide },
          { f: T.loopFail + 26, x: 64, y: 18, zoom: 1.14, rx: 0, ry: 0.8, curve: ease.inOut },
          { f: T.loopFix + 18, x: 0, y: 0, zoom: 1.02, rx: 0, ry: 0, curve: ease.soft },
          { f: T.joinHardware + 8, x: -24, y: 0, zoom: 1.05, rx: 0, ry: 0, curve: ease.glide },
        ]}
      >
        {/* Subtle dot canvas matching OpenVertical's Workflow background */}
        <div
          style={{
            position: 'absolute',
            inset: -200,
            backgroundImage: `radial-gradient(${COLORS.line} 1.5px, transparent 1.5px)`,
            backgroundSize: '32px 32px',
            opacity: 0.65,
          }}
        />

        <div style={{ position: 'absolute', inset: 0, transform: idle.transform }}>
          {/* SVG tracks, moving packets, and return feedback arch */}
          <svg width={1920} height={1080} style={{ position: 'absolute', inset: 0 }} fill="none">
            {/* Forward pipes between Goal (250), Design (490), Simulate (805), Verify (1120), Audit (1435), Finish (1665) */}
            {[
              [286, 434, f >= T.loop],
              [546, 749, f >= 145],
              [861, 1064, isFixed],
              [1176, 1379, isFixed && f >= T.loopFix + 12],
              [1491, 1626, isFixed && f >= T.loopFix + 22],
            ].map(([x1, x2, lit], idx) => (
              <g key={idx}>
                <rect x={x1 as number} y={Y - 4} width={(x2 as number) - (x1 as number)} height={8} rx={4} fill={COLORS.surface2} />
                {lit && (
                  <>
                    <rect
                      x={x1 as number}
                      y={Y - 2.5}
                      width={(x2 as number) - (x1 as number)}
                      height={5}
                      rx={2.5}
                      fill={COLORS.pass}
                      opacity={0.92}
                    />
                    <circle
                      cx={(x1 as number) + ((x2 as number) - (x1 as number)) * ((pkt1 + idx * 0.23) % 1)}
                      cy={Y}
                      r={4.5}
                      fill={COLORS.ink}
                    />
                  </>
                )}
              </g>
            ))}

            {/* Curved return arch: Simulate -> Design */}
            {archDraw > 0.01 && (
              <g>
                <path
                  d={archPath}
                  stroke={archColor}
                  strokeWidth={3.5}
                  strokeLinecap="round"
                  strokeDasharray={archLen}
                  strokeDashoffset={archLen * (1 - archDraw)}
                />
                {archDraw > 0.85 && (
                  <path
                    d="M -7 -8 L 0 0 L 7 -8"
                    transform={`translate(527, ${Y - 46})`}
                    stroke={archColor}
                    strokeWidth={3.5}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                )}
              </g>
            )}
          </svg>

          {/* Feedback arch pill: switches cleanly from red "-0.045 mm clearance" to emerald "+0.150 mm fixed" */}
          {(isFailed || isFixed) && (
            <div
              style={{
                position: 'absolute',
                left: 648,
                top: Y - 148,
                transform: `translate(-50%, -50%) scale(${mix(isFixed ? fixP : failP, 0.84, 1)})`,
                padding: '10px 22px',
                borderRadius: 999,
                background: COLORS.ground,
                border: `2px solid ${archColor}`,
                color: archColor,
                fontSize: 22,
                fontWeight: 560,
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                boxShadow: `0 8px 30px -10px ${archColor}55`,
                whiteSpace: 'nowrap',
              }}
            >
              <span>{isFixed ? '✓' : '↩'}</span>
              <span>{isFixed ? 'Hard-stop clearance: +0.150 mm' : 'Hard-stop clearance: −0.045 mm'}</span>
            </div>
          )}

          {/* Sculptural Goal Start Node */}
          <div
            style={{
              position: 'absolute',
              left: 218,
              top: Y - 30,
              width: 72,
              height: 60,
              borderRadius: '30px 14px 14px 30px',
              background: COLORS.surface2,
              border: `2px solid ${COLORS.design}`,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: COLORS.design,
              fontSize: 22,
              fontWeight: 600,
              opacity: enterP,
            }}
          >
            ◎
            <span
              style={{
                position: 'absolute',
                top: 74,
                fontSize: 20,
                fontWeight: 600,
                color: COLORS.ink,
              }}
            >
              Goal
            </span>
          </div>

          {/* Sculptural Finish / Verified Node */}
          <div
            style={{
              position: 'absolute',
              left: 1628,
              top: Y - 30,
              width: 72,
              height: 60,
              borderRadius: '14px 30px 30px 14px',
              background: COLORS.surface2,
              border: `2px solid ${isFixed && f >= T.loopFix + 22 ? COLORS.pass : COLORS.lineStrong}`,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: isFixed && f >= T.loopFix + 22 ? COLORS.pass : COLORS.ink3,
              fontSize: 24,
              fontWeight: 700,
              boxShadow: isFixed && f >= T.loopFix + 22 ? `0 0 32px ${COLORS.pass}55` : 'none',
            }}
          >
            {isFixed && f >= T.loopFix + 22 ? '✓' : '⬡'}
            <span
              style={{
                position: 'absolute',
                top: 74,
                fontSize: 20,
                fontWeight: 600,
                color: isFixed && f >= T.loopFix + 22 ? COLORS.pass : COLORS.ink,
              }}
            >
              Verified
            </span>
          </div>

          {/* Four OpenVertical Bloub Stage Discs */}
          {stages.map((s) => {
            const borderCol = s.ringFail ? COLORS.fail : s.ringDone ? COLORS.pass : s.color;
            return (
              <div
                key={s.id}
                style={{
                  position: 'absolute',
                  left: s.x - 56,
                  top: Y - 56,
                  width: 112,
                  height: 112,
                  borderRadius: '50%',
                  background: COLORS.surface1,
                  border: `4px solid ${borderCol}`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  boxShadow: s.ringFail
                    ? `0 0 36px ${COLORS.fail}44`
                    : s.ringDone
                      ? `0 0 28px ${COLORS.pass}33`
                      : softShadow(3, COLORS.ground),
                }}
              >
                <Bloub color={s.color} size={62} frame={f} phase={s.phase} mood={s.mood} />
                {/* Round counter pill moved to upper-left rim so returning feedback arch arrowhead lands completely unobstructed */}
                {s.count > 1 && (
                  <div
                    style={{
                      position: 'absolute',
                      top: -4,
                      left: -4,
                      width: 28,
                      height: 28,
                      borderRadius: '50%',
                      background: COLORS.surface3,
                      border: `2px solid ${COLORS.ground}`,
                      color: COLORS.ink,
                      fontSize: 14,
                      fontWeight: 600,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    {s.count}
                  </div>
                )}
                {/* Stage label & live status below disc */}
                <div
                  style={{
                    position: 'absolute',
                    top: 124,
                    width: 220,
                    textAlign: 'center',
                  }}
                >
                  <div style={{ fontSize: 23, fontWeight: 600, color: COLORS.ink }}>{s.label}</div>
                  <div
                    style={{
                      marginTop: 4,
                      fontSize: 17,
                      fontWeight: 500,
                      color: s.ringFail ? COLORS.fail : s.ringDone ? COLORS.pass : COLORS.ink3,
                    }}
                  >
                    {s.sub}
                  </div>
                </div>
              </div>
            );
          })}

          {/* Crisp measured parameter cards underneath matching updated app-workflow-updated.png */}
          <div
            style={{
              position: 'absolute',
              left: 335,
              top: 635,
              width: 1250,
              display: 'grid',
              gridTemplateColumns: 'repeat(4, 1fr)',
              gap: 20,
              opacity: approach(f, T.loop + 10, 6),
              transform: `translateY(${mix(approach(f, T.loop + 10, 6), 24, 0)}px)`,
            }}
          >
            {[
              {
                title: 'Parametric CAD',
                tool: 'build123d · Runout',
                rows: [
                  ['Enclosure', '98 × 68 × 24 mm', false],
                  ['Pocket gap', isFixed ? '+0.150 mm' : isFailed ? '−0.045 mm' : '0.000 mm', isFailed],
                  ['Wall thickness', '3.0 mm', false],
                ],
                ok: !isFailed,
              },
              {
                title: 'GPU Stress & Heat',
                tool: 'ovfem (GPU) · ngspice',
                rows: [
                  ['3.3 V rail', '3.234 – 3.388 V', false],
                  ['Regulator temp', '44.17 °C', false],
                  ['50 N lid stress', '8.03 MPa', false],
                ],
                ok: !isFailed,
              },
              {
                title: 'Automated Checks',
                tool: '45 automated · 4 bench',
                rows: [
                  ['Unconnected nets', '0 opens', false],
                  ['Copper clearance', '0.15 mm', false],
                  ['Hard-stop check', isFixed ? 'Pass' : isFailed ? 'Fail' : 'Running', isFailed],
                ],
                ok: isFixed,
              },
              {
                title: 'Adversarial Audit',
                tool: 'Second agent review',
                rows: [
                  ['Requirements', isFixed ? '7 of 7' : 'Pending', false],
                  ['Physical tests', '4 flagged', false],
                  ['Verdict', isFixed ? 'Verified' : 'Waiting', false],
                ],
                ok: isFixed,
              },
            ].map((card, i) => (
              <div
                key={i}
                style={{
                  borderRadius: 14,
                  background: COLORS.surface1,
                  border: `1.5px solid ${isFailed && i <= 2 ? COLORS.fail : card.ok && isFixed ? COLORS.lineStrong : COLORS.line}`,
                  padding: '16px 18px',
                  boxShadow: softShadow(3, COLORS.ground),
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                  <span style={{ fontSize: 18, fontWeight: 600, color: COLORS.ink }}>{card.title}</span>
                  <span
                    style={{
                      fontSize: 15,
                      fontWeight: 700,
                      color: isFailed && i === 1 ? COLORS.fail : card.ok ? COLORS.pass : COLORS.ink3,
                    }}
                  >
                    {isFailed && i === 1 ? '✕' : card.ok ? '✓' : '•••'}
                  </span>
                </div>
                <div style={{ fontSize: 14, color: COLORS.ink3, marginBottom: 12 }}>{card.tool}</div>
                <div style={{ borderTop: `1px solid ${COLORS.line}`, paddingTop: 10, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {card.rows.map(([k, v, bad], rIdx) => (
                    <div key={rIdx} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 15 }}>
                      <span style={{ color: COLORS.ink3 }}>{k as string}</span>
                      <span
                        style={{
                          fontWeight: 560,
                          fontVariantNumeric: 'tabular-nums',
                          color: bad ? COLORS.fail : isFixed && (v === '+0.150 mm' || v === 'Pass' || v === 'Verified') ? COLORS.pass : COLORS.ink,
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
      </Camera>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 9 (f 814..955): Live Animated Vector NACA 0012 Verification Stage
// Real numbers from benchmarks/validation/airfoil_followup.json — ZERO static PNG!
// ============================================================================
const GCI_ROWS = [
  { alpha: '2.06°', lift: 0.29, drag: 1.27, dragPass: true },
  { alpha: '4.02°', lift: 0.36, drag: 1.87, dragPass: false },
  { alpha: '6.14°', lift: 0.45, drag: 3.38, dragPass: false },
  { alpha: '8.11°', lift: 0.56, drag: 5.05, dragPass: false },
  { alpha: '10.12°', lift: 0.72, drag: 6.79, dragPass: false },
];

export const VerificationVectorScene: React.FC = () => {
  const f = useCurrentFrame();
  // Smooth continuous reveal: all 5 equation curves finish cleanly together while 3-grid GCI bars + matching values count up
  // Start drawing curves as TiltLift lands so axes are immediately alive across the join
  const drawP = settle(f, T.joinVerify + 6, 16);
  const idle = live(f, { drift: 5, push: 0.012, roll: 0.06, start: T.verify, seed: 29 });

  // Clean SVG residual trajectories (x = 68..685 leaving room for crisp log10 y-axis labels on left)
  const baselinePath = 'M 68 52 L 122 74 L 176 68 L 230 82 L 284 72 L 338 48 L 392 76 L 446 70 L 500 84 L 554 76 L 608 80';
  const rhoPath = 'M 68 96 C 130 94, 168 172, 270 198 C 398 228, 540 264, 684 300';
  const momPath = 'M 68 102 C 132 104, 172 182, 276 208 C 402 238, 542 272, 684 307';
  const engPath = 'M 68 86 C 128 88, 166 164, 268 190 C 396 220, 538 258, 684 294';
  const nuPath = 'M 68 190 C 110 218, 138 178, 186 218 C 296 250, 486 318, 684 374';

  const maxGci = 7.6;
  const gateX = (1.5 / maxGci) * 100;

  return (
    <AbsoluteFill style={{ background: COLORS.ground, fontFamily: TYPE.sans }}>
      <Camera
        keys={[
          { f: T.verify, x: 38, y: 6, zoom: 1.03, rx: 1.2, ry: -0.6 },
          { f: T.verify + 38, x: 8, y: 0, zoom: 1.045, rx: 0.3, ry: 0, curve: ease.glide },
          { f: T.joinSnap + 18, x: -56, y: -6, zoom: 1.005, rx: 0, ry: 0.7, curve: ease.glide },
        ]}
      >
        <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center' }}>
          <div
            style={{
              width: 1620,
              height: 850,
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              transform: idle.transform,
              boxSizing: 'border-box',
            }}
          >
            {/* Top clean summary header — strictly within 8% safe margins */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 24 }}>
              <div style={{ fontSize: 42, fontWeight: 540, letterSpacing: '-0.025em', color: COLORS.ink }}>
                Every pass and every miss stays visible
              </div>
              <div style={{ fontSize: 21, color: COLORS.ink2, fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}>
                NACA 0012 · 15/15 converged · 0/15 pressure flags
              </div>
            </div>

            {/* Two crisp side-by-side animated vector panels with IDENTICAL 28px/30px padding & aligned headers/legends */}
            <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 40, flex: 1, minHeight: 0, marginTop: 34 }}>
              {/* LEFT: 5-Equation Residual Drop */}
              <div
                style={{
                  minWidth: 0,
                  background: COLORS.surface1,
                  border: `1px solid ${COLORS.line}`,
                  borderRadius: 20,
                  padding: '28px 30px',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  boxShadow: softShadow(4, COLORS.ground),
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', height: 32 }}>
                  <span style={{ fontSize: 23, fontWeight: 560, color: COLORS.ink }}>Five governing equations</span>
                  <span style={{ fontSize: 21, fontWeight: 600, color: COLORS.pass, fontVariantNumeric: 'tabular-nums' }}>
                    7.27 decades drop
                  </span>
                </div>

                <svg viewBox="0 0 700 415" preserveAspectRatio="xMidYMid meet" style={{ width: '100%', flex: 1, minHeight: 0, margin: '18px 0', display: 'block' }}>
                  {[
                    [62, '−4'],
                    [156, '−8'],
                    [250, '−12'],
                    [344, '−16'],
                  ].map(([gy, lbl], idx) => (
                    <g key={idx}>
                      <line x1="68" y1={gy as number} x2="688" y2={gy as number} stroke={COLORS.line} strokeWidth="1.2" strokeDasharray="4 6" />
                      <text x="54" y={(gy as number) + 6} textAnchor="end" fill={COLORS.ink3} fontSize="16" fontFamily={TYPE.sans}>
                        {lbl as string}
                      </text>
                    </g>
                  ))}
                  <text x="16" y="210" fill={COLORS.ink3} fontSize="15" fontFamily={TYPE.sans} transform="rotate(-90 16 210)" textAnchor="middle">
                    log₁₀ RMS residual
                  </text>
                  <text x="378" y="406" fill={COLORS.ink3} fontSize="15" fontFamily={TYPE.sans} textAnchor="middle">
                    Solver iterations (0 → 1,475)
                  </text>

                  {/* Old stalled baseline */}
                  <path
                    d={baselinePath}
                    fill="none"
                    stroke={COLORS.ink3}
                    strokeWidth="2.4"
                    strokeDasharray="8 7"
                    opacity={0.78 * clamp(drawP * 1.8, 0, 1)}
                  />
                  <text x="684" y="34" textAnchor="end" fill={COLORS.ink2} fontSize="17" fontFamily={TYPE.sans} opacity={clamp(drawP * 1.5, 0, 1)}>
                    Old baseline stalled (0/15)
                  </text>

                  {/* Five stabilized equations drawing cleanly together to the right edge */}
                  {[
                    { d: engPath, c: COLORS.simulate, w: 3.0 },
                    { d: rhoPath, c: COLORS.design, w: 3.8 },
                    { d: momPath, c: COLORS.verify, w: 2.8 },
                    { d: nuPath, c: COLORS.audit, w: 3.8 },
                  ].map((curve, idx) => (
                    <path
                      key={idx}
                      d={curve.d}
                      fill="none"
                      stroke={curve.c}
                      strokeWidth={curve.w}
                      strokeLinecap="round"
                      pathLength={1}
                      strokeDasharray="1"
                      strokeDashoffset={1 - clamp(drawP * 1.08, 0, 1)}
                    />
                  ))}
                </svg>

                <div style={{ display: 'flex', gap: 24, fontSize: 17, color: COLORS.ink2, height: 26, alignItems: 'center' }}>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ width: 14, height: 3, background: COLORS.design }} /> Mass ρ
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ width: 14, height: 3, background: COLORS.verify }} /> Momentum
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ width: 14, height: 3, background: COLORS.simulate }} /> Energy
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ width: 14, height: 3, background: COLORS.audit }} /> Turbulence ν̃
                  </span>
                </div>
              </div>

              {/* RIGHT: 3-Grid Fine GCI vs 1.5% Gate — IDENTICAL padding/header/legend alignment, clipped gate band, live-synced numbers */}
              <div
                style={{
                  minWidth: 0,
                  background: COLORS.surface1,
                  border: `1px solid ${COLORS.line}`,
                  borderRadius: 20,
                  padding: '28px 30px',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  boxShadow: softShadow(4, COLORS.ground),
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', height: 32 }}>
                  <span style={{ fontSize: 23, fontWeight: 560, color: COLORS.ink }}>Three-grid GCI vs 1.5% gate</span>
                  <span style={{ fontSize: 19, color: COLORS.ink2 }}>5/5 lift pass · 4/5 drag miss</span>
                </div>

                {/* Isolated bar-chart plot region so the 1.5% gate band NEVER bleeds into the legend */}
                <div
                  style={{
                    position: 'relative',
                    flex: 1,
                    minHeight: 0,
                    margin: '18px 0',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-evenly',
                    overflow: 'hidden',
                  }}
                >
                  {/* 1.5% Gate vertical reference band bounded strictly to the bar track region */}
                  <div
                    style={{
                      position: 'absolute',
                      left: 96,
                      right: 92,
                      top: 8,
                      bottom: 8,
                      pointerEvents: 'none',
                    }}
                  >
                    <div
                      style={{
                        position: 'absolute',
                        left: 0,
                        width: `${gateX}%`,
                        top: 0,
                        bottom: 0,
                        background: `${COLORS.verify}16`,
                        borderRight: `2px dashed ${COLORS.verify}`,
                      }}
                    />
                  </div>

                  {GCI_ROWS.map((row, idx) => {
                    // Tight rapid stagger: all 5 bars + synced numeric readouts animate live as TiltLift lands
                    const rp = approach(f, T.joinVerify + 12 + idx * 4, 5);
                    const liftPct = (row.lift / maxGci) * 100 * rp;
                    const dragPct = (row.drag / maxGci) * 100 * rp;
                    const shownVal = row.drag * rp;
                    return (
                      <div key={row.alpha} style={{ display: 'flex', alignItems: 'center', gap: 18, position: 'relative' }}>
                        <span
                          style={{
                            width: 78,
                            fontSize: 19,
                            fontWeight: 540,
                            color: COLORS.ink2,
                            fontVariantNumeric: 'tabular-nums',
                            textAlign: 'right',
                          }}
                        >
                          {row.alpha}
                        </span>
                        <div style={{ flex: 1, height: 36, position: 'relative', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 7 }}>
                          {/* Subtle horizontal guide tracks connecting bars smoothly to far-right readouts */}
                          <div style={{ width: '100%', height: 9, borderRadius: 5, background: `${COLORS.surface2}cc`, overflow: 'hidden' }}>
                            <div style={{ height: '100%', borderRadius: 5, width: `${Math.max(0.5, liftPct)}%`, background: COLORS.design }} />
                          </div>
                          <div style={{ width: '100%', height: 11, borderRadius: 5, background: `${COLORS.surface2}cc`, overflow: 'hidden' }}>
                            <div
                              style={{
                                height: '100%',
                                borderRadius: 5,
                                width: `${Math.max(0.5, dragPct)}%`,
                                background: row.dragPass ? COLORS.pass : COLORS.fail,
                              }}
                            />
                          </div>
                        </div>
                        <span
                          style={{
                            width: 74,
                            fontSize: 19,
                            fontWeight: 600,
                            color: row.dragPass ? COLORS.pass : COLORS.fail,
                            fontVariantNumeric: 'tabular-nums',
                            opacity: clamp(rp * 1.4, 0, 1),
                          }}
                        >
                          {shownVal.toFixed(2)}%
                        </span>
                      </div>
                    );
                  })}
                </div>

                <div style={{ display: 'flex', gap: 24, fontSize: 17, color: COLORS.ink2, height: 26, alignItems: 'center' }}>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ width: 12, height: 12, borderRadius: 3, background: COLORS.design }} /> Lift GCI (5/5)
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ width: 12, height: 12, borderRadius: 3, background: COLORS.pass }} /> Drag ≤ 1.5% (1/5)
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ width: 12, height: 12, borderRadius: 3, background: COLORS.fail }} /> Drag &gt; 1.5% (4/5)
                  </span>
                </div>
              </div>
            </div>
          </div>
        </AbsoluteFill>
      </Camera>
    </AbsoluteFill>
  );
};

// ============================================================================
// BEAT 11 (f 1008..1080): Closing BrandMark Lockup (2.40 s <= 2.5 s, music only!)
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
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          transform: breath.transform,
        }}
      >
        {/* Optically centered official BrandMark + OpenVertical lockup */}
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

      {/* Luminous GradientPass sweep on closing three-word tagline (zero SFX, music rings out) */}
      <GradientPass
        text="Design. Simulate. Verify."
        at={T.lockup + 12}
        speed={1.8}
        inkAfter={12}
        inkSpeed={1.2}
        stops={[COLORS.accent, COLORS.design, COLORS.verify]}
        size={38}
        weight={450}
        color={COLORS.ink2}
        x={width / 2}
        y={height / 2 + 78}
      />
    </AbsoluteFill>
  );
};
