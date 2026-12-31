"""Direct native interface. The desktop's separate SU2 module stays unchanged."""
from importlib import import_module

_impl = import_module("ovflow_gpu")
solve_airfoil = _impl.solve_airfoil_gpu
solve_ramp = _impl.solve_ramp_gpu


def __getattr__(name):
    return getattr(_impl, name)
