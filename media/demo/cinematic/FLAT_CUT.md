# OpenVertical — flat cinematic cut (52 s)

A 52-second trailer cut entirely from the current real recording of the working workbench (`media/launch/demo5/real/openvertical_full_suite_real_demo_1080p.mp4`, the UI whose send button says **Run**). Every screen is shown straight to the viewer: no pitch, roll, yaw, perspective warp, depth-of-field blur or spotlight. Only a gentle straight push-in, mild grade, vignette and light grain remain.

## Shots (all from the current recording)

| # | Shot | Source time | Crop shows |
| --- | --- | --- | --- |
| 1 | Goal | 4.2–10.0 s | The chatbox "What do you want to check?" with the goal being typed |
| 2 | Run | 11.4–13.8 s | Typed goal, helper note and the one-word **Run** button |
| 3 | Workbench | 17.5–21.9 s | Chat docked as the narrow Study brief on the left; mission and run queue on the right |
| 4 | Carrier | 38.6–42.4 s | CAD Study viewer — the STEP mounting-tab solid |
| 5 | Stress | 44.0–48.2 s | Structural FEA mid-width stress plot on the same part |
| 6 | Field | 63.0–66.4 s | Magnetostatics field plot on the same part |
| 7 | Circuit | 73.2–75.8 s | PCB Study — the dual-channel RC schematic |
| 8 | Routed | 87.0–90.8 s | PCB Study — routed board |
| 9 | Grille | 113.0–117.6 s | Grille Study — 50% chord airflow comparison |
| 10 | Simulation | 149.0–153.6 s | Simulations canvas |
| 11 | Comparison | 171.0–175.0 s | Workbench candidate cards (run_001 fails, run_002 passes) |
| 12 | Verification | 208.0–212.0 s | Verification drawer |
| 13 | Granular | 234.5–237.7 s | Dry-sand column replay |

Title card 4 s, logo 4 s; original foley from the earlier cut (typing ticks and transitions).

## Rebuild

```sh
uv run --project backend python media/launch/render_cinematic_flat.py --stills   # review sheet only
uv run --project backend python media/launch/render_cinematic_flat.py            # full 52 s cut
```

Output: `media/demo/cinematic/openvertical_cinematic_flat.mp4` (H.264 1920×1080, 30 fps, AAC). The renderer is `media/launch/render_cinematic_flat.py`.

## Notes

- The previous `cinematic-proof` release used an oblique camera (pitch/roll/yaw) over older footage that showed "Run two candidates"; it is superseded by this flat cut.
- The current UI copy is **Run** (`ui/src/components/MissionSidebar.tsx`); the app's mission still runs the two predefined cooling-duct candidates internally.
- Claim scope is unchanged: the 13/13 · 498/498 totals are the saved December 20, 2026 reference report; a fresh all-checks reuse rerun on December 21 passed 12/13 (Check 9 `run_001` Kelvin audit reported 23 findings and 15 unconnected items locally).

