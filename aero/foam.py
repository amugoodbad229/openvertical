"""Hardware-only wind tunnel interface for direct aerodynamic studies."""
from functools import wraps

from backend.agent_kit import ovfoam as _impl


@wraps(_impl.around)
def around(*args, **kwargs):
    kwargs["require_gpu"] = True
    return _impl.around(*args, **kwargs)


def __getattr__(name):
    return getattr(_impl, name)
