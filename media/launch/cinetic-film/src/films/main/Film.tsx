// OpenVertical 2026 Launch Film — Cinetic Remotion 4 Production
// 1920x1080, 30 fps (1,080 frames = 36.0 s), locked to 128 BPM minimal electronic bed.
// Zero static screenshots, zero eyebrows/kickers, zero text blending over busy footage.
import React from 'react';
import { AbsoluteFill, OffthreadVideo, Sequence, staticFile, useCurrentFrame } from 'remotion';
import {
  Camera,
  CornerLine,
  Cues,
  DiveInto,
  Ground,
  GrowIris,
  Music,
  RiseLine,
  TiltLift,
  VelocityCut,
  db,
  ease,
  live,
  logScale,
  at,
} from '../../kit';
import { sfx } from '../../sfx';
import { COLORS, JOINS, T, TYPE } from './tokens';
import { ClosedLoopScene, GoalPromptScene, LockupScene, VerificationVectorScene } from './uiScenes';

export { JOINS };
export const LOCKUP = T.lockup;
export const duration = T.end;

const FootagePlate: React.FC<{
  src: string;
  startFrame: number;
  endFrame: number;
  zoomFrom?: number;
  zoomTo?: number;
  startFrom?: number;
}> = ({ src, startFrame, endFrame, zoomFrom = 1.0, zoomTo = 1.04, startFrom = 0 }) => {
  const f = useCurrentFrame();
  const p = at(f, startFrame, Math.max(1, endFrame - startFrame), ease.glide);
  const s = logScale(zoomFrom, zoomTo, p);
  return (
    <AbsoluteFill style={{ background: COLORS.ground, overflow: 'hidden' }}>
      <AbsoluteFill style={{ transform: `scale(${s})`, transformOrigin: '50% 50%' }}>
        <OffthreadVideo
          src={staticFile(src)}
          startFrom={startFrom}
          muted
          style={{ width: '100%', height: '100%', objectFit: 'cover' }}
        />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

// Dedicated clean editorial statement on flat #0a0a0b graphite — NEVER laid over busy imagery!
const StatementParts: React.FC = () => {
  const f = useCurrentFrame();
  const idle = live(f, { drift: 4, push: 0.008, roll: 0, start: T.stmtParts, seed: 5 });
  return (
    <AbsoluteFill style={{ background: COLORS.ground, transform: idle.transform }}>
      <RiseLine
        text="26 parts. One prompt."
        at={T.stmtParts + 1}
        gap={3}
        dur={11}
        size={82}
        weight={520}
        color={COLORS.ink}
        born={COLORS.accent}
        font={TYPE.sans}
      />
    </AbsoluteFill>
  );
};

const StatementGpu: React.FC = () => {
  const f = useCurrentFrame();
  const idle = live(f, { drift: 4, push: 0.008, roll: 0, start: T.stmtGpu, seed: 19 });
  return (
    <AbsoluteFill style={{ background: COLORS.ground, transform: idle.transform }}>
      <CornerLine
        text="Solved on your GPU."
        at={T.stmtGpu + 1}
        gap={4}
        size={78}
        weight={520}
        color={COLORS.ink}
        tint={COLORS.accent}
        mark="bracket"
        markColor={COLORS.accent}
        flash={COLORS.design}
        font={TYPE.sans}
      />
    </AbsoluteFill>
  );
};

// Live updated 9-tile (3x3) Fine-Mesh GPU Benchmarks Wall inside clean dark camera frame — generous margins, zero clipping!
const LiveGpuWallScene: React.FC = () => {
  const f = useCurrentFrame(); // local frame inside <Sequence from={T.wall}>
  const len = T.wakeCube - T.wall;
  const p = at(f, 0, len, ease.out);
  const s = logScale(0.95, 0.985, p);
  return (
    <AbsoluteFill style={{ background: COLORS.ground, overflow: 'hidden' }}>
      <Camera
        keys={[
          { f: 0, x: 0, y: 0, zoom: 0.96, rx: 1.8, ry: -1.1 },
          { f: 20, x: 0, y: 0, zoom: 0.98, rx: 0.3, ry: 0, curve: ease.out },
          { f: len, x: 0, y: 0, zoom: 1.0, rx: 0, ry: 0.4, curve: ease.glide },
        ]}
      >
        <AbsoluteFill style={{ padding: 44, boxSizing: 'border-box', transform: `scale(${s})` }}>
          <div
            style={{
              width: '100%',
              height: '100%',
              borderRadius: 18,
              overflow: 'hidden',
              border: `1px solid ${COLORS.lineStrong}`,
              background: COLORS.ground,
            }}
          >
            <OffthreadVideo
              src={staticFile('footage/updated_fine_mesh_wall.mp4')}
              muted
              style={{ width: '100%', height: '100%', objectFit: 'contain' }}
            />
          </div>
        </AbsoluteFill>
      </Camera>
    </AbsoluteFill>
  );
};

// Beat-locked sound design: minimal electronic bed (128 BPM, startFrom=11.90 lands +3 dB Bar-1 lift right on T.wall=570!)
// Zero SFX on closing lockup (music rings out naturally).
const SoundTrack: React.FC = () => {
  const cues = [
    // Subtle believable key taps matching Beat 1 typing ("board, printed case")
    { at: 6, ...sfx['mixkit-1125'], volume: db(-20), rate: 1.02 },
    { at: 14, ...sfx['mixkit-1125'], volume: db(-21), rate: 0.96 },
    { at: 23, ...sfx['mixkit-1125'], volume: db(-20), rate: 1.05 },
    { at: 32, ...sfx['mixkit-1125'], volume: db(-21), rate: 0.98 },
    { at: 41, ...sfx['mixkit-1125'], volume: db(-20), rate: 1.03 },
    { at: 50, ...sfx['mixkit-1125'], volume: db(-21), rate: 0.95 },
    // Send click -> DiveInto
    { at: T.sendClick, ...sfx['mixkit-3124'], volume: db(-13) },
    // Simulate catches -0.045 mm clearance failure
    { at: T.loopFail, ...sfx['mixkit-1133'], volume: db(-12), rate: 0.92 },
    // Round 2 fixes clearance to +0.150 mm
    { at: T.loopFix, ...sfx['kenney-interface-click_003'], volume: db(-13), rate: 1.05 },
    // Hardware explodes apart (dry mechanical latch)
    { at: T.hardware + 2, ...sfx['mixkit-1430'], volume: db(-11) },
    // 26 parts land neatly into flat knolling bench
    { at: T.knollLand, ...sfx['mixkit-2070'], volume: db(-14) },
    // Beat cut into live 12-tile Fine-Mesh GPU Wall on +3 dB lift
    { at: T.wall, ...sfx['mixkit-1133'], volume: db(-13) },
    // Beat cut from cube wake to wing wake
    { at: T.wakeWing, ...sfx['kenney-interface-click_003'], volume: db(-15) },
    // Verification curves enter
    { at: T.verify + 4, ...sfx['mixkit-3124'], volume: db(-16) },
    // Final 26-part magnetic hardware snap shut (last SFX before silent-SFX lockup)
    { at: T.snapLatch, ...sfx['mixkit-1430'], volume: db(-10.5), rate: 0.94 },
  ];

  return (
    <>
      <Music
        src="music/bed.mp3"
        startFrom={12.67}
        enterAt={12}
        fadeIn={18}
        fadeOut={48}
        volume={0.56}
        duck={[T.hardware + 2, T.snapLatch]}
        duckBy={0.35}
        breaths={[T.wall]}
        breathLen={5}
        endAt={T.end - 12}
      />
      <Cues cues={cues} />
    </>
  );
};

export const Film: React.FC = () => {
  const f = useCurrentFrame();

  // Hardware Explode -> Knolling continuous 3D GPU clip mounted at exact local frame 0
  const hardwareNode = (
    <Sequence from={T.joinHardware} durationInFrames={T.stmtParts - T.joinHardware + 2} layout="none">
      <FootagePlate
        src="footage/dimmer_explode_to_knoll.mp4"
        startFrame={0}
        endFrame={T.stmtParts - T.joinHardware + 2}
        zoomFrom={1.0}
        zoomTo={1.03}
      />
    </Sequence>
  );

  // PCB Macro 3D GPU orbit clip
  const pcbNode = (
    <Sequence from={T.joinPcb} durationInFrames={T.wall - T.joinPcb + 2} layout="none">
      <FootagePlate
        src="footage/pcb_macro_orbit.mp4"
        startFrame={0}
        endFrame={T.wall - T.joinPcb + 2}
        zoomFrom={1.0}
        zoomTo={1.04}
      />
    </Sequence>
  );

  // Magnetic Reassembly Snap Shut 3D GPU clip
  const snapNode = (
    <Sequence from={T.joinSnap} durationInFrames={T.lockup - T.joinSnap + 2} layout="none">
      <FootagePlate
        src="footage/dimmer_snap_shut.mp4"
        startFrame={0}
        endFrame={T.lockup - T.joinSnap + 2}
        zoomFrom={1.0}
        zoomTo={1.03}
      />
    </Sequence>
  );

  let visual: React.ReactNode = null;

  if (f < T.joinHardware) {
    // Beats 1 -> 2 joined by DiveInto straight into the Goal Composer card
    visual = (
      <DiveInto
        from={<GoalPromptScene />}
        to={<ClosedLoopScene />}
        at={T.joinLoop}
        dur={20}
        box={{ x: 960, y: 560, w: 1180, h: 284, r: 24 }}
        plate={1.8}
        soften={24}
      />
    );
  } else if (f < T.stmtParts) {
    // Beats 2 -> 3 joined by GrowIris expanding directly out of the verified green node into 3D hardware
    visual = (
      <GrowIris
        from={<ClosedLoopScene />}
        to={hardwareNode}
        at={T.joinHardware}
        dur={10}
        x={1555}
        y={415}
        r0={42}
        rim={COLORS.pass}
      />
    );
  } else if (f < T.wall) {
    // Beats 4 -> 5 joined by VelocityCut carrying horizontal energy into the PCB macro orbit
    visual = (
      <VelocityCut
        from={<StatementParts />}
        to={pcbNode}
        at={T.joinPcb}
        dir="left"
        dur={5}
        land={6}
        smear={10}
        ground={COLORS.ground}
      />
    );
  } else if (f < T.wakeCube) {
    // Beat 6: Live Updated 12-Tile Fine-Mesh GPU Benchmarks Wall right on the +3 dB musical lift!
    visual = (
      <Sequence from={T.wall} durationInFrames={T.wakeCube - T.wall} layout="none">
        <LiveGpuWallScene />
      </Sequence>
    );
  } else if (f < T.wakeWing) {
    // Beat 7a: Full-bleed 20.4M-cell Q-criterion turbulent GPU cube wake
    visual = (
      <Sequence from={T.wakeCube} durationInFrames={T.wakeWing - T.wakeCube} layout="none">
        <FootagePlate
          src="footage/wake_cube.mp4"
          startFrame={0}
          endFrame={T.wakeWing - T.wakeCube}
          zoomFrom={1.03}
          zoomTo={1.09}
        />
      </Sequence>
    );
  } else if (f < T.stmtGpu) {
    // Beat 7b: Full-bleed 3D wing turbulent GPU wake
    visual = (
      <Sequence from={T.wakeWing} durationInFrames={T.stmtGpu - T.wakeWing} layout="none">
        <FootagePlate
          src="footage/wake_wing.mp4"
          startFrame={0}
          endFrame={T.stmtGpu - T.wakeWing}
          zoomFrom={1.02}
          zoomTo={1.08}
        />
      </Sequence>
    );
  } else if (f < T.joinSnap) {
    // Beats 8 -> 9 joined by TiltLift lifting "Solved on your GPU." cleanly into live animated SVG verification
    visual = (
      <TiltLift
        from={<StatementGpu />}
        to={<VerificationVectorScene />}
        at={T.joinVerify}
        dur={9}
        settle={13}
        tilt={22}
        ground={COLORS.ground}
      />
    );
  } else if (f < T.lockup) {
    // Beats 9 -> 10 joined by VelocityCut into magnetic hardware snap shut
    visual = (
      <VelocityCut
        from={<VerificationVectorScene />}
        to={snapNode}
        at={T.joinSnap}
        dir="left"
        dur={5}
        land={6}
        smear={10}
        ground={COLORS.ground}
      />
    );
  } else {
    // Beat 11: Optically centered OpenVertical BrandMark lockup (music only!)
    visual = <LockupScene />;
  }

  return (
    <AbsoluteFill>
      <Ground color={COLORS.ground} />
      {visual}
      <SoundTrack />
    </AbsoluteFill>
  );
};
