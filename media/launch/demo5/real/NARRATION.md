# OpenVertical — full suite demo: narration script

**Video length:** about 4:30–4:45 (real-time screen recording of the working app, silent).
**Script length:** about 600 words. At a calm 140–150 words per minute that reads in **4:00–4:20**, leaving natural pauses for the tab changes and the end card. Read it live over the recording.

Timestamps are approximate cue points. Read each block once; do not rush the numbers.

---

**[0:00 — the chatbox opens, the goal is being typed]**

This is OpenVertical — one local workbench for the whole engineering workflow. It starts with a simple chatbox: what do you want to check? I am writing one goal: design a quiet cooling module for a 15.9 watt electronics load, split the work across PCB, structure, heat, airflow and electromagnetics, and prove it against a 55 degree thermal gate. The goal is saved with the run.

**[0:17 — Run is clicked; the chat docks left, the workbench opens right]**

One click on Run, and the chatbox docks to the left as a compact study brief; the workbench opens on the right. OpenVertical splits the goal into the engineering checks the study needs and runs them together — here, two cooling-duct candidates in parallel. The run plan stays on the left while the mission and the run queue update live on the right.

**[0:40 — CAD Study: viewer, then Structural FEA, Airflow, Magnetic field]**

First stop: CAD Study. This is the mounting-tab study, the same part we follow through the suite: a real STEP solid, fifty by twenty-four millimetres, with a ten by fourteen millimetre raised tab, five thousand four hundred and forty cubic millimetres. You can orbit it, download the STEP or STL, and switch between the three analyses computed on this exact geometry: structural stress, airflow, and the magnetic field.

**[1:18 — PCB Study: Circuit, Placement, Routed board, Test suite]**

Next, PCB Study. Here is the sensor filter board. The circuit view shows two independent RC channels — one kilo-ohm in series, one hundred nanofarads to ground — with a 1.59 kilohertz ideal cutoff. Placement leaves nine open nets; the routed board closes them with eighteen tracks on a 32 by 24 millimetre layout, zero violations and zero unconnected nets. The test suite shows the fault checks: a deliberate copper bridge rejected as a short, and a removed trace caught as two opens.

**[2:00 — Grille Study]**

Grille Study asks a practical airflow question. Keep the nine openings — eight millimetres square, on a ten millimetre pitch — and cut the grille depth in half, from forty millimetres to twenty. At the same inlet speed, the pressure drop falls by about 42 percent. Both cases are meshed and checked, and the CAD and air-speed fields sit side by side.

**[2:26 — Simulations]**

Simulations shows the physics replays. The solver results are saved with the run, so the same studies open without a GPU: the electronics cooling case, the mesh-independence checks, and the particle and continuum demos — including the dry-sand collapse and the rigid-contact drop.

**[2:58 — Workbench, Data, Workflow]**

Back on the Workbench, both candidates have finished and the comparison puts them side by side. Data collects the recorded runs, and Workflow shows the stages each run passed through: geometry, PCB, aerodynamic and electromagnetic estimates, thermal and structural checks, and candidate evaluation.

**[3:36 — Verification drawer]**

The verification drawer is the proof. Thirteen engineering checks and 498 assertions on the saved reference run: CAD, manufacturability, electronics, thermal and structural analysis, aero and magnetics, mesh convergence, CFD, electromagnetics, contact, and the simulation demos. Every assertion is listed with the measured value behind it.

**[4:05 — Granular]**

Two more physics benches sit in the same app. Granular replays a dry-sand column collapse from three thousand nine hundred and eighty-nine particles, driven by a Warp MPM simulation on the GPU.

**[4:20 — Rigid Contact]**

Rigid Contact replays a sphere and block drop solved with Newton's XPBD solver, also on Warp — five contact points, then settled at zero residual speed.

**[4:32 — end card]**

That is OpenVertical: write the goal, hit Run, and watch the whole engineering suite work on one product. Design, simulate, verify.

---

## Delivery notes (not for reading aloud)

- Say **“one point five nine kilohertz”**, **“fifty-four-forty cubic millimetres”**, **“three thousand nine hundred and eighty-nine”**, **“X-P-B-D”**. For **GCI**, say the letters.
- Pause one to two seconds between blocks so each tab change reads on screen; the last block lands on the logo.
- The recording is silent by design: read live and record your voice, or speak over it in any editor. If you finish early, hold on the logo rather than speeding up.
- This is a real-time capture of the running app (Chromium, 1920×1080, Playwright video capture), not an animated explainer. The chatbox starts centred; pressing the one-word **Run** button posts the goal and docks the chat into the narrow **Study brief** sidebar on the left. The cooling-duct comparison uses the app's two predefined candidates; CAD, PCB, grille, simulation, granular and contact views are the saved reference studies built into the workbench.
- **Claim scope:** “13/13 checks and 498 assertions” is the saved December 20, 2026 reference report shown in the app header and verification drawer. A fresh all-checks reuse rerun on December 21 passed 12 of 13: Check 9's run_001 Kelvin audit reported 23 findings and 15 unconnected items in that local rerun. The reference report was not changed.
