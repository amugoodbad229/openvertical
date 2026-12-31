"""Allow `uv run --project backend python -m aero ...`."""
import sys
from .suite import main

if __name__ == "__main__":
    raise SystemExit(main())
