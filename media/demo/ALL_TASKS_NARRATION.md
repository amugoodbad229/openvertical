# All thirteen checks — timed narration

Silent visual track: `media/demo/openvertical_all_tasks_silent.mp4` — 4:55, 1920 × 1080, 30 fps, no audio. It shows the saved reference evidence in task order. Play it in a window, start the Buildathon recorder with your microphone on, share the player window, and narrate in your own voice. It is not an eligible submission without your voice.

The script is timed to the slides. Speak naturally; if you fall behind, shorten a list of metrics rather than skipping a task.

## 0:00–0:15 — Introduction

“Hi, I’m Ayman Khan, from Bangladesh. I’m doing my master’s in robotics, focused on embodied AI systems, at Ritsumeikan University in Japan. My background is mechanical engineering, and that is why I started OpenVertical: to bring engineering checks into one workbench.”

## 0:15–0:35 — Check 1: CAD design / B-Rep

“Check one is CAD design. OpenVertical builds a parametric B-Rep solid and verifies the geometry. Here the duct matches all five required features, has a volume of 19,775 cubic millimetres, and passes the manufacturability review with eight passes and no failures.”

## 0:35–0:55 — Check 2: CAD analysis / Runout DFA

“Check two is CAD analysis. The baseline fails clearance and wall thickness. The variant has zero point one two millimetres of clearance, a one point five millimetre minimum wall, zero clashes, and a verified swept disassembly path.”

## 0:55–1:15 — Check 3: ECAD and cross-domain coupling

“Check three couples the circuit board to the mechanical model. The board audit finds fifteen footprints, no DFM violations and no native DRC errors. It extracts four mounting holes and passes a fifteen point eight eight nine watt heat load to the thermal model.”

## 1:15–1:35 — Check 4: Thermal and structural FEA

“Check four is thermal and structural FEA. The variant holds a junction temperature of fifty-two point nine two degrees Celsius and a stress safety factor of one hundred eighty-eight point six two. A one-and-a-half-times heat probe reaches sixty-six point eight seven degrees, showing the sensitivity.”

## 1:35–1:55 — Check 5: Aero, magnetics and RF

“Check five covers aerodynamics, magnetics and RF. The blade section gives a lift coefficient of zero point five six two, a drag coefficient of zero point one one nine, and lift-to-drag of four point seven three. Lorentz force is nineteen point five three newtons, and worst return loss is minus eighteen point eight decibels.”

## 1:55–2:15 — Check 6: Mesh convergence / GCI

“Check six tests mesh independence. The same temperature is solved on three grids with one hundred twenty-six, two hundred thirty-eight and four hundred sixty-two degrees of freedom. The fine-grid GCI is zero point zero eight two percent, below the one point five percent limit.”

## 2:15–2:35 — Check 7: STRING solver verification

“Check seven verifies the vibrating-string solver. The four-chain film case reaches a residual of four point seven times ten to the minus fifteen. The A4 harp matches with zero point six nine six micrometres RMS error.”

## 2:35–2:55 — Check 8: Parallel candidate evaluation

“Check eight runs the two candidate designs through the same pipeline. Their evaluation windows overlap by twenty-one point two seconds, while selected GPU geometry checks share one device slot. The baseline fails, and the modified variant passes.”

## 2:55–3:15 — Check 9: PCB routing and DRC audit

“Check nine is the independent PCB audit. The variant board has zero design-rule violations and zero unconnected items, checked with KiCad ten point zero point eight and Kelvin zero point two. It also exports a board SVG.”

## 3:15–3:35 — Check 10: CFD and heat transfer

“Check ten is computational fluid dynamics and heat transfer. The channel-flow case reaches one point four five times the inlet speed, and the conduction case has a mean temperature of three hundred fifty kelvin across a ninety-five kelvin span.”

## 3:35–3:55 — Check 11: FDTD electromagnetics

“Check eleven is a two-dimensional FDTD electromagnetics test. A vacuum pulse travels at one point zero two six times the reference speed, and the reflection from a perfect conductor matches the expected sign and boundary behavior.”

## 3:55–4:15 — Check 12: MuJoCo rigid-body contact

“Check twelve is rigid-body contact. The MuJoCo sphere settles in six hundred forty-nine contact steps. The peak contact force is three hundred six point six newtons, and energy drops from four point nine to zero point four nine joules.”

## 4:15–4:35 — Check 13: STRING World simulations

“Check thirteen runs embodied material simulations in STRING World. The bread tears into two fragments separated by zero point four six three metres. The dam break has fifteen thousand fifty-eight particles, the pour has fifty-seven thousand seven hundred ninety-six, and the filament contact remains finite.”

## 4:35–4:55 — Nexus Auto and close

“All thirteen checks passed, with four hundred ninety-eight assertions. My favorite feature about Fireworks Nexus is Nexus Auto. I did not select models, and I did not worry about quota limits even at maximum settings, using ChatGPT with my twenty-dollar subscription. I also have a Claude subscription this month. OpenVertical is open source on GitHub. Thank you.”
