36.3-second launch showreel for OpenVertical, drawn entirely in code. No screenshots: every shot is rebuilt as vector or particle motion from the repository's own artifacts.

**Watch:** `openvertical_showreel_1080p60.mp4` — 1920×1080, 60 fps, H.264 High, 320 kbps AAC, 36.3 s.

**In the film**

- **0:00 Terminal** — real test-suite commands are typed and pass (`OK`, `Check 13 · PASS · 10/10`).
- **0:09 ECAD** — the dual-channel RC filter is routed segment by segment from its KiCad board file; a deliberate copper bridge is caught as a short and rejected.
- **0:15 FEA** — the mounting-tab mesh draws in, the 30 N load lands, and the tip deflects 0.194 mm (drawn ×11, labelled on screen).
- **0:21 Granular** — 3,989 real MPM particle positions collapse; live counters read 8.1 → 19.6 cm spread and 24.0 → 4.2 cm height.
- **0:27 Rigid contact** — the Newton XPBD drop lands on the beat: 5 contact points, 0.000 m/s residual speed.
- **0:32 Payoff** — thirteen verification tiles stamp to 13/13 · 498 assertions, then the logo.

**Score:** original 120 BPM track synthesized in the same script; picture and music read one timing table. Measured with `ffmpeg ebur128=peak=true`: −13.0 LUFS integrated, LRA 6.5 LU, true peak −1.6 dBFS. Checked by measurement and spectrogram, not by ear.

**Assets**

- `openvertical_showreel_1080p60.mp4` — master
- `thumbnail.jpg` — opening frame / feed preview
- `poster.jpg` — logo key art
- `contact_sheet.jpg` — 22-frame review sheet
- `openvertical_showreel_score.wav` — original score, 48 kHz stereo
- `spectrogram.png`, `loudness.txt` — audio checks

**Sources and method:** [media/launch/showreel/README.md](https://github.com/amugoodbad229/openvertical/blob/main/media/launch/showreel/README.md) lists every on-screen number and its source file; [SHOT_LIST.md](https://github.com/amugoodbad229/openvertical/blob/main/media/launch/showreel/SHOT_LIST.md) is the shot list on the music timeline. Rebuild with `uv run --project backend python media/launch/render_showreel.py --video` (Pillow + NumPy + ffmpeg).

This is the promotional launch film; the recorded live walkthroughs remain in the `goal-to-results` release.
