# OpenVertical — submission material

Everything needed to record and submit, in one folder.

| File | What it is | Length |
| --- | --- | --- |
| **`openvertical_full_suite_1p5x.mp4`** | **Primary video to narrate.** Real working session of the app, sped up 1.5× to cut waiting time. 1920×1080, H.264, silent. | 2:56 |
| **`NARRATION.md`** | Narration script for the 1.5× video, about 345 words, reads in 2:25–2:40. | — |
| **`PRODUCT.md`** | OV-MTC product dossier: the end-to-end multi-physics test cell, its subsystems, the verified study behind each, what is still system design, next build steps. | — |
| `openvertical_cinematic_flat_52s.mp4` | Flat, front-facing 52-second trailer cut from the same recording — no tilted angles; title card + logo; original foley. Optional if you want a short clip. | 0:52 |
| `cinematic_flat_review.jpg` | Shot-by-shot review sheet for the flat cut. | — |
| `thumbnail_chatbox.jpg` | Opening chatbox frame (thumbnail / poster). | — |
| `contact_sheet_real_session.jpg` | Contact sheet of the real session. | — |

## How to record (fast)
1. Open `openvertical_full_suite_1p5x.mp4` and `NARRATION.md` side by side.
2. Record your voice reading the script over the video (or record voice first, then lay it under the video). The timestamps in the script match the 1.5× video.
3. If you prefer a different speed, the 1× capture is on the `full-suite-demo` release (`openvertical_full_suite_real_demo_1080p.mp4`, 4:24) and the 1.5× file can be re-timed with `ffmpeg -filter:v "setpts=PTS/1.5"` from it.

## What the video is (honest scope)
- Real-time capture of the running OpenVertical workbench (headless Chromium, 1920×1080), sped up 1.5×. Not animated or composited.
- Opens on the chatbox “What do you want to check?”; one goal is typed and submitted with the single-word **Run** button; the chat docks into the narrow **Study brief** sidebar on the left while the workbench, CAD Study (viewer, Structural FEA, Airflow, Magnetic field), PCB Study (Circuit, Placement, Routed board, Test suite), Grille Study, Simulations, Workbench comparison, Data, Workflow, Verification drawer, Granular and Rigid Contact run on the right.
- The mission uses the app's two predefined cooling-duct candidates; the other tabs are the saved reference studies bundled with the app.
- **13/13 checks · 498/498 assertions** is the saved December 20, 2026 reference report shown in the app. A fresh all-checks reuse rerun on December 21 passed 12/13: Check 9 `run_001` Kelvin audit reported 23 findings and 15 unconnected items locally. The reference report was not changed.
- OV-MTC is the product definition tying the verified subsystem studies together; a single coupled cell simulation and a physical build have not been done yet.

