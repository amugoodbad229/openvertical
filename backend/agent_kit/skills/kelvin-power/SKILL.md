---
name: kelvin-power
description: Simulate a board with Kelvin. Voltage lost in the copper, crowded vias, copper temperature, and SPICE runs of the circuit.
---

# Power and signals

## Voltage drop, crowded copper and heat of the real layout

    kelvin pcb xray NAME.kicad_pcb --power J1.1=5 --save-setup loads.json

This writes every unknown as `null`. Fill in the current of each load from its datasheet at the worst case, with the source, then:

    kelvin pcb xray NAME.kicad_pcb --setup loads.json --json > xray.json

- Without `--setup` the currents are guesses. Never report those numbers.
- Limits: 5% of the rail at the worst pin, or what the chip's datasheet allows if that is less. A via of 0.3 mm carries about 1 A; share more.
- A chip heats the picture only when its own current is stated. For a regulator state both: what its output feeds, and the same current
  at its input pin. Then its heat is (in - out) x current; with the input alone, Kelvin counts all of the input power as heat.
  Compare with a hand sum: ambient + power x the datasheet's thermal resistance. A linear regulator is often the hottest thing on a board.
- `kelvin.apply("board.xray_widen", {part: "U1"})` widens the tracks that lose the most on the way to one chip.

Let the simulation read loads.json and the delivered board, so that a changed layout gives a new answer.

## The circuit

Resistors, capacitors, coils and sources, straight from a netlist file:

    kelvin sim netlist filter.cir --signal 'V(out)' --at 1kHz --cross 1.65V --json

Check `ok` and `problems` before using a number. For anything with a diode, transistor, switch or regulator use ovspice.py in this folder:
it takes any ngspice netlist. Use the maker's model where there is one, and say which parts are ideal.

What is worth simulating: start-up and inrush, load steps on every rail, filters over frequency with part tolerances (run the corners, not
only the middle), the gate drive of switches, and timing at the slowest corner. Check each run against a hand calculation.

Take the netlist's values from the schematic (`kelvin sch export bom`), not from memory, and compare them in the script.
