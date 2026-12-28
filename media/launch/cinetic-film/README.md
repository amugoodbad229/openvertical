# OpenVertical 2026 Launch Film (Cinetic / Remotion 4)

Standalone Remotion 4 launch-film package built with the Cinetic 2 motion kit (`1920×1080`, `30 fps`, `1,350` frames = `45.0 s`, locked to a `128 BPM` electronic music bed and MIT-licensed Tonette UI/cinematic sound effects).

Every UI screen is a 1:1 React/SVG rebuild of OpenVertical's real `ui/src/` components (`Bench.tsx`, `clikit.ts`, `App.tsx`, `Composer.tsx`, `Models.tsx`, `Chat.tsx`, `Stage.tsx`, `Canvas.tsx`, `Viewer.tsx`, `Simulations.tsx`, and `Data.tsx`) using OpenVertical's own `Geist Variable` / `Geist Mono Variable` fonts, Bloub characters, current model list (`Claude Opus 5.6`, `GPT-6.3`), and real saved NACA 0012 verification data (`naca0012Data.ts`).

## Single Timing Source

Every beat, camera keyframe, transition join (`JOINS`), and sound cue reads its exact frame from `T` in [`src/films/main/tokens.ts`](src/films/main/tokens.ts).

## Commands

Run inside `media/launch/cinetic-film/`:

```sh
npm ci
npx tsc --noEmit
node scripts/frames.mjs sheet                   # 36-frame storyboard sheet
node scripts/frames.mjs render                  # fast 960x540 motion preview
node scripts/frames.mjs check out/main-preview.mp4
node scripts/frames.mjs final                   # 1920x1080 H.264 CRF 16 + normalized AAC
node scripts/frames.mjs check out/main.mp4      # final motion, framing & loudness check
node scripts/frames.mjs joins --file out/main.mp4 --at 108+16,270+18,472+10,662+11
node scripts/frames.mjs joins --file out/main.mp4 --at 736,950+20,1235+11,1279
```

> Rendered MP4s (`out/`), third-party audio (`public/music/`, `public/sfx/`), and raw GPU footage plates (`public/footage/`) are gitignored. See [`CREDITS.md`](CREDITS.md) for all audio licenses and visual data provenance.
