---
name: evolve-solver
description: Improve a numerical method of your own, trial by trial, against a reference that stays fixed, until its error is below a target. For physics that no installed solver computes, and for a simulation that misses its known answer.
---

# Evolve a solver

The method of String World's self-evolution: write the judge first, change one thing at a time, keep only what measures better.

## Is it the right tool?

| Situation | Do this |
|---|---|
| No installed solver computes it, so you write the numerical method | Evolve it |
| A reduced or fast model has to stand in for a slow one | Evolve it, with the slow one as the reference |
| Your own simulation misses its hand calculation or a measurement | Evolve it, starting from the code you have |
| Stress, heat, flow, circuits, contact, sand and the like | Use the installed solver. A finer mesh is not evolution |
| Sizes of the design are open | search.json, which the service runs |

Look in `methods/` first: an earlier goal may have solved it.

## 1. The judge: `evolve/NAME/judge.py`

The top of ovevolve.py shows its shape. It is frozen with the first trial, so get it right:

- **Reference**, best first: an exact solution, published measurements (name the source), a different and much finer method. Never the solver itself with smaller steps.
- **Cases**: two to four that span what the design needs, plus at least one `"control": True` with other material, size or load. The control decides at the end whether the method is general.
- **Target**: what the limit in the goal needs. A tenth of the margin is enough. An error of 1 % is no use where the design passes by 0.5 %.
- **check()**: laws that must hold whatever the error is: energy never grows, mass stays, nothing gets hotter than its source.
- Give WHAT in general words. The solver may be used again in another goal.

Print the reference for one case and compare it with a hand calculation before the first trial.

## 2. The trials

    uv run ovevolve.py try NAME solver.py --why "Implicit steps, since the error is damping and not the mesh"

1. Start with the simplest method that runs. Its error is the baseline.
2. Find what the error consists of before you change anything. Halve the time step alone, then the mesh alone: the one that moves the error is the cause.
3. Change that one thing. Say in `--why` what you expect. A change that does not help is worth recording, and the next one starts from the best.
4. Prefer a better method to a finer one: second order instead of first, exact integration of the stiff part, implicit instead of tiny steps.
5. It ends when the target and the control are met. After 16 trials it stops: report the error that was reached.

`evolve/NAME/NEXT.md` has every trial, the best one and what to do next. Another agent can carry on from there.

Fits the cases but not the control: something is tuned to the cases. Look for a constant that should depend on the material, the size or the step.

## 3. Use it

    import ovevolve
    solver = ovevolve.load("evolve/NAME")      # refuses one that did not pass or was changed since

- Stay inside the range of the cases. Outside it, add a case under a new name and evolve again.
- Write a row for the simulation: the error against the reference, its limit and `"fix": "simulate"`.
- In the report: the method, the reference and its source, the error, the control's error and how many trials it took.

After the audit the service measures it again and keeps it in `methods/` for later goals.
