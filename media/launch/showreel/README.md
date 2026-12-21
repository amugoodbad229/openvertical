# OpenVertical launch showreel

A 36.3-second motion-graphics launch film for OpenVertical, drawn entirely in code. Nothing in the film is a screenshot: the terminal, PCB, FEA bracket, granular collapse, rigid-contact drop and verification payoff are rebuilt as vector and particle motion from the repository's own artifacts.

- **Master:** `openvertical_showreel_1080p60.mp4` — 1920×1080, 60 fps, H.264 High, 320 kbps AAC 48 kHz stereo, 36.3 s. Attached to the GitHub release [`showreel`](https://github.com/amugoodbad229/openvertical/releases/tag/showreel).
- **Thumbnail / opening frame:** `thumbnail.jpg` (held 0.0–0.3 s, then wiped into the live session).
- **Key art:** `poster.jpg` (logo payoff frame).
- **Review sheet:** `contact_sheet.jpg`.
- **Score:** `openvertical_showreel_score.wav`, original and synthesized in the same script. Measured with `ffmpeg -af ebur128=peak=true`: **−13.0 LUFS integrated**, LRA 6.5 LU, **true peak −1.6 dBFS** (see `loudness.txt`; `spectrogram.png` shows the risers and impacts on the cut times). Audio was checked by measurement and spectrogram, not by ear.

## How it is made

One file, `render_showreel.py`, using Pillow + NumPy and `ffmpeg` on PATH. No recorded footage, no generative video, no Scenario connector.

- **One timing source.** The `TIMING` table at the top of the script owns every cut, keystroke, sweep, impact and tile stamp. The picture functions and `build_mix()` both read it, so the `OK` blip, the PCB short, the FEA load step, the contact impact and the thirteen tile ticks land on the frame and on the beat (120 BPM, beat = 0.5 s; the 0.3 s pre-roll shifts both by the same amount).
- **Thumbnail rule.** 0.0–0.3 s is a held opening frame: the hero terminal with real commands, real outputs and the suite totals. Playback then wipes into an empty prompt and the typing starts as the music starts.
- **Palette.** Black, white and graphite; green `#40E094` always means pass; red `#FF5C5C` appears only for the deliberately injected PCB copper bridge and its rejection.
- **Music.** Original 120 BPM score synthesized in NumPy: kick, hats, clap, snare roll, bass, plucked arpeggio, pads, risers and impacts; keystroke clicks are generated from the same typing schedule as the terminal text.

## Rebuild

From the repository root (Windows fonts Consolas + Segoe UI are read from `C:/Windows/Fonts`):

```sh
uv run --project backend python media/launch/render_showreel.py --stills   # stills, contact sheet, poster, thumbnail
uv run --project backend python media/launch/render_showreel.py --audio    # score + loudness calibration
uv run --project backend python media/launch/render_showreel.py --video    # 1080p60 master with 320k AAC
```

Outputs are written to `media/launch/showreel/` and are gitignored; publish them as release assets.

## Shot list, timing and claim sources

The film is a promotional motion-graphics cut. Methodology, scope limits and source files live here, outside the film. Every number that appears on screen is listed below with where it comes from.

| # | Film time | Shot | Camera move | Signature moment | On-screen claims | Source |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 0.0–0.3 | Hero terminal (thumbnail hold) | Locked | Wipe into a live prompt on beat 1 | `Check 13 · PASS · 10/10`, `workbench smoke · PASS`, `13 / 13 engineering checks`, `498 / 498 assertions` | `runs/verification_report.json`; commands below |
| 1 | 0.3–9.3 | Terminal: typing the test suites | Slow push-in, drift toward the green outputs | `OK` pops with a drawn tick at 3.80 s; `Check 13 · PASS · 10/10` at 7.30 s | `Ran 10 tests`, `OK`, `Check 13 · PASS · 10/10` | `backend.tests.test_engineering_bench`, `test_mounting_tab_artifacts`, `test_grille_study`, `test_kelvin_power_paths` → 10 tests OK; `backend.tests.test_engineering_analyses --reuse-runs --only 13` → 10/10 assertions |
| 2 | 9.3–15.3 | ECAD: dual RC filter, routed and broken | Locked wide, 3% push; 9 px shake on the short | Copper draws segment by segment from the board file; red bridge `(5,7)→(5,12)` is caught at 13.35 s, then retracts | `32 × 24 mm · 6 footprints · 5 nets · fc 1.59 kHz`, `9 → 0 opens`, `18 track segments`, `0 violations`, `3 violations · short rejected` | `runs/pcb_filter/dual_rc.kicad_pcb` (parsed for pads and 18 segments), `summary.json`, `kelvin_drc.json`, `short_drc.json`; bridge is the negative control in `backend/studies/pcb_filter.py` |
| 3 | 15.3–21.3 | FEA: mounting-tab cantilever | Slow push toward the tip | Mesh draws wall-to-tip, stress fringe sweeps root-ward, load arrow lands at 17.80 s and the tab springs down against its ghost outline | `102,000 tetrahedra (65,280 → 102,000)`, `30.0 N reaction`, `0.194 mm tip deflection · ×11 drawn`, `mesh Δ 2.26%`, `residual 5.2e-09 N` | `runs/mounting_tab/study.json` (`fea` block). Geometry is the study's two boxes. The fringe is a qualitative cantilever-bending illustration, not the solver's element field; deflection is exaggerated ×11 and labelled |
| 4 | 21.3–27.3 | Granular: dry sand column collapse | Camera pulls back and orbits 32° as the column spreads | 3,989 real MPM particle positions collapse and glow; live width/height counters are computed from each PLY frame | `3,989 material points`, `64³ grid`, `35° friction`, `8.1 → 19.6 cm`, `24.0 → 4.2 cm`, `floor z = 0.130 m`, `all points finite · floor bound ok` | `runs/granular_study/raw/sim_*.ply` (96 frames, Warp 1.16.0 MPM), `summary.json` |
| 5 | 27.3–32.3 | Rigid contact: sphere and block drop | Slow push; 10 px vertical shake on landing | Both bodies fall in slow motion from the trace and hit at 29.80 s; green contact rings fire as the counter snaps to 5 | `sphere r 12 cm`, `block 20 cm`, `2.0 s drop`, `5 contact points`, `0.000 m/s final speed`, `0.120 / 0.100 m rest heights` | `runs/newton_contact/summary.json` (Newton 1.5.1 SolverXPBD + Warp 1.20.1, CUDA; 121-row trace) |
| 6 | 32.3–36.3 | Payoff: verification tiles → logo | Locked; logo settles 1.18→1.10 scale | Thirteen ticks stamp on 16ths, counter lands on `13/13 · 498 assertions`, then the logo takes the frame | `13 / 13`, `498 assertions`, `Design. Simulate. Verify.` | `runs/verification_report.json`; logo `media/launch/source/logo_still.png` |

### Commands shown on screen

```sh
uv run --project backend python -m unittest backend.tests.test_engineering_bench backend.tests.test_mounting_tab_artifacts backend.tests.test_grille_study backend.tests.test_kelvin_power_paths
uv run --project backend python -m backend.tests.test_engineering_analyses --reuse-runs --only 13
node scripts/smoke_workbench.mjs http://127.0.0.1:5173
```

The first command is displayed soft-wrapped over five lines; the hero frame shows the second and third. Totals `13/13 checks · 498/498 assertions` are the December 20, 2026 reference run in `runs/verification_report.json`; the ten bench tests and the Check 13 rerun are separate later runs, not part of the 498.

### Scope notes

- This is the launch film, not a live walkthrough. The recorded live runs remain in the `goal-to-results` release.
- The PCB is a design and rule-checking example, not a fabrication sign-off; the cutoff is the ideal unloaded RC value.
- Granular and contact runs were executed on an RTX 3060 Laptop GPU (6 GB); the FEA figures are from the bundled study.
- Audio was verified by measurement (`ebur128=peak=true`, spectrogram), not by ear.
