# Launch film

> Superseded by the code-drawn [launch showreel](showreel/README.md) (release `showreel`). The notes below describe the earlier screenshot-based 53-second trailer.

A 53-second trailer made from OpenVertical screenshots and recorded local solver outputs. [Shot list](SHOT_LIST.md) · [Frame contact sheet](openvertical_launch_contact_sheet.jpg) · [GitHub release](https://github.com/amugoodbad229/openvertical/releases/tag/launch-film)

The editorial treatment follows Cinetic Studio and Cinematic Shot. The renderer moves through close-ups of engineering checks before opening onto the STRING workbench. The motion in the three highlighted STRING cases comes from simulation frame sequences. The film has original synthesized effects, no music and no narration. It does not claim to be a live walkthrough.

To rebuild on Windows from the repository root, install uv and put FFmpeg with libx264 on PATH. The renderer uses the system Segoe UI font.

```sh
uv run --project backend --with pillow python media/launch/render_launch.py
```

The output is `media/launch/openvertical_launch.mp4`. Run with `--stills` to regenerate the contact sheet instead.
