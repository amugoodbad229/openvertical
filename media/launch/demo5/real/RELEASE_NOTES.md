Real-time screen recording of the OpenVertical workbench doing a full engineering pass on **OV-MTC**, a bench-top multi-physics test cell — not an animated explainer. Captured at 1920×1080 from the running app with headless Chromium while a live session was driven end to end.

**The product — OV-MTC.** One compact machine that holds a sample and tests it with liquid, air, load, heat, magnetic fields, powder and drop. Its subsystems: a machined carrier / load frame, a dual-channel RC sensor board, a 14-fin cooling duct, an intake grille, a liquid path, a powder sample cell, a drop fixture and a probe suite. [PRODUCT.md](https://github.com/amugoodbad229/openvertical/blob/main/media/launch/demo5/real/PRODUCT.md) gives the architecture, the verified study behind each subsystem, and what is still system design.

**Watch:** `openvertical_full_suite_real_demo_1080p.mp4` — H.264, 1920×1080, 4:24, silent. Read `NARRATION.md` live over it (about 540 words, 3:40–3:55 at a calm 140–150 wpm).

**What happens on screen**

- **0:00 Chatbox.** “What do you want to check?” One goal is typed: design and verify the test cell — carrier, sensor board, cooling duct and grille — against a 55 °C thermal gate.
- **0:14 Run.** One click on the single-word **Run** button docks the chat into the narrow **Study brief** sidebar on the left; the workbench, live mission and run queue open on the right.
- **0:38 CAD Study — the carrier.** Orbitable STEP mounting tab, then Structural FEA, Airflow and Magnetic field on the same geometry.
- **1:13 PCB Study — the sensor board.** Dual-channel RC filter: Circuit, Placement (9 opens), Routed board (18 tracks, 0 opens, 0 violations) and Test suite (copper bridge rejected, removed trace caught).
- **1:49 Grille Study — the intake.** 100% vs 50% chord: same nine openings, half the depth, about 42% lower pressure drop.
- **2:15 Simulations.** Saved cooling, mesh-independence and fluid/particle replays.
- **2:48 Workbench, Data, Workflow.** Completed candidate comparison, recorded runs, workflow stages.
- **3:24 Verification drawer.** 13 checks, 498 assertions from the saved reference report.
- **3:52 Granular and Rigid Contact.** Dry-sand powder collapse and the Newton XPBD drop replay.

**Also attached:** `NARRATION.md`, `PRODUCT.md`, `thumbnail.jpg`, `contact_sheet.jpg`.

**Scope notes.** The recording is silent by design. The mission uses the app's two predefined cooling-duct candidates; the other tabs are the bundled saved subsystem studies. OV-MTC as one coupled assembly is the product definition — each subsystem is verified individually, but a single coupled cell simulation and a physical build have not been done yet. The 13/13 · 498/498 totals are the saved December 20, 2026 reference report; a fresh all-checks reuse rerun on December 21 passed 12/13 (Check 9 run_001 Kelvin audit reported 23 findings and 15 unconnected items locally). Source: [media/launch/demo5/real/README.md](https://github.com/amugoodbad229/openvertical/blob/main/media/launch/demo5/real/README.md).
