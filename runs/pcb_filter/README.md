# Dual-channel sensor filter PCB

Open **PCB Study**. The **Circuit** view shows two independent passive RC filters with a shared ground. Each uses a series 1 kΩ resistor and a shunt 100 nF capacitor. The ideal unloaded cutoff is 1.59 kHz; no analog bench characterization was performed.

- [Editable KiCad project ZIP](dual_rc_project.zip) includes the board, project settings, project-local footprints and design-rule report. Extract the ZIP before opening the board.
- [Circuit net specification](design.json), [untouched placement](placed.kicad_pcb), [placed SVG](placed.svg), [routed board](dual_rc.kicad_pcb), [routed SVG](routed.svg).
- [Before routing](before_drc.json): 9 opens. [Routed audit](kelvin_drc.json): 0 rule violations, 0 opens, 18 track segments.
- [Removed-output-trace control](negative_drc.json): 2 reported opens. [Copper-bridge control](short_drc.json): 3 reported violations, including a short. Faults were tested on disposable copies, not inserted into the editable board.

This is a PCB design and rule-checking example, not a fabrication sign-off. The in-app circuit drawing describes the netlist; the downloadable editable layout is a KiCad PCB, not a native schematic file.

Rebuild with Kelvin on PATH:

```sh
uv run --locked --project backend python -m backend.studies.pcb_filter
```
