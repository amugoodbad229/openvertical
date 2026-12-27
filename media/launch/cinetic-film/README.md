# OpenVertical 2026 Launch Film (Cinetic / Remotion 4)

Standalone Remotion 4 launch-film package built with the Cinetic 2 motion kit (`1920×1080`, `30 fps`, `990` frames = `33.0 s`, locked to a `128 BPM` electronic music bed).

## Single Timing Source

Every beat, camera keyframe, transition join (`JOINS`), and sound cue reads its exact frame from `T` in [`src/films/main/tokens.ts`](src/films/main/tokens.ts). Visual hits and audio transients stay locked across edits.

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
node scripts/frames.mjs joins --file out/main.mp4
```

> Rendered MP4s (`out/`), third-party music/SFX (`public/music/`, `public/sfx/`), and raw GPU footage plates (`public/footage/`) are gitignored. Re-fetch licensed audio via `scripts/sfx.mjs` (sources listed in [`CREDITS.md`](CREDITS.md)) and re-render the 3D GPU clips via [`../../../scripts/render_keynote_motion.py`](../../../scripts/render_keynote_motion.py).

## Claim Sources & Methodology

- **Hardware build & closed-loop clearance catch (`−0.045 mm` → `+0.150 mm`, `26` parts, `45` automated checks pass, `4` bench checks flagged):** Desk Press Dimmer run (`assembly.glb`, `pcb.glb`, and workflow state captured from the live OpenVertical app).
- **NACA 0012 five-equation convergence & three-grid GCI (`15/15` converged, `0/15` pressure flags, `7.27`-decade drop, `5/5` lift GCI pass, `1/5` drag GCI pass, `4/5` drag GCI miss against the `1.5%` gate):** [`../../../benchmarks/validation/airfoil_followup.json`](../../../benchmarks/validation/airfoil_followup.json) and [`../../../benchmarks/AIRFOIL_FOLLOWUP.md`](../../../benchmarks/AIRFOIL_FOLLOWUP.md).
- **Full validation caveats & scope limits:** Kept outside the film in [`../../../benchmarks/VALIDATION_REPORT.md`](../../../benchmarks/VALIDATION_REPORT.md).
