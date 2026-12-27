# Panda arm joint-tracking study

**Archived MuJoCo example.** The saved replay shows a scripted 8-second joint-position trajectory on a simulated seven-axis Franka Emika Panda, with no payload. It is preserved for the earlier film and no longer appears as the current robot study tab. The current workbench uses the [Newton/Warp rigid-contact study](../newton_contact/README.md). Neither is a physical robot test or a learned policy.

With the checked-in configuration, the measured values were **0.01296 rad RMS**, **31.96 N·m peak absolute joint actuator torque**, and **1.078 m** of end-effector travel.

## Reproduce

Clone [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) and check out `370c43965323c0944b433b202aac5058b5f907a9`. The study reads `franka_emika_panda/scene.xml` and the upstream meshes in that checkout; it does not copy the model into OpenVertical. The [upstream model license](MODEL-LICENSE.txt) applies to that model.

From the repository root, substitute the local Menagerie path:

```sh
uv run --project envs/contact-sim --with pillow python -m backend.studies.panda_actuator --menagerie /path/to/mujoco_menagerie --render
```

Omit `--render` to generate only the numeric results. Rendering needs a working MuJoCo offscreen context and FFmpeg. The default output is `runs/panda_study/`; pass `--out` to generate elsewhere.
