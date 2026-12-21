# OpenVertical showreel — shot list on the music timeline

**Format:** 1920×1080, 60 fps, 36.3 s. **Tempo:** 120 BPM (beat = 0.5 s). **Pre-roll:** 0.3 s (hero frame held; picture and score both start at 0.3 s).

**World:** a flat, graphite drafting surface with one moving light source — the scan line. Every shot is the same world in a different state: text being typed, copper being drawn, a mesh being swept, particles being released, bodies being dropped, tiles being stamped. Colour is information only: white = geometry and type, green = verified, red = a fault that the bench caught.

| # | In | Out | Beat in | Shot | Camera move | Signature moment |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 0.00 | 0.30 | — | Hero terminal (thumbnail hold) | Locked | Completed commands and green results read as the poster; at 0.30 the content wipes up and the prompt returns |
| 1 | 0.30 | 9.30 | 0 | Terminal: typing the test suites | Slow 7% push-in, drift toward the outputs | Five-line unittest command types and resolves to a large `OK` tick at 3.80 s; the Check 13 command follows and lands at 7.30 s |
| 2 | 9.30 | 15.30 | 18 | ECAD: dual RC filter | Locked wide, 3% push; 9 px shake on the short | 18 copper segments draw themselves from the board file; a red bridge is injected at 13.35 s, the frame shakes, `3 violations` flips red, the bridge retracts and the board returns to green |
| 3 | 15.30 | 21.30 | 30 | FEA: mounting-tab cantilever | Slow push toward the tip | Mesh draws wall-to-tip; the stress fringe sweeps back to the root; the 30 N arrow lands at 17.80 s and the tab springs down 44 px against a grey ghost outline |
| 4 | 21.30 | 27.30 | 42 | Granular: dry sand column | Pull-back 3100→5000 px/m and 32° orbit | 3,989 real MPM particles collapse while the live readouts count the spread up to 19.6 cm and the height down to 4.2 cm |
| 5 | 27.30 | 32.30 | 54 | Rigid contact: sphere and block drop | Slow push, slow-motion ramp into impact | Bodies fall from the recorded trace, hit at 29.80 s on the beat, rings fire and the contact counter snaps 0→5 |
| 6 | 32.30 | 36.30 | 64 | Payoff: verification tiles → logo | Locked; logo settles 1.18→1.10 | Thirteen tiles stamp on 16th notes, counter lands `13/13 · 498 assertions` at 33.55 s, the tiles lift away and the white logo takes the frame with `Design. Simulate. Verify.` |

**Score:** original, synthesized in `build_mix()`. Terminal = sub pulse, hats and keystroke clicks generated from the typing schedule. PCB = F→G→Am groove with a 16th pluck arpeggio; the short is a dissonant two-note stab. FEA = Am→F→C with a low thud on the load step. Granular = Dm→Am→F with a granular crackle layer. Contact = build, then one beat of silence after the impact at 29.80 s before the F re-entry. Payoff = A major pad, thirteen ascending blips, a second hit on the logo at 34.35 s and a 0.3 s tail.

**Verified by measurement:** −13.0 LUFS integrated, LRA 6.5 LU, true peak −1.6 dBFS, risers and impacts on the cut times in `spectrogram.png`.
