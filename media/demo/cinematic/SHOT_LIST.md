# OpenVertical — Design. Simulate. Verify.

A 52-second product film based on the real [goal-to-results take](https://github.com/amugoodbad229/openvertical/releases/tag/goal-to-results). The app is shown as it was recorded. Camera angles, focus and light are applied in the edit, not represented as app features.

| Cut | Length | In focus | Camera and action |
| --- | ---: | --- | --- |
| 0:00.0 | 7.4 s | Blank brief → typed goal | Open on the normal workspace, then cut in along the caret. Pitch 33°, roll −11°. |
| 0:07.4 | 3.0 s | Run two candidates | Oblique macro at 41° / +14°. Drift toward the button, then hard-cut to the result surface. |
| 0:10.4 | 5.2 s | Cooling-duct assembly | Medium angle at 32° / −12°. Track across the actual inspected solid. |
| 0:15.6 | 2.8 s | Circuit board | Tighter angle at 40° / +15°. Follow the board preview in the inspector. |
| 0:18.4 | 5.0 s | Structural stress field | Pitch 34°, roll −11°. Follow the loaded edge of the plot. |
| 0:23.4 | 4.2 s | Airflow comparison | Pitch 32°, roll +12°. Track the velocity field downstream. |
| 0:27.6 | 2.4 s | Magnetic probe and field | Pitch 36°, roll −14°. Drift along the field plane. |
| 0:30.0 | 5.5 s | Robot joint tracking | Pitch 31°, roll +11°. Follow the motion through the actual simulation player. |
| 0:35.5 | 5.0 s | Material fracture replay | Pitch 34°, roll −12°. Drift toward the separation. |
| 0:40.5 | 3.5 s | Both live candidate results | Near-frontal 9° payoff, softer vignette and a broad focal band. |
| 0:44.0 | 4.0 s | End line | Cut to black; the original product line resolves out of blur. |
| 0:48.0 | 4.0 s | OpenVertical mark | Still white logo on black. |

The source take records a real run of two predefined designs. The CAD studies, robot simulation and fracture replay are saved results. The cinematic version does not show all 13 checks individually; they remain in the long walkthrough and [task library](../../../DEMOS.md). The soundtrack is quiet original foley, with no music or voice.

## Rebuild (Windows)

Install FFmpeg, then download `openvertical_goal_to_results.mp4` and the uncut `live-capture.mp4` from the goal-to-results release into `media/demo/goal-first/`. The uncut capture supplies the end of the fracture replay. Run from the repo root:

```sh
uv run --project backend python -m media.launch.render_cinematic_proof --stills
uv run --project backend python -m media.launch.render_cinematic_proof
```

The preview sheet and MP4 are written to `media/demo/cinematic/`.
