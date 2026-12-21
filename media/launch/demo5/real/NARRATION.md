# OV-MTC full-suite demo — narration script

**Video:** 4:24 real-time capture of the working OpenVertical app (silent — read live).
**Script:** about 540 words. At a calm 140–150 words per minute it reads in **3:40–3:55**, leaving pauses for the tab changes. Read each block once.

The product is **OV-MTC**, a bench-top multi-physics test cell: one compact machine that holds a sample and runs liquid, air, load, heat, magnetic, powder and drop tests. The workbench designs its subsystems and proves them. See [PRODUCT.md](PRODUCT.md) for the system architecture and what is verified versus still system design.

---

**[0:00 — chatbox opens, one goal is typed]**

This is OpenVertical — one local workbench, and one end-to-end product: a bench-top multi-physics test cell. It holds a sample and tests it with liquid, air, load, heat, magnetic fields, powder and drop. It starts with a simple chatbox: what do you want to check? I am writing one goal: design and verify the test cell — its carrier, sensor board, cooling duct and grille — and prove it against a 55 degree thermal gate. The goal is saved with the run.

**[0:14 — Run is clicked; the chat docks left, the workbench opens right]**

One click on Run, and the chatbox docks to the left as a compact study brief; the workbench opens on the right. OpenVertical splits the goal into the checks the study needs and runs them together — here, two cooling-duct candidates in parallel. The run plan stays on the left while the mission and the run queue update live on the right.

**[0:38 — CAD Study: carrier solid, then Structural FEA, Airflow, Magnetic field]**

First, the carrier — the cell's structural backbone. It is a real STEP solid: fifty by twenty-four millimetres, with a ten by fourteen millimetre raised tab, five thousand four hundred and forty cubic millimetres. You can orbit it, download STEP or STL, and switch between three analyses on this exact geometry: structural stress, airflow, and the magnetic field the cell sees.

**[1:13 — PCB Study: Circuit, Placement, Routed board, Test suite]**

Next, the cell's sensor board. Two independent RC channels — one kilo-ohm in series, one hundred nanofarads to ground — with a 1.59 kilohertz ideal cutoff. Placement leaves nine open nets; the routed board closes them with eighteen tracks on a 32 by 24 millimetre layout, zero violations and zero unconnected nets. The test suite checks the faults: a copper bridge rejected as a short, and a removed trace caught as two opens.

**[1:49 — Grille Study]**

The cell's intake is a ventilation grille. Keep the nine openings — eight millimetres square, on a ten millimetre pitch — and cut its depth in half, from forty to twenty millimetres. At the same inlet speed, the pressure drop falls by about 42 percent. Both cases are meshed and checked, and the air-speed fields sit side by side.

**[2:15 — Simulations]**

Simulations replays the physics stored with the run: electronics cooling, mesh independence, and the fluid and particle demos — a liquid column collapse and a pour — so the same evidence opens without a GPU.

**[2:48 — Workbench, Data, Workflow]**

Back on the Workbench, both candidates have finished and sit side by side. Data collects the recorded runs, and Workflow shows the stages each run passed through: geometry, PCB, aerodynamic and electromagnetic estimates, thermal and structural checks, and candidate evaluation.

**[3:24 — Verification drawer]**

The verification drawer is the proof: thirteen engineering checks and 498 assertions on the saved reference run — CAD, manufacturability, electronics, thermal and structural analysis, aero and magnetics, mesh convergence, CFD, electromagnetics, contact, and the simulation demos. Every assertion lists the measured value behind it.

**[3:52 — Granular]**

For powder samples, Granular replays a dry-sand column collapse: three thousand nine hundred and eighty-nine particles on a 64-cubed grid, spreading from 8.1 to 19.6 centimetres and settling above a 0.130 metre floor bound.

**[4:07 — Rigid Contact]**

And for drop checks, Rigid Contact replays a sphere and block impact solved with Newton's XPBD solver on Warp — five contact points, then zero residual speed.

**[4:21 — close]**

One workbench, one test cell, every discipline: design, simulate, verify.

---

## Delivery notes (not for reading aloud)

- Say **“one point five nine kilohertz”**, **“fifty-four-forty cubic millimetres”**, **“three thousand nine hundred and eighty-nine”**, **“X-P-B-D”**, **“G-C-I”** as letters.
- The recording is silent; read live. Pause one to two seconds between blocks so each tab change reads on screen.
- **What the video is:** a real-time capture of the running workbench. The chatbox opens centred; the one-word **Run** button posts the goal and docks the chat into the narrow **Study brief** sidebar on the left. The mission uses the app's two predefined cooling-duct candidates; the other tabs are the saved subsystem studies bundled with the app.
- **Claim scope:** the numbers are the verified saved studies mapped in [PRODUCT.md](PRODUCT.md). OV-MTC as one coupled assembly is the product definition — its subsystems are verified individually, but a single coupled cell simulation and a physical build have not been done yet. “13/13 checks and 498 assertions” is the saved December 20, 2026 reference report; a fresh all-checks reuse rerun on December 21 passed 12/13 (Check 9 `run_001` Kelvin audit: 23 findings, 15 unconnected items locally).
