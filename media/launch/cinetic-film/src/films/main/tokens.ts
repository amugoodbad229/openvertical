// OpenVertical 1:1 design tokens (exact match to ui/src/index.css), official BrandMark path,
// Tonette MIT SFX registry, and single master timeline T (45.0 s @ 30 fps = 1,350 frames).
export const COLORS = {
  ground: '#0a0a0b',
  surface0: '#0f0f11',
  surface1: '#151517',
  surface2: '#1c1c1f',
  surface3: '#27272b',
  line: '#26262a',
  lineStrong: '#3f3f46',
  ink: '#f4f4f5',
  ink2: '#c8c8cd',
  ink3: '#a1a1aa',
  ink4: '#8a8a93',
  copper: '#b4a9fa',
  copper2: '#d4ccff',
  accent: '#b4a9fa',
  design: '#6d9bff',
  simulate: '#ff9d4d',
  verify: '#45d0b0',
  audit: '#c08bff',
  pass: '#78cb9b',
  fail: '#f18d8b',
  warn: '#e2bd75',
  chalk: '#f1ede3',
  // Exact Bklit UI chart tokens from ui/src/index.css
  chart1: '#b4a9fa',
  chart2: '#7c9cb5',
  chart3: '#8fae87',
  chart4: '#c9a45a',
  chart5: '#d8d2c4',
  chartBg: '#111113',
  chartGrid: '#26262a',
  chartTooltipBg: '#1c1c1f',
} as const;

export const TYPE = {
  sans: '"OVGeist", "Inter", system-ui, -apple-system, sans-serif',
  mono: '"OVGeistMono", ui-monospace, Consolas, monospace',
} as const;

