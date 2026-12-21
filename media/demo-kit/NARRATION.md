# OV-MTC demo — narration for the sped-up real capture (2:56)

**Video:** `openvertical_full_suite_1p5x.mp4` — the real working session sped up 1.5× (175.7 s = 2:56), 1920×1080, silent. All waiting time is compressed; the app itself is untouched.
**Script:** about 345 words. At a calm 130–145 words per minute it reads in **2:25–2:40**, fitting the 2:56 video with short pauses at each tab change. Read each block once.

The product is **OV-MTC**, a bench-top multi-physics test cell (see [PRODUCT.md](PRODUCT.md)): one compact machine that holds a sample and runs liquid, air, load, heat, magnetic, powder and drop tests.

---

**[0:00 — chatbox opens, one goal is typed]**

This is OpenVertical — one local workbench, and one end-to-end product: a bench-top multi-physics test cell that tests a sample with liquid, air, load, heat, magnetic fields, powder and drop. It starts with a chatbox: what do you want to check? I am writing one goal: design and verify the test cell — carrier, sensor board, cooling duct and grille — against a 55 degree thermal gate.

**[0:09 — Run is clicked; chat docks left, workbench opens right]**

Hit Run, and the chat docks left as a compact study brief while the workbench opens on the right. OpenVertical splits the goal into checks and runs them together — here, two cooling-duct candidates in parallel.

**[0:25 — CAD Study: carrier, then Structural FEA, Airflow, Magnetic field]**

First, the carrier — a real STEP solid: fifty by twenty-four millimetres, with a raised tab, five thousand four hundred and forty cubic millimetres. Switch between three analyses on this exact geometry: structural stress, airflow, and the magnetic field the cell sees.

**[0:48 — PCB Study: Circuit, Placement, Routed board, Test suite]**

Next, the sensor board: two RC channels, one kilo-ohm and one hundred nanofarads, a 1.59 kilohertz cutoff. Placement leaves nine open nets; the routed board closes them with eighteen tracks, zero violations. The test suite catches a copper bridge as a short and a removed trace as two opens.

**[1:13 — Grille Study]**

The intake grille keeps the same nine openings and halves its depth, from forty to twenty millimetres: about 42 percent less pressure drop, both meshes checked.

**[1:30 — Simulations]**

Simulations replays the saved physics — cooling, mesh independence, fluid and particle demos — without needing a GPU.

**[1:52 — Workbench, Data, Workflow]**

Back on the Workbench, both candidates have finished side by side. Data and Workflow show the recorded runs and the stages each passed.

**[2:16 — Verification drawer]**

The verification drawer is the proof: thirteen engineering checks and 498 assertions on the saved reference run, each with the measured value behind it.

**[2:35 — Granular]**

For powder samples, Granular replays a dry-sand collapse: three thousand nine hundred and eighty-nine particles, settling above the floor bound.

**[2:44 — Rigid Contact]**

For drop checks, Rigid Contact replays a sphere and block impact solved with Newton's XPBD on Warp — five contact points, zero residual speed.

**[2:53 — close]**

One workbench, one test cell, every discipline: design, simulate, verify.

---

## Delivery notes (not for reading aloud)

- Say **“one point five nine kilohertz”**, **“fifty-four-forty cubic millimetres”**, **“three thousand nine hundred and eighty-nine”**, **“X-P-B-D”**.
- The video is silent: read live over it. If you finish a block early, pause until the next tab appears rather than speeding up.
- Real-time capture of the running app, sped up 1.5×; the one-word **Run** button docks the chat into the narrow **Study brief** sidebar on the left. The mission uses the app's two predefined cooling-duct candidates; the other tabs are the saved subsystem studies.
- **Claim scope:** numbers are the verified saved studies mapped in [PRODUCT.md](PRODUCT.md); OV-MTC as one coupled assembly is the product definition (subsystems verified individually, no single coupled cell simulation or physical build yet). 13/13 · 498/498 is the saved December 20, 2026 reference report; a fresh all-checks reuse rerun on December 21 passed 12/13 (Check 9 run_001 Kelvin audit: 23 findings, 15 unconnected locally).

