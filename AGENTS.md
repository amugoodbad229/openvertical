# OpenVertical — Agent Instructions

This workspace is the OpenVertical autonomous multi-physics engineering studio.

## Pointers

- **Architecture & implementation spec:** [openvertical_blueprint.md](openvertical_blueprint.md) — read the relevant section before changing code or configuration.
- **Upstream reference clones:** `vendor/` (gitignored, read-only) — `kelvin`, `runout`, `simcode`, `String`, `t3code`.
- **Domain skills & solver wrappers:** `skills/` — `cad-mechanical` (BaratiLab mechanical-engineering-skills), `ecad-pcb` (aklofas/kicad-happy), plus GPU solver skill folders.
- **Upstream repository:** https://github.com/amugoodbad229/openvertical

## Working rules

- Run all Python through `uv`; never use `pip`, `python`, or hand-created virtualenvs.
  - Backend: `uv run --project backend ...` (from the repository root with `PYTHONPATH=.`).
  - Isolated solvers live under `envs/<name>/` and run with `uv run --project envs/<name> ...`.
- Keep `vendor/` untouched; it is a local read-only mirror of upstream projects.
- Backend code lives in `backend/`, run outputs in `runs/run_<id>/`, and agent skills in `.t3code/skills/`.
- Treat external CLIs (`t3code`, `kelvin`) as optional: check `shutil.which(...)` before invoking them.