// Official OpenVertical BrandMark geometry copied verbatim from ui/src/components/BrandMark.tsx
export const MARK_PATH =
  'M 71.498 53.198 L 71.476 52.996 L 71.464 52.798 L 71.455 52.597 L 71.459 52.395 L 71.468 52.197 L 71.485 51.995 L 71.515 51.798 L 71.549 51.6 L 71.592 51.403 L 71.644 51.21 L 71.704 51.021 L 71.773 50.832 L 71.846 50.643 L 71.927 50.463 L 72.017 50.282 L 72.116 50.111 L 72.224 49.939 L 72.335 49.771 L 72.451 49.608 L 72.58 49.454 L 72.709 49.303 L 72.846 49.157 L 72.992 49.016 L 73.142 48.882 L 73.297 48.758 L 73.456 48.638 L 73.623 48.522 L 73.791 48.414 L 73.967 48.316 L 74.143 48.226 L 74.323 48.14 L 74.508 48.062 L 74.697 47.994 L 74.89 47.929 L 75.083 47.878 L 75.276 47.831 L 75.474 47.796 L 75.671 47.766 L 75.873 47.745 L 76.071 47.732 L 76.273 47.727 L 123.727 47.727 L 123.929 47.732 L 124.127 47.745 L 124.329 47.766 L 124.526 47.796 L 124.724 47.831 L 124.917 47.878 L 125.11 47.929 L 125.303 47.994 L 125.492 48.062 L 125.677 48.14 L 125.857 48.226 L 126.033 48.316 L 126.209 48.414 L 126.377 48.522 L 126.544 48.638 L 126.703 48.758 L 126.858 48.882 L 127.008 49.016 L 127.154 49.157 L 127.291 49.303 L 127.42 49.454 L 127.549 49.608 L 127.665 49.771 L 127.776 49.939 L 127.884 50.111 L 127.983 50.282 L 128.073 50.463 L 128.154 50.643 L 128.227 50.832 L 128.296 51.021 L 128.356 51.21 L 128.408 51.403 L 128.451 51.6 L 128.485 51.798 L 128.515 51.995 L 128.532 52.197 L 128.541 52.395 L 128.545 52.597 L 128.536 52.798 L 128.524 52.996 L 128.502 53.198 L 118.957 123.075 L 118.931 123.277 L 118.918 123.474 L 118.91 123.676 L 118.914 123.873 L 118.923 124.075 L 118.94 124.273 L 118.97 124.47 L 119.004 124.668 L 119.047 124.865 L 119.099 125.059 L 119.159 125.247 L 119.223 125.436 L 119.301 125.621 L 119.382 125.806 L 119.472 125.982 L 119.571 126.158 L 119.674 126.329 L 119.786 126.497 L 119.902 126.656 L 120.031 126.815 L 120.159 126.965 L 120.297 127.111 L 120.443 127.248 L 120.589 127.381 L 120.743 127.51 L 120.902 127.631 L 121.07 127.742 L 121.237 127.849 L 121.409 127.953 L 121.589 128.043 L 121.769 128.129 L 121.954 128.206 L 122.143 128.275 L 122.332 128.339 L 122.525 128.391 L 122.718 128.438 L 122.916 128.476 L 123.113 128.506 L 123.311 128.528 L 123.513 128.541 L 123.71 128.545 L 123.912 128.541 L 124.11 128.528 L 124.311 128.511 L 124.509 128.481 L 124.706 128.446 L 170.203 119.013 L 170.401 118.974 L 170.598 118.948 L 170.796 118.927 L 170.993 118.914 L 171.191 118.91 L 171.393 118.914 L 171.59 118.927 L 171.788 118.948 L 171.985 118.979 L 172.179 119.017 L 172.372 119.06 L 172.565 119.112 L 172.754 119.176 L 172.943 119.245 L 173.123 119.318 L 173.304 119.404 L 173.48 119.494 L 173.656 119.593 L 173.823 119.7 L 173.986 119.812 L 174.145 119.932 L 174.3 120.056 L 174.45 120.189 L 174.592 120.327 L 174.729 120.468 L 174.862 120.619 L 174.987 120.773 L 175.107 120.932 L 175.219 121.095 L 175.322 121.267 L 175.42 121.439 L 175.511 121.615 L 175.596 121.795 L 175.669 121.98 L 175.738 122.165 L 175.798 122.353 L 175.854 122.547 L 175.897 122.74 L 175.936 122.937 L 175.961 123.131 L 175.983 123.332 L 175.996 123.53 L 176 123.727 L 176 147.455 L 175.996 147.652 L 175.983 147.854 L 175.961 148.052 L 175.936 148.249 L 175.897 148.442 L 175.854 148.64 L 175.798 148.829 L 175.738 149.018 L 175.669 149.207 L 175.596 149.391 L 175.511 149.572 L 175.42 149.748 L 175.322 149.92 L 175.214 150.091 L 175.103 150.254 L 174.982 150.413 L 174.858 150.568 L 174.729 150.718 L 174.587 150.86 L 174.446 150.997 L 174.295 151.13 L 174.141 151.255 L 173.982 151.375 L 173.819 151.487 L 173.647 151.594 L 173.475 151.693 L 173.299 151.783 L 173.119 151.865 L 172.934 151.942 L 172.745 152.011 L 172.556 152.071 L 172.367 152.127 L 172.17 152.169 L 171.977 152.208 L 171.779 152.234 L 171.582 152.255 L 171.384 152.268 L 171.182 152.273 L 28.818 152.273 L 28.616 152.268 L 28.418 152.255 L 28.221 152.234 L 28.023 152.208 L 27.83 152.169 L 27.633 152.127 L 27.444 152.071 L 27.255 152.011 L 27.066 151.942 L 26.881 151.865 L 26.701 151.783 L 26.525 151.693 L 26.353 151.594 L 26.181 151.487 L 26.018 151.375 L 25.859 151.255 L 25.705 151.13 L 25.554 150.997 L 25.413 150.86 L 25.271 150.718 L 25.142 150.568 L 25.018 150.413 L 24.897 150.254 L 24.786 150.091 L 24.678 149.92 L 24.58 149.748 L 24.489 149.572 L 24.404 149.391 L 24.331 149.207 L 24.262 149.018 L 24.202 148.829 L 24.146 148.64 L 24.103 148.442 L 24.064 148.249 L 24.039 148.052 L 24.017 147.854 L 24.004 147.652 L 24 147.455 L 24 123.727 L 24.004 123.53 L 24.017 123.332 L 24.039 123.131 L 24.064 122.937 L 24.103 122.74 L 24.146 122.547 L 24.202 122.353 L 24.262 122.165 L 24.331 121.98 L 24.404 121.795 L 24.489 121.615 L 24.58 121.439 L 24.678 121.267 L 24.781 121.095 L 24.893 120.932 L 25.013 120.773 L 25.138 120.619 L 25.271 120.468 L 25.408 120.327 L 25.55 120.189 L 25.7 120.056 L 25.855 119.932 L 26.014 119.812 L 26.177 119.7 L 26.344 119.593 L 26.52 119.494 L 26.696 119.404 L 26.877 119.318 L 27.057 119.245 L 27.246 119.176 L 27.435 119.112 L 27.628 119.06 L 27.821 119.017 L 28.015 118.979 L 28.212 118.948 L 28.41 118.927 L 28.607 118.914 L 28.809 118.91 L 29.007 118.914 L 29.204 118.927 L 29.402 118.948 L 29.599 118.974 L 29.797 119.013 L 75.294 128.446 L 75.491 128.481 L 75.689 128.511 L 75.89 128.528 L 76.088 128.541 L 76.29 128.545 L 76.487 128.541 L 76.689 128.528 L 76.887 128.506 L 77.084 128.476 L 77.282 128.438 L 77.475 128.391 L 77.668 128.339 L 77.857 128.275 L 78.046 128.206 L 78.231 128.129 L 78.411 128.043 L 78.591 127.953 L 78.763 127.849 L 78.93 127.742 L 79.098 127.631 L 79.257 127.51 L 79.411 127.381 L 79.557 127.248 L 79.703 127.111 L 79.841 126.965 L 79.969 126.815 L 80.098 126.656 L 80.214 126.497 L 80.326 126.329 L 80.429 126.158 L 80.528 125.982 L 80.618 125.806 L 80.699 125.621 L 80.777 125.436 L 80.841 125.247 L 80.901 125.059 L 80.953 124.865 L 80.996 124.668 L 81.03 124.47 L 81.06 124.273 L 81.077 124.075 L 81.086 123.873 L 81.09 123.676 L 81.082 123.474 L 81.069 123.277 L 81.043 123.075 Z';

