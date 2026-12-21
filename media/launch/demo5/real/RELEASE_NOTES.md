Real-time screen recording of the OpenVertical workbench doing a full engineering pass — not an animated explainer. Captured at 1920×1080 from the running app with headless Chromium while a live session was driven end to end.

**Watch:** `openvertical_full_suite_real_demo_1080p.mp4` — H.264, 1920×1080, about 4:35, silent. Read `NARRATION.md` live over it (about 600 words, 4:00–4:20 at a calm 140–150 wpm).

**What happens on screen**

- **0:00 Chatbox.** The app opens on “What do you want to check?” One goal is typed: design a quiet cooling module for a 15.9 W electronics load, split the work across PCB, structure, heat, airflow and electromagnetics, and prove it against the 55 °C thermal gate.
- **0:17 Run.** One click on the single-word **Run** button docks the chat into the narrow **Study brief** sidebar on the left. The workbench opens on the right: run plan, live mission progress, and the run queue with both candidates.
- **0:40 CAD Study.** Orbitable STEP mounting tab, then Structural FEA, Airflow and Magnetic field on the same geometry.
- **1:18 PCB Study.** Dual-channel RC filter: Circuit, Placement (9 opens), Routed board (18 tracks, 0 opens, 0 violations) and Test suite (copper bridge rejected, removed trace caught).
- **2:00 Grille Study.** 100% vs 50% chord: same nine openings, half the depth, about 42% lower pressure drop.
- **2:26 Simulations.** Saved physics replays.
- **2:58 Workbench, Data, Workflow.** Completed comparison, recorded runs, workflow stages.
- **3:36 Verification drawer.** 13 checks, 498 assertions from the saved reference report, with every assertion listed.
- **4:05 Granular and Rigid Contact.** Dry-sand MPM collapse and the Newton XPBD drop replay.

**Also attached:** `NARRATION.md` (script), `thumbnail.jpg`, `contact_sheet.jpg`.

**Notes.** The recording is silent by design. The mission uses the app's two predefined cooling-duct candidates; the other tabs are the bundled saved reference studies. The 13/13 · 498/498 totals are the saved December 20, 2026 reference report; a fresh all-checks reuse rerun on December 21 passed 12/13 (Check 9 run_001 Kelvin audit reported 23 findings and 15 unconnected items locally). Source and reproduction steps: [media/launch/demo5/real/README.md](https://github.com/amugoodbad229/openvertical/blob/main/media/launch/demo5/real/README.md).
