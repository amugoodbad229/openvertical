# OpenVertical full-suite demo — real working capture

A real-time screen recording of the actual OpenVertical workbench, captured at 1920×1080 with headless Chromium (Playwright `recordVideo`) while the app was driven through a live session. Nothing in this cut is animated or composited: it is the running product.

**The product:** [OV-MTC](PRODUCT.md) — a bench-top multi-physics test cell (carrier, sensor board, cooling duct, intake grille, liquid path, powder cell, drop fixture and probe suite). The demo shows the workbench verifying its subsystems; PRODUCT.md maps each subsystem to its verified study and states what is still system design.

## What the recording shows

1. **Chatbox opening.** `http://127.0.0.1:8000/?new=1` opens the draft study: “What do you want to check?” One goal is typed into the chatbox — design a quiet cooling module, split the work across PCB, structure, heat, airflow and electromagnetics — and saved with the run.
2. **Chat docks left, workbench opens right.** Pressing the one-word **Run** button posts the goal to `/api/mission`. The chat becomes the narrow **Study brief** sidebar on the left (run plan, live mission progress, the saved goal in the composer at the bottom); the workbench, mission strip and run queue fill the right.
3. **CAD Study** — the mounting-tab STEP solid in the interactive viewer, then its three analyses on the same geometry: Structural FEA, Airflow and Magnetic field.
4. **PCB Study** — the dual-channel RC filter board through Circuit, Placement, Routed board and Test suite.
5. **Grille Study** — the 100% vs 50% chord ventilation comparison.
6. **Simulations** — saved physics replays.
7. **Workbench / Data / Workflow** — the completed candidate comparison, recorded runs and workflow stages.
8. **Verification drawer** — the thirteen engineering checks and their assertions.
9. **Granular** and **Rigid Contact** — the dry-sand MPM replay and the Newton XPBD drop replay.

## Files

- `openvertical_full_suite_real_demo_1080p.mp4` — the real capture (H.264, 1920×1080, silent; read [NARRATION.md](NARRATION.md) live over it).
- `NARRATION.md` — narration script, about 600 words, reads in 4:00–4:20 at 140–150 wpm.
- `PRODUCT.md` — OV-MTC system definition, architecture, subsystem-to-study map, test matrix and next build steps.
- `contact_sheet.jpg` — frames pulled from the encoded video at each stage.
- `thumbnail.jpg` — the chatbox opening frame.
- `record_session.mjs` — the Playwright script that drove the session and recorded the video.

## Reproduce the capture

```sh
# 1. serve the built workbench (backend serves the UI on port 8000)
uv run --locked --project backend uvicorn backend.server:app --host 127.0.0.1 --port 8000

# 2. in another terminal, from a folder with playwright-core installed
npm install playwright-core
node record_session.mjs        # edit OUT / executablePath at the top if needed
```

The script types the goal, clicks **Run**, then visits CAD Study (viewer, Structural FEA, Airflow, Magnetic field), PCB Study (Circuit, Placement, Routed board, Test suite), Grille Study, Simulations, Workbench, Data, Workflow, the Verification drawer, Granular and Rigid Contact on a timed schedule. Playwright writes a WebM; it is transcoded to H.264 MP4 with ffmpeg.

## UI copy change

The draft and sidebar submit buttons in `ui/src/components/MissionSidebar.tsx` were changed from “Run two candidates” to **“Run”**, and the draft helper text now reads “Write the goal. The work is split into engineering checks and run together.” The workbench itself is unchanged.

## Scope and honesty notes

- The session is live against the local backend. The mission's cooling-duct comparison uses the app's two predefined candidates (baseline and 14-fin variant); the other tabs are the saved reference studies bundled with the app.
- The recording is silent; narration is meant to be read live.
- **Verification totals:** the app header and drawer show the saved December 20, 2026 reference report — **13/13 checks, 498/498 assertions**. A fresh all-checks `--reuse-runs` rerun on December 21 passed 12 of 13: Check 9's `run_001` Kelvin audit reported 23 violations and 15 unconnected items in that local rerun. The reference report itself was not modified.
- Headless Chromium rendered the WebGL views with software GL; the on-screen content is the app's own output.