// MIT-licensed Tonette UI & cinematic sound cues (https://tonette.maybepratik.com/library)
export const TONETTE = {
  key: { src: 'sfx/tonette/keys/tonette-keys/sounds/key.mp3', leadMs: 0 },
  click: { src: 'sfx/tonette/halo/tonette-halo/sounds/click.mp3', leadMs: 0 },
  open: { src: 'sfx/tonette/halo/tonette-halo/sounds/open.mp3', leadMs: 0 },
  slide: { src: 'sfx/tonette/halo/tonette-halo/sounds/slide.mp3', leadMs: 0 },
  send: { src: 'sfx/tonette/halo/tonette-halo/sounds/send.mp3', leadMs: 0 },
  select: { src: 'sfx/tonette/halo/tonette-halo/sounds/select.mp3', leadMs: 0 },
  tab: { src: 'sfx/tonette/halo/tonette-halo/sounds/tab.mp3', leadMs: 0 },
  success: { src: 'sfx/tonette/halo/tonette-halo/sounds/success.mp3', leadMs: 0 },
  check: { src: 'sfx/tonette/halo/tonette-halo/sounds/check.mp3', leadMs: 0 },
  reelOpen: { src: 'sfx/tonette/reel/tonette-reel/sounds/open.mp3', leadMs: 0 },
  reelLift: { src: 'sfx/tonette/reel/tonette-reel/sounds/lift.mp3', leadMs: 0 },
  reelSlide: { src: 'sfx/tonette/reel/tonette-reel/sounds/slide.mp3', leadMs: 0 },
  reelSnap: { src: 'sfx/tonette/reel/tonette-reel/sounds/snap.mp3', leadMs: 0 },
  shutter: { src: 'sfx/tonette/camera/tonette-camera/sounds/shutter.mp3', leadMs: 0 },
  camClick: { src: 'sfx/tonette/camera/tonette-camera/sounds/click.mp3', leadMs: 0 },
  safeOpen: { src: 'sfx/tonette/things/tonette-things/sounds/safe-open.mp3', leadMs: 0 },
  blockPlace: { src: 'sfx/tonette/things/tonette-things/sounds/block-place.mp3', leadMs: 0 },
  stamp: { src: 'sfx/tonette/things/tonette-things/sounds/stamp.mp3', leadMs: 0 },
} as const;

