# OpenVertical — demo kit

Everything needed to watch, narrate and understand the demo, in one folder.

| File | What it is | Length |
| --- | --- | --- |
| **openvertical_full_suite_1x.mp4** | Full real working session of the app, real time, 1920x1080, H.264, silent. | 4:24 |
| **openvertical_full_suite_1p5x.mp4** | Same session sped up 1.5x to cut waiting time. | 2:56 |
| **NARRATION.md** | Narration script for the 1.5x video (~345 words, reads in 2:25-2:40). | — |
| **PRODUCT.md** | OV-MTC product dossier: the end-to-end multi-physics test cell, its subsystems, the verified study behind each, and what is still system design. | — |
| openvertical_terminal_launch_showreel_share.mp4 | Terminal launch showreel: flat motion-graphics cut starting with typed test suites (share-size copy; master on the showreel release). | 0:36 |
| openvertical_cinematic_flat_52s.mp4 | Flat, front-facing 52-second trailer cut from the same recording — no tilted angles; title card + logo. | 0:52 |
| cinematic_flat_review.jpg | Shot-by-shot review sheet for the flat cut. | — |
| thumbnail_chatbox.jpg | Opening chatbox frame (thumbnail / poster). | — |
| contact_sheet_real_session.jpg | Contact sheet of the real session. | — |

## What the video is

- Real-time capture of the running OpenVertical workbench (headless Chromium, 1920x1080). Not animated or composited. The 1.5x file is the same capture sped up with ffmpeg.
- Opens on the chatbox "What do you want to check?"; one goal is typed and submitted with the single-word **Run** button; the chat docks into the narrow **Study brief** sidebar on the left while the workbench, CAD Study (viewer, Structural FEA, Airflow, Magnetic field), PCB Study (Circuit, Placement, Routed board, Test suite), Grille Study, Simulations, Workbench comparison, Data, Workflow, Verification drawer, Granular and Rigid Contact run on the right.
- The mission uses the app's two predefined cooling-duct candidates; the other tabs are the saved reference studies bundled with the app.
- **13/13 checks, 498/498 assertions** is the saved December 20, 2026 reference report shown in the app. A fresh all-checks reuse rerun on December 21 passed 12/13: Check 9 run_001 Kelvin audit reported 23 findings and 15 unconnected items locally. The reference report was not changed.
- OV-MTC is the product definition tying the verified subsystem studies together; a single coupled cell simulation and a physical build have not been done yet.
