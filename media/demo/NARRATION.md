# OpenVertical walkthrough narration

The silent screen track is `media/demo/openvertical_walkthrough_silent.mp4` (4:54, 1600 × 1000, H.264, no audio). It shows the running local workbench and saved reference studies. It is not an eligible submission by itself: record your own voice while playing or sharing it.

Suggested workflow: open the MP4 in a player, start the Buildathon browser recorder with your microphone on, share the player window, and read the script below in your own words. Do not use a synthetic voice.

## 0:00–0:32 — Workbench and who it is for

“Hi, I’m Ayman, and this is OpenVertical. I built it for mechanical and electrical engineers who have to move between CAD, circuit boards, thermal, airflow, and structural tools, and then work out which result is trustworthy. OpenVertical puts those checks in one workbench. On this screen, the baseline design on the left fails three limits, and the modified design on the right passes all nine gates. I built it with Codex inside T3 Code, using Nexus Auto through ChatGPT only.”

## 0:32–1:31 — Verification evidence

“Before trusting a dashboard, I want the evidence. This is the verification report from my local run on December 20. It passed thirteen checks and 498 assertions. The rows show the measured results for CAD, board checks, thermal and structural analysis, aero and RF, mesh convergence, vibration models, and fluid and contact simulations. The table below shows the solver coverage and the limits of each check. This is the real report loaded by the app. It is not a mock-up.”

## 1:31–2:11 — CAD geometry

“Next is the CAD study. This mounting tab is a single solid, fifty by eighteen by sixteen millimetres. I can download the STEP file or the triangulated STL. The same geometry is carried through the engineering checks. Its volume is 5,440 cubic millimetres. This is a saved reference study, so I’m inspecting the stored result rather than rerunning the solver in this take.”

## 2:11–2:55 — Structural analysis

“Here is the structural analysis on that part. The left face is fixed, and a thirty-newton load is distributed over the right face. The plot shows von Mises stress through the middle of the part. The loaded face moves 0.194 millimetres. The reaction matches the applied load, and refining the mesh changed the deflection by about two point three percent. I would not size the part from the sharp-corner stress alone, but the deflection and force balance are useful checks.”

## 2:55–3:17 — Airflow

“This is the airflow case. Air enters at zero point zero two metres per second and flows around the actual CAD section. The peak speed is about zero point zero three four metres per second, and the solver reached its residual target. This is a two-dimensional section, not a full three-dimensional external-flow study.”

## 3:17–3:47 — Magnetic field

“This is a separate magnetic case on the same shape. The material is uniformly magnetised along the positive Y direction. At the marked probe, the field is three point five eight millitesla. This is a static field calculation with a prescribed magnetisation. It is not an aluminium response, a coil test, or an RF prediction.”

## 3:47–4:19 — Grille comparison

“Now I’m comparing a ventilation grille at one hundred percent chord and fifty percent chord. Both have the same eight-millimetre square openings and the same inlet speed. The baseline is forty millimetres deep. The half-chord design is twenty millimetres deep. In this simulation, the pressure drop falls from zero point zero two nine seven pascals to zero point zero one seven three pascals, about forty-one point nine percent lower. Both mesh checks converged.”

## 4:19–4:32 — CAD view

“The CAD view shows what changed: the openings stay the same, and only the depth is reduced. I can download either STEP model. This is a stationary, laminar reference case, not a bench test or an installed-duct prediction.”

## 4:32–4:54 — Simulations, Nexus Auto, and close

“Finally, these are recorded material simulations: a bread tear, a water dam break, a water pour, and a filament contact run. Here the bread is pulled apart into two fragments. These are saved replays, so they do not rerun the solver.

My favorite feature about Fireworks Nexus is Nexus Auto. I did not have to select any models, and I did not worry about quota limits even after using it at maximum settings. I used it through ChatGPT with my twenty-dollar subscription. I also have a Claude subscription this month, but I used ChatGPT only for this build. Thank you.”

## Proof notes

The supplied Analytics → Usage image was uploaded as a draft, but it does not show the Account ID. The supplied Savings image shows “this billing period”, not the last seven days, and also omits the Account ID. Replace both with captures that show the Account ID before submitting.
