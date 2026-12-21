# Third-party notices

The root MIT license covers original OpenVertical source. This retains the repository's existing MIT choice. Kelvin and OpenFOAM are invoked as separate programs and are not distributed here. This license does not relicense those tools, package dependencies, third-party assets, or upstream solver code.

| Tool or source | Role | License or terms |
| --- | --- | --- |
| [Kelvin](https://github.com/hridaya423/kelvin) | External PCB CLI/MCP | GPL-3.0-or-later |
| [KiCad](https://www.kicad.org/about/licenses/) | PCB toolchain | GPL-3.0-or-later for the application; libraries and assets have separate terms |
| [OpenFOAM](https://www.openfoam.com/) | External CFD/heat container | GPL-3.0-or-later for OpenFOAM; other image packages have their own licenses |
| [Runout](https://github.com/Axial-Compute/runout), AgentCAD, build123d, CadQuery | Geometry checking and CAD | Apache-2.0; underlying geometry libraries keep their own licenses |
| [BaratiLab mechanical skills](https://github.com/BaratiLab/mechanical-engineering-skills), [kicad-happy](https://github.com/aklofas/kicad-happy) | Separately installed engineering skills | MIT; see each repository |
| [STRING](https://github.com/ExcitedButter/String) | STRING Agent solver tests and STRING World simulations | No repo-wide license. [FEM core](https://github.com/ExcitedButter/String/blob/main/String_World/FEM/LICENSE) is MIT, subject to component and asset notices. No blanket grant verified for MPM, AERO, String_Agent or Tactile; do not assume the FEM license covers them. |
| [Newton](https://github.com/newton-physics/newton), [NVIDIA Warp](https://github.com/NVIDIA/warp), [MuJoCo](https://github.com/google-deepmind/mujoco) | Robotics, GPU kernels and contact | Apache-2.0; model assets and the CUDA driver have separate terms |
| [Franka Emika Panda model from MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie/tree/370c43965323c0944b433b202aac5058b5f907a9/franka_emika_panda) | Robot-tracking study and rendered replay; no model meshes redistributed here | [Apache-2.0 model license](runs/panda_study/MODEL-LICENSE.txt) |
| AeroSandbox, NeuralFoil | Aerodynamics | MIT |
| Magpylib, scikit-rf, NumPy, SciPy | Magnetics, RF and numerical computing | BSD-3-Clause |
| FastAPI, Pydantic, MCP SDK, Trimesh | Gateway, validation, MCP and mesh handling | MIT |
| Uvicorn, websockets | HTTP and live events | BSD-3-Clause |
| Watchdog, uv | File monitoring and Python environment management | Apache-2.0 (uv also offers MIT) |
| Matplotlib, Pillow | Plot and image production | Matplotlib project license (PSF-derived); MIT-CMU for Pillow |
| React, Vite, Tailwind CSS, Radix UI, shadcn/ui, Three.js, React Three Fiber, Drei, Motion, NumberFlow, gpucanvas | Interface and rendering | MIT |
| TypeScript, Oxlint | Type checking and lint | Apache-2.0 (TypeScript); MIT (Oxlint) |
| D3 array, scale and shape | Chart math | ISC |
| [Keyline Icons](https://keylineicons.com/icons) | Interface icons | MIT; [included notice](ui/KEYLINE-LICENSE.txt) |
| [Bklit UI](https://github.com/bklit/bklit-ui), visx-pattern | Vendored chart code and patterns | MIT; [Bklit notice](ui/BKLIT-LICENSE.txt) and [visx notice](ui/src/components/charts/patterns/LICENSE-visx-pattern). No Bklit Studio code is included. |
| T3 Code, Codex | Coding agent used to build OpenVertical | T3 Code: MIT. Codex CLI: Apache-2.0. Hosted model services have their own terms. |
| Fireworks Nexus / Nexus Auto | Model routing used through ChatGPT during the build | Hosted service terms; no model weights or API credentials are distributed |
| FFmpeg | Local film encoding | Terms depend on build options (LGPL/GPL; libx264 encoding uses a GPL-enabled build). No FFmpeg binaries are shipped. |

Dependency names and versions are in the package manifests and lockfiles. This inventory covers the tools and copied components used to build and demonstrate the project; for transitive dependencies and assets, consult the package's own notices.

The STRING replay and trailer publish OpenVertical plots of locally generated simulation output. They do not package upstream solver source, checkpoints, robot meshes, assets, or third-party reference videos. See [STRING's component notices](https://github.com/ExcitedButter/String/blob/main/String_World/FEM/THIRD_PARTY_NOTICES.md) and [source provenance](https://github.com/ExcitedButter/String/blob/main/String_World/ARCHITECTURE.md#source-boundary) before redistributing any upstream components.

The launch film uses OpenVertical's interface, simulation plots, mark and synthesized sound effects. The editable renderer and shot list are in [media/launch](media/launch). Fonts used in rendering are not bundled.
