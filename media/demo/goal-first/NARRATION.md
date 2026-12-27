# OpenVertical: goal to results

**4:18 · silent · actual screen recording plus saved evidence cutaways.** Narrate in your own voice. Open directly in the normal app with **New study**, or use `http://127.0.0.1:8000/?new=1` when recording a fresh take.

For the longer project explanation and Nexus disclosure, see [the project story](../cinematic/NEXUS_AND_STORY.md).

| Time | What is on screen | Suggested narration |
| --- | --- | --- |
| 0:00–0:18 | Empty goal → typed brief | “I’m Ayman Khan, a mechanical engineer from Bangladesh. I’m doing my master’s in robotics, focused on embodied AI systems, at Ritsumeikan University in Japan. I built OpenVertical to make engineering trade-offs easier to see.” |
| 0:18–0:36 | Submit → real solver run; wait sped up | “The goal records the limits for a 38-millimetre board. OpenVertical now builds and checks two predefined cooling-duct candidates. I’ve sped up the wait, not the result.” |
| 0:36–1:02 | Live comparison, geometry checks and fields | “The baseline fails three gates. The 14-fin variant passes all nine, with a junction temperature of about 51.8 degrees Celsius and 0.12 millimetres of clearance. I can inspect geometry, thermal convergence, magnetics and electrical results in the same view.” |
| 1:02–1:27 | Saved mounting-tab CAD, FEA, airflow and field | “Here the same CAD shape drives a structural analysis with a 30-newton load, a separate section-flow case, and a static magnetic case with a prescribed material. The structural result is 0.194 millimetres of deflection. These are saved simulations, not tests on a manufactured part.” |
| 1:27–1:42 | Saved grille pressure-drop and geometry comparison | “This stationary grille keeps its openings fixed and halves the depth from 40 to 20 millimetres. The simulated pressure drop was 41.9 percent lower in this reference case.” |
| 1:42–2:06 | Panda arm in the workbench, then close-up | “For a second product, I ran a scripted motion on the seven-axis Panda model from Menagerie. With no payload, the eight-second simulation recorded about 0.013 radians of RMS joint tracking error and 1.08 metres of end-effector travel. This is a simulated trajectory, not hardware or a trained policy.” |
| 2:06–2:23 | Saved bread, water and filament replays | “The simulation library also contains four saved material runs. Notice the loaf separate into two fragments, the dam release, the pour and the filament pull. These are replays, not live solver runs.” |
| 2:23–3:54 | Saved verification, checks 01–13 in sequence | Follow the cues below. The original report is separate from the live run shown at the start. |
| 3:54–4:18 | Close and GitHub details | “My favorite feature about Fireworks Nexus is Nexus Auto. I didn’t have to choose individual models while iterating with Codex in T3 Code. I used ChatGPT on my twenty-dollar subscription and didn’t hit a quota limit in my own use. I also had a Claude subscription this month. The code and verification evidence are on GitHub.” |

## Seven-second check cues

Say one short line per cut. Use the visual for the numbers you don’t have time to read.

1. **2:23** CAD: “A valid solid matched all five required CAD features.”
2. **2:30** Geometry: “The variant passed clearance, wall thickness and swept disassembly.”
3. **2:37** ECAD: “Board mounting holes and estimated heat fed the mechanical models.”
4. **2:44** Structural and thermal: “The load and heat probes exposed the design’s sensitivity.”
5. **2:51** Aero, magnetic and RF: “We checked a blade polar, coil force and trace response.”
6. **2:58** Mesh: “The saved reference’s fine-grid convergence index was 0.082 percent.”
7. **3:05** Vibration: “We checked a four-chain case and an A4 harp.”
8. **3:12** Parallel runs: “Candidate evaluation overlapped while selected GPU work was serialized.”
9. **3:19** PCB audit: “Both reference boards had zero violations and zero unconnected items.”
10. **3:26** CFD and heat: “Channel flow and transient conduction were checked separately.”
11. **3:33** Electromagnetics: “The pulse and conductor reflection checked the 2D field solver.”
12. **3:40** Contact: “The sphere-plane contact case dissipated energy.”
13. **3:47** Materials: “Bread, water and filament cases complete the saved suite.”

## Edit and provenance

The source capture runs from an empty goal through a completed reference comparison before visiting the saved studies. Only the solver wait is played faster. The 13 inserts are original project evidence, not footage of a new 13-check rerun. No external video generator or synthetic voice was used.

To re-edit the same capture on Windows, place it beside the saved `cues.json` as `live-capture.mp4` and run from the repo root with FFmpeg on PATH:

```sh
uv run --project backend python media/demo/goal-first/edit_goal_film.py
```

The cue sheet records relative seconds for the original take; use a new cue sheet if you record another one.