// Single master timeline at 30 fps (1,350 frames = 45.0 s), locked to bed.mp3 (128 BPM, startFrom=6.37s).
// Every footage plate stays strictly <= source frame count so zero frames freeze;
// +3 dB Bar 1 Beat 1 musical lift lands directly on frame 736 (T.wall).
export const T = {
  open: 0,
  benchSwitch1: 38,   // cli-kit switches String World -> ovair
  benchSwitch2: 72,   // cli-kit switches ovair -> SU2 shock
  benchStart: 98,     // Pointer clicks white pill "Start"
  joinHome: 108,      // DiveInto len 16 -> lands 124
  home: 124,          // 1:1 OpenVertical NewGoal + Composer + 4 Bloubs
  modelsOpen: 196,    // Models.tsx popover springs open
  modelsSlide: 214,   // Violet Reasoning slider glides High -> Extra high
  modelsClose: 242,   // Models popover closes cleanly
  sendClick: 262,     // Pointer clicks circular white [↑] Send
  joinWorkflow: 270,  // DiveInto len 18 -> lands 288 (exact Composer bounds!)
  workflow: 288,      // 1:1 App Shell: Chat + Stage (Workflow) + live wire noodles
  wfFail: 348,        // Simulate catches coral "-0.045 mm clearance to hard stop"
  wfFix: 416,         // Round 2 resolves "+0.150 mm · 61/61 · 45/49 · 7/7"
  joinHardware: 472,  // GrowIris len 10 -> lands 482
  hardware: 482,      // 134f total (472..606 <= 135f source!) 3D GPU Explode -> SLERP Knolling
  knollLand: 590,     // 26 parts land on studio bench
  stmtParts: 606,     // Dedicated statement: "26 parts. One prompt." (56f)
  joinPcb: 662,       // VelocityCut len 11 -> lands 673 (662..736 = 74f <= 75f source!)
  pcb: 673,           // Continuous 3D GPU STM32 PCB macro orbit
  wall: 736,          // HARD BEAT CUT ON +3 dB BAR-1 LIFT: 1:1 Stage Viewer + 9-tile GPU Wall (70f of 72f)
  wakeCube: 806,      // 20.4M-cell Q-criterion turbulent cube wake (52f)
  wakeWing: 858,      // 3D wing turbulent wake (48f)
  stmtVerify: 906,    // Dedicated statement: "Every equation. Verified." (44f)
  joinNaca: 950,      // TiltLift len 20 -> lands 970
  naca: 970,          // 1:1 OpenVertical NACA 0012 Design + Real Bklit UI Graphs Engine (218f)
  nacaPush: 1068,     // Camera glides cleanly into Bklit UI Charts Engine + liquid-glass tooltips
  stmtEnd: 1188,      // Dedicated statement: "One goal. Verified hardware." (47f)
  joinSnap: 1235,     // VelocityCut len 11 -> lands 1246 (1235..1279 = 44f <= 45f source!)
  snap: 1246,         // Magnetic 26-part hardware snap shut
  snapLatch: 1261,    // Physical latch contact (last SFX!)
  lockup: 1279,       // Closing OpenVertical BrandMark lockup (71f = 2.37 s <= 2.5 s; music only!)
  end: 1350,
} as const;

export const JOINS: ({ at: number; len: number } | number)[] = [
  { at: T.joinHome, len: 16 },
  { at: T.joinWorkflow, len: 18 },
  { at: T.joinHardware, len: 10 },
  { at: T.joinPcb, len: 11 },
  T.wall,
  { at: T.joinNaca, len: 20 },
  { at: T.joinSnap, len: 11 },
  T.lockup,
];
