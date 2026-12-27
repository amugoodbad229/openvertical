// OpenVertical 2026 Launch Film — 1:1 OpenVertical App & Bklit Graphs Engine in Cinetic Remotion 4
// 1920x1080, 30 fps (1,350 frames = 45.0 s), locked to 128 BPM bed + MIT-licensed Tonette UI/cinematic SFX.
import React from 'react';
import { AbsoluteFill, OffthreadVideo, Sequence, staticFile, useCurrentFrame } from 'remotion';
import {
  CornerLine,
  Cues,
  DiveInto,
  Ground,
  GrowIris,
  Music,
  RiseLine,
  TiltLift,
  VelocityCut,
  at,
  db,
  ease,
  live,
  logScale,
} from '../../kit';
import { COLORS, JOINS, T, TONETTE, TYPE } from './tokens';
import { GeistFonts } from './ovParts';
import { BenchStartupScene, LiveGpuWallAppScene, NewGoalComposerScene, WorkflowAppScene } from './ovAppScenes';
import { LockupScene, NacaGraphsAppScene } from './ovNacaScene';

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

// Clean editorial statements on dedicated #0a0a0b graphite — NEVER blended over busy footage!
const StatementParts: React.FC = () => {
  const f = useCurrentFrame();
  const idle = live(f, { drift: 4, push: 0.009, roll: 0, start: T.stmtParts, seed: 5 });
  return (
    <AbsoluteFill style={{ background: COLORS.ground, transform: idle.transform }}>
      <RiseLine
        text="26 parts. One prompt."
        at={T.stmtParts - 6}
        gap={3}
        dur={11}
        size={80}
        weight={520}
        color={COLORS.ink}
        born={COLORS.copper}
        font={TYPE.sans}
      />
    </AbsoluteFill>
  );
};

const StatementVerify: React.FC = () => {
  const f = useCurrentFrame();
  const idle = live(f, { drift: 4, push: 0.009, roll: 0, start: T.stmtVerify, seed: 19 });
  return (
    <AbsoluteFill style={{ background: COLORS.ground, transform: idle.transform }}>
      <CornerLine
        text="Every equation. Verified."
        at={T.stmtVerify - 2}
        gap={4}
        size={76}
        weight={520}
        color={COLORS.ink}
        tint={COLORS.copper}
        mark="bracket"
        markColor={COLORS.copper}
        flash={COLORS.design}
        font={TYPE.sans}
      />
    </AbsoluteFill>
  );
};

const StatementEnd: React.FC = () => {
  const f = useCurrentFrame();
  const idle = live(f, { drift: 4, push: 0.009, roll: 0, start: T.stmtEnd, seed: 27 });
  return (
    <AbsoluteFill style={{ background: COLORS.ground, transform: idle.transform }}>
      <RiseLine
        text="One goal. Verified hardware."
        at={T.stmtEnd - 9}
        gap={3}
        dur={11}
        size={76}
        weight={520}
        color={COLORS.ink}
        born={COLORS.verify}
        font={TYPE.sans}
      />
    </AbsoluteFill>
  );
};

