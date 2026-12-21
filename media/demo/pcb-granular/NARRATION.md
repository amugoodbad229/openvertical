# PCB and granular engineering bench — 50 seconds, silent

The film shows new work in the workbench, without repeating the cooling-duct or mounting-tab geometry. Open **PCB Study**, **Granular** or **Rigid Contact** from the tabs. The MP4 has chapter markers and no voice; use your own narration.

| Time | Picture | Suggested narration |
| --- | --- | --- |
| 0:00–0:06 | Dual-channel RC circuit | “This is a new product: a two-channel passive low-pass filter board. Each channel uses a one-kilo-ohm resistor and a hundred-nanofarad capacitor. The ideal unloaded cutoff is about one point six kilohertz.” |
| 0:06–0:12 | Footprints before routing | “The first design stage places six footprints on a thirty-two by twenty-four millimetre board. The board is deliberately unrouted: the rule checker reports nine open connections.” |
| 0:12–0:20 | Routed copper | “The router completes the five nets with eighteen track segments. The routed board has zero rule violations and zero unconnected items.” |
| 0:20–0:28 | Four-case rule-check table | “I also test whether the checks can detect faults. Removing an output trace brings back two opens. Deliberately bridging input to ground triggers a short. Those faults exist only in disposable test copies, not in the editable design.” |
| 0:28–0:38 | Sand column replay | “Next is a dry sand column on a fixed floor. The simulation uses the upstream MPM sand case on Warp CUDA, with thirty-five degrees of friction. It is continuum material, not individual grains.” |
| 0:38–0:44 | Initial and final sand views | “The middle ninety percent of the material spreads from eight to twenty centimetres wide. Its ninety-fifth-percentile height drops from twenty-four to four centimetres. That is gravity-driven spreading of a frictional material.” |
| 0:44–0:50 | Newton/Warp rigid-contact graph | “Separately, I validate rigid contact with Newton’s XPBD solver on Warp. A sphere and a block settle at twelve and ten centimetres. The granular run uses Warp MPM; this contact run uses Newton XPBD. They are different backends and neither is a MuJoCo run.” |

The filter’s cutoff is calculated from nominal component values; it was not measured on hardware. The sand replay is slowed. These are simulation and software checks, not fabrication or bench validation.
