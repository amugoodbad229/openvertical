"""Any ngspice netlist, with transistors, diodes, switches and .model or .subckt lines.

    waves = ovspice.run(text, "V(out)", "I(L1)")      waves["time"] or waves["frequency"], waves["V(out)"], ...

The first line of the text is a title. It needs one analysis line, such as `.tran 50n 8m` or `.ac dec 50 10 1Meg`.
AC results are complex. A failed analysis raises RuntimeError with what ngspice said.
"""

import ctypes as c
import os
import subprocess
import sys
import tempfile


def run(netlist, *signals):
    # In its own process: ngspice keeps the last circuit, and a bad netlist can take the process down.
    import numpy as np

    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "waves.npz")
        done = subprocess.run([sys.executable, __file__, out, *signals], input=netlist, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode or not os.path.exists(out):
            raise RuntimeError("ngspice: " + ((done.stdout + done.stderr).strip()[-1500:] or f"stopped with code {done.returncode}"))
        with np.load(out) as file:
            return dict(file)


class _Vector(c.Structure):
    _fields_ = [("name", c.c_char_p), ("type", c.c_int), ("flags", c.c_short), ("real", c.POINTER(c.c_double)), ("complex", c.POINTER(c.c_double)), ("length", c.c_int)]


def _main(out, signals):
    import numpy as np

    path = os.environ.get("KELVIN_NGSPICE")
    if not path or not os.path.isfile(path):
        sys.exit("ngspice is not in the toolbox yet. It comes with the circuit board tool.")
    if os.name == "nt":
        os.add_dll_directory(os.path.dirname(path))
    spice, said = c.CDLL(path), []
    talk, end = c.CFUNCTYPE(c.c_int, c.c_char_p, c.c_int, c.c_void_p), c.CFUNCTYPE(c.c_int, c.c_int, c.c_bool, c.c_bool, c.c_int, c.c_void_p)
    keep = talk(lambda text, *_: said.append(text.decode("utf-8", "replace")) or 0), end(lambda *_: 0)
    spice.ngSpice_Init(keep[0], keep[0], keep[1], None, None, None, None)
    spice.ngGet_Vec_Info.restype = c.POINTER(_Vector)
    spice.ngSpice_CurPlot.restype = c.c_char_p
    lines = [line.encode() for line in sys.stdin.read().splitlines() if line.strip()]
    if lines[-1].lower() != b".end":
        lines.append(b".end")
    bad = spice.ngSpice_Circ((c.c_char_p * (len(lines) + 1))(*lines, None)) or spice.ngSpice_Command(b"run")
    log = "\n".join(line for line in said if "%" not in line)

    def read(name):
        found = spice.ngGet_Vec_Info(name.encode())
        if not found or not found.contents.length:
            return None
        found = found.contents
        if found.complex:
            return np.ctypeslib.as_array(found.complex, (found.length, 2)).copy().view(complex)[:, 0]
        return np.ctypeslib.as_array(found.real, (found.length,)).copy()

    plot, waves = spice.ngSpice_CurPlot().decode(), {}
    for name in signals:
        kind, inside = name.strip()[0].lower(), name.strip()[2:-1].lower()
        two = inside.split(",") if kind == "v" else [inside + "#branch"]
        parts = [read(part.strip()) for part in two]
        if any(part is None for part in parts):
            sys.exit(f"{name} was not computed.\n{log[-1200:]}")
        waves[name] = parts[0] - parts[1] if len(parts) == 2 else parts[0]
    axis = {"tran": "time", "ac": "frequency"}.get(plot.rstrip("0123456789"))
    if bad or plot == "const" or "abort" in log.lower():
        sys.exit(log[-1500:] or "no analysis ran")
    if axis:
        waves[axis] = np.real(read(axis))
    np.savez(out, **waves)


if __name__ == "__main__":
    _main(sys.argv[1], sys.argv[2:])