// Beat-locked sound design: 128 BPM bed (startFrom=6.37 lands +3 dB Bar-1 Beat-1 lift directly on T.wall=736!)
// paired with MIT-licensed Tonette UI & cinematic sound kits (https://tonette.maybepratik.com/library).
// Zero SFX on closing lockup (f >= T.lockup).
const SoundTrack: React.FC = () => {
  const cues = [
    // Beat 1: Bench cli-kit tool switches + Start click
    { at: T.benchSwitch1, ...TONETTE.select, volume: db(-16) },
    { at: T.benchSwitch2, ...TONETTE.select, volume: db(-16), rate: 1.04 },
    { at: T.benchStart, ...TONETTE.click, volume: db(-11) },
    { at: T.joinHome + 2, ...TONETTE.reelOpen, volume: db(-14) },
    // Beat 2: Natural typing ticks in exact Composer + Models popover + Reasoning slide + Send
    { at: T.home + 8, ...TONETTE.key, volume: db(-21), rate: 1.02 },
    { at: T.home + 18, ...TONETTE.key, volume: db(-22), rate: 0.96 },
    { at: T.home + 29, ...TONETTE.key, volume: db(-21), rate: 1.05 },
    { at: T.home + 40, ...TONETTE.key, volume: db(-22), rate: 0.98 },
    { at: T.home + 51, ...TONETTE.key, volume: db(-21), rate: 1.01 },
    { at: T.home + 62, ...TONETTE.key, volume: db(-22), rate: 0.95 },
    { at: T.modelsOpen, ...TONETTE.open, volume: db(-14) },
    { at: T.modelsSlide, ...TONETTE.slide, volume: db(-13) },
    { at: T.sendClick, ...TONETTE.send, volume: db(-11) },
    { at: T.joinWorkflow + 2, ...TONETTE.reelLift, volume: db(-14) },
    // Beat 3: Workflow catches -0.045 mm clearance -> resolves +0.150 mm
    { at: T.wfFail, ...TONETTE.shutter, volume: db(-11), rate: 0.92 },
    { at: T.wfFix, ...TONETTE.success, volume: db(-12) },
    { at: T.joinHardware + 2, ...TONETTE.camClick, volume: db(-12) },
    // Beat 4: 26-part Explode -> Knolling settle
    { at: T.hardware + 2, ...TONETTE.safeOpen, volume: db(-11) },
    { at: T.knollLand, ...TONETTE.blockPlace, volume: db(-12) },
    // Beat 5 -> 6: VelocityCut into PCB macro orbit
    { at: T.joinPcb, ...TONETTE.reelSlide, volume: db(-14) },
    // Beat 7: +3 dB musical lift into Live 9-Tile GPU Wall!
    { at: T.wall, ...TONETTE.reelSnap, volume: db(-11) },
    // Beat 8: Cut between 20.4M-cell cube wake & 3D wing wake
    { at: T.wakeWing, ...TONETTE.tab, volume: db(-15) },
    // Beat 9 -> 10: TiltLift into 1:1 OpenVertical NACA 0012 + Bklit UI Charts Engine
    { at: T.stmtVerify + 3, ...TONETTE.select, volume: db(-15) },
    { at: T.joinNaca + 2, ...TONETTE.reelLift, volume: db(-14) },
    { at: T.nacaPush, ...TONETTE.camClick, volume: db(-14) },
    { at: T.nacaPush + 52, ...TONETTE.check, volume: db(-14) },
    // Beat 11 -> 12: VelocityCut into magnetic 26-part snap shut (last SFX before music-only lockup!)
    { at: T.joinSnap, ...TONETTE.reelSlide, volume: db(-14) },
    { at: T.snapLatch, ...TONETTE.stamp, volume: db(-10) },
  ];

  return (
    <>
      <Music
        src="music/bed.mp3"
        startFrom={6.37}
        enterAt={12}
        fadeIn={18}
        fadeOut={54}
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

  // Hardware Explode -> Knolling continuous 3D GPU clip (472..606 = 134f <= 135f source!)
  const hardwareNode = (
    <Sequence from={T.joinHardware} durationInFrames={T.stmtParts - T.joinHardware + 1} layout="none">
      <FootagePlate
        src="footage/dimmer_explode_to_knoll.mp4"
        startFrame={0}
        endFrame={T.stmtParts - T.joinHardware + 1}
        zoomFrom={1.0}
        zoomTo={1.03}
      />
    </Sequence>
  );

  // PCB Macro 3D GPU orbit clip (662..736 = 74f <= 75f source!)
  const pcbNode = (
    <Sequence from={T.joinPcb} durationInFrames={T.wall - T.joinPcb + 1} layout="none">
      <FootagePlate
        src="footage/pcb_macro_orbit.mp4"
        startFrame={0}
        endFrame={T.wall - T.joinPcb + 1}
        zoomFrom={1.0}
        zoomTo={1.04}
      />
    </Sequence>
  );

  // Magnetic 26-part reassembly snap shut (1235..1279 = 44f <= 45f source!)
  const snapNode = (
    <Sequence from={T.joinSnap} durationInFrames={T.lockup - T.joinSnap + 1} layout="none">
      <FootagePlate
        src="footage/dimmer_snap_shut.mp4"
        startFrame={0}
        endFrame={T.lockup - T.joinSnap + 1}
        zoomFrom={1.0}
        zoomTo={1.03}
      />
    </Sequence>
  );

  let visual: React.ReactNode = null;

  if (f < T.joinWorkflow) {
    // Beats 1 -> 2: GrowIris expands cleanly from the clicked Start button on Bench.tsx into NewGoal!
    visual = (
      <GrowIris
        from={<BenchStartupScene />}
        to={<NewGoalComposerScene />}
        at={T.joinHome}
        dur={16}
        x={1328}
        y={845}
        r0={28}
        rim={COLORS.copper}
      />
    );
  } else if (f < T.joinHardware) {
    // Beats 2 -> 3: DiveInto dives pixel-exact through Composer.tsx (center 1094, 454, 840x208, r=20) with carry={0} so WorkflowAppScene stays 100% unclipped!
    visual = (
      <DiveInto
        from={<NewGoalComposerScene />}
        to={<WorkflowAppScene />}
        at={T.joinWorkflow}
        dur={18}
        box={{ x: 1094, y: 454, w: 840, h: 208, r: 20 }}
        plate={1.8}
        carry={0}
        soften={22}
      />
    );
  } else if (f < T.stmtParts) {
    // Beats 3 -> 4: GrowIris out of the emerald verified station into 3D GPU hardware Explode -> Knolling!
    visual = (
      <GrowIris
        from={<WorkflowAppScene />}
        to={hardwareNode}
        at={T.joinHardware}
        dur={10}
        x={1560}
        y={340}
        r0={46}
        rim={COLORS.pass}
      />
    );
  } else if (f < T.wall) {
    // Beats 5 -> 6: VelocityCut from "26 parts. One prompt." into 3D GPU PCB macro orbit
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
    // Beat 7: Hard beat cut on +3 dB musical drop -> 1:1 Stage Viewer + live 9-tile GPU Wall
    visual = (
      <Sequence from={T.wall} durationInFrames={T.wakeCube - T.wall} layout="none">
        <LiveGpuWallAppScene />
      </Sequence>
    );
  } else if (f < T.wakeWing) {
    // Beat 8a: Full-bleed 20.4M-cell Q-criterion turbulent GPU cube wake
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
  } else if (f < T.stmtVerify) {
    // Beat 8b: Full-bleed 3D wing turbulent GPU wake
    visual = (
      <Sequence from={T.wakeWing} durationInFrames={T.stmtVerify - T.wakeWing} layout="none">
        <FootagePlate
          src="footage/wake_wing.mp4"
          startFrame={0}
          endFrame={T.stmtVerify - T.wakeWing}
          zoomFrom={1.02}
          zoomTo={1.08}
        />
      </Sequence>
    );
  } else if (f < T.stmtEnd) {
    // Beats 9 -> 10: TiltLift from "Every equation. Verified." into 1:1 NACA 0012 Design + Bklit UI Graphs Engine!
    visual = (
      <TiltLift
        from={<StatementVerify />}
        to={<NacaGraphsAppScene />}
        at={T.joinNaca}
        dur={8}
        settle={12}
        tilt={20}
        ground={COLORS.ground}
      />
    );
  } else if (f < T.lockup) {
    // Beats 11 -> 12: VelocityCut from "One goal. Verified hardware." into magnetic 26-part snap shut
    visual = (
      <VelocityCut
        from={<StatementEnd />}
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
    // Beat 13: Closing OpenVertical BrandMark lockup (music only!)
    visual = <LockupScene />;
  }

  return (
    <AbsoluteFill>
      <GeistFonts />
      <Ground color={COLORS.ground} />
      {visual}
      <SoundTrack />
    </AbsoluteFill>
  );
};
