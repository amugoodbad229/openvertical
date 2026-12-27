# Credits & Provenance

## Sound

- Music: "Minimal Techno 02" by Alejandro Magaña (A. M.) (https://mixkit.co/free-stock-music/discover/minimal-techno-02-161/). Licence: mixkit-music-free https://mixkit.co/license/#musicFree
- Sound: "Typewriter soft click" (https://mixkit.co/free-sound-effects/click/). Licence: mixkit-sfx https://mixkit.co/license/#sfxFree
- Sound: "Interface Sounds: click 003" (https://opengameart.org/content/interface-sounds). Licence: kenney-cc0 https://creativecommons.org/publicdomain/zero/1.0/
- Sound: "Modern technology select" (https://mixkit.co/free-sound-effects/click/). Licence: mixkit-sfx https://mixkit.co/license/#sfxFree
- Sound: "Camera shutter click" (https://mixkit.co/free-sound-effects/camera/). Licence: mixkit-sfx https://mixkit.co/license/#sfxFree
- Sound: "Camera shutter hard click" (https://mixkit.co/free-sound-effects/camera/). Licence: mixkit-sfx https://mixkit.co/license/#sfxFree
- Sound: "Light impact on the ground" (https://mixkit.co/free-sound-effects/impact/?page=2). Licence: mixkit-sfx https://mixkit.co/license/#sfxFree

> Note: Audio levels, loudness normalization (`EBU R128`), true-peak headroom, and cue alignment to the single timeline `T` were verified by automated measurement (`frames.mjs check`), not by ear.

## Visual Provenance

Every piece of hardware geometry, PCB layout, GPU simulation footage, and verification data in this film originates directly from OpenVertical runs in this repository (zero stock footage, zero synthetic AI video):

- **3D GPU Path-Traced Hardware Clips (`dimmer_explode_to_knoll.mp4`, `pcb_macro_orbit.mp4`, `dimmer_snap_shut.mp4`):** Rendered on local NVIDIA RTX 3060 GPU via `scripts/render_keynote_motion.py` and OpenVertical's CUDA studio path tracer (`ovbob`) directly from the real Desk Press Dimmer `assembly.glb` (26 physical parts) and populated `pcb.glb` (`STM32G030F6Px`, `TLV62569`, `2.2 µH` inductor, USB-C, 4-pin terminal).
- **Live Fine-Mesh GPU Wall (`updated_fine_mesh_wall.mp4`):** Captured directly from the live updated OpenVertical WebGPU studio app running on local hardware (3×3 synced-camera rotating grid of fine-mesh GPU fields).
- **Turbulent GPU Vortex Wakes (`wake_cube.mp4`, `wake_wing.mp4`):** Recorded directly from OpenVertical's native cross-vendor Rust/wgpu D3Q27 cumulant LBM solver (`ovair`, 20.4M-cell Q-criterion cube wake & 3D wing wake).
- **Interactive UI & Vector Verification (`src/films/main/uiScenes.tsx`):** Rebuilt natively in React/SVG using OpenVertical's official `BrandMark` path, updated Bloub workflow states (`−0.045 mm` hard-stop clash caught and resolved to `+0.150 mm`), and exact Phase 3 NACA 0012 verification figures from `benchmarks/validation/airfoil_followup.json` (15/15 converged runs, 0/15 pressure flags, 7.27-decade residual drop, 5/5 lift GCI passes, 1/5 drag GCI pass, 4/5 drag misses shown explicitly).
