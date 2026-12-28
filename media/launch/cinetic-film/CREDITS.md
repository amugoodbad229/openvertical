# Credits & Provenance

## Sound

- **Music bed:** "Minimal Techno 02" by Alejandro Magaña (A. M.) (https://mixkit.co/free-stock-music/discover/minimal-techno-02-161/). Licence: mixkit-music-free (https://mixkit.co/license/#musicFree). Fitted via `sfx.mjs fit` (`startFrom={6.37}`) so the Bar 1 `+3 dB` musical lift lands directly on frame `736` (`T.wall`).
- **UI & Cinematic Sound Effects:** **Tonette** by Pratik (https://tonette.maybepratik.com/library · https://github.com/maybepratikk/tonette), MIT Licence (https://github.com/maybepratikk/tonette/blob/main/LICENSE). Presets used: `reel` (`open`, `lift`, `slide`, `snap`), `halo` (`click`, `open`, `slide`, `send`, `select`, `tab`, `success`, `check`), `keys` (`key`), `camera` (`shutter`, `click`), and `things` (`safe-open`, `block-place`, `stamp`).

> Note: Audio levels, EBU R128 loudness normalization, true-peak headroom, and cue alignment to the single master timeline `T` were verified by automated measurement (`frames.mjs check`), not by ear.

## Visual Provenance

Every interface screen, character, dot-matrix animation, 3D hardware render, GPU flow field, and aerodynamic graph in this film is built 1:1 from OpenVertical's own codebase (`ui/src/`) and verified local runs:

- **1:1 OpenVertical UI Rebuilds (`ovParts.tsx`, `ovAppScenes.tsx`, `ovNacaScene.tsx`):** Rebuilt natively in React/SVG with OpenVertical's own `Geist Variable` / `Geist Mono Variable` fonts, official `BrandMark` geometry, `ui/public/agents/*.svg` & `ui/public/makers/*.svg` icons, `bots.ts` 3D-shaded Bloub characters (including reviewer glasses), `clikit.ts` 44×8 dot-matrix physics canvas, `Bench.tsx` startup modal, `App.tsx` `NewGoal` + `Composer.tsx` + upward-opening `Models.tsx` picker (`Claude Opus 5.6`, `GPT-6.3`, `Claude Sonnet 5.6`, `Gemini 4 Neon`, `DeepSeek V4 Pro`, violet Reasoning slider, and `Fast` switch), `Chat.tsx` + `Canvas.tsx` closed-loop workflow with curved parameter wires, `Viewer.tsx` + `Simulations.tsx` 9-tile GPU wall, and `Data.tsx` 2×3 scatter matrix + `App.tsx` right-hand `Runs` rail.
- **Real NACA 0012 Design & Verification Data (`naca0012Data.ts`):** Extracted directly from OpenVertical's saved SU2 SA-neg runs (`runs/run_ladson_low_mach02/alpha_10.12_grid_2/history.csv`, `runs/run_ladson_su2_01/alpha_10.12_grid_2/history.csv`, `runs/run_su2_tmr_verify_01/alpha_10.0_grid_2_far500/surface.csv`), `benchmarks/validation/airfoil_followup.json`, and Gregory & O'Reilly (1970, NPL R&M 3726) experimental taps (`CP_Gregory_expdata.dat`).
- **3D GPU Path-Traced Hardware Clips (`dimmer_explode_to_knoll.mp4`, `pcb_macro_orbit.mp4`, `dimmer_snap_shut.mp4`):** Rendered on local NVIDIA RTX 3060 GPU via `scripts/render_keynote_motion.py` and OpenVertical's CUDA studio path tracer (`ovbob`) from the Desk Press Dimmer `assembly.glb` (26 parts) and `pcb.glb`.
- **Live Fine-Mesh GPU Wall & Turbulent Wakes (`updated_fine_mesh_wall.mp4`, `wake_cube.mp4`, `wake_wing.mp4`):** Captured from OpenVertical's live WebGPU studio viewer and native cross-vendor Rust/wgpu D3Q27 cumulant LBM solver (`ovair`, 20.4M-cell Q-criterion cube wake & 3D wing wake).
