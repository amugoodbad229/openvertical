# Third-party notices

The root MIT license covers original OpenVertical source. This retains the repository's existing MIT choice. Kelvin and OpenFOAM are invoked as separate programs and are not distributed here. The desktop app downloads the tools in [backend/toolbox.json](backend/toolbox.json) from their makers to the user's own computer; its packages do not contain them. This license does not relicense those tools, package dependencies, third-party assets, or upstream solver code.

| Tool or source | Role | License or terms |
| --- | --- | --- |
| [Kelvin](https://github.com/hridaya423/kelvin) | External PCB CLI/MCP | GPL-3.0-or-later |
| ngspice, libgomp, readline, ncurses from [conda-forge](https://conda-forge.org) | Circuit simulation on Linux, downloaded beside Kelvin | BSD-3-Clause (ngspice, with parts under other terms); GPL-3.0 with the GCC runtime exception (libgomp); GPL-3.0 (readline); X11 (ncurses) |
| [KiCad](https://www.kicad.org/about/licenses/) | PCB toolchain | GPL-3.0-or-later for the application; libraries and assets have separate terms |
| [OpenFOAM](https://www.openfoam.com/) | Flow and heat in 3D. The app downloads OpenCFD's Windows build, or conda-forge's on Linux. The recorded tests used a container | GPL-3.0-or-later; the packages beside it have their own licenses |
| [Microsoft MPI](https://github.com/microsoft/Microsoft-MPI) | Lets OpenFOAM use several cores on Windows | MIT |
| [SU2](https://su2code.github.io) | Sections, shocks and nozzles. Downloaded by the app | LGPL-2.1-or-later |
| [NGSolve and Netgen](https://ngsolve.org), with OpenBLAS | Magnets, iron, actuators and charged parts. Downloaded by the app | LGPL-2.1-only; BSD-3-Clause |
| [CalculiX](https://www.calculix.de), with ARPACK, OpenBLAS and the GCC runtime from conda-forge | Yielding, contact and buckling. Downloaded by the app | GPL-2.0-or-later; BSD-3-Clause; BSD-3-Clause; GPL-3.0 with the GCC runtime exception |
| [micromamba](https://github.com/mamba-org/micromamba-releases) | Fetches those conda-forge packages, then is removed | BSD-3-Clause |
| [Runout](https://github.com/Axial-Compute/runout), AgentCAD, build123d, CadQuery | Geometry checking and CAD | Apache-2.0; underlying geometry libraries keep their own licenses |
| [BaratiLab mechanical skills](https://github.com/BaratiLab/mechanical-engineering-skills), [kicad-happy](https://github.com/aklofas/kicad-happy) (only in the recorded reference tests) | Engineering skills | MIT; see each repository |
| [OpenTac](https://github.com/opentac/opentac) | Touch sensor boards and cases, downloaded by the app. Our `opentac-*` skills take facts from its documentation | MIT; documentation CC BY 4.0 |
| [STRING](https://github.com/ExcitedButter/String) | String World, the physics engine the desktop app downloads. STRING Agent only in the recorded reference tests | MIT, for the whole repository since December 2026. The recorded tests used an earlier version without a repository license |
| [Newton](https://github.com/newton-physics/newton), [NVIDIA Warp](https://github.com/NVIDIA/warp), [MuJoCo](https://github.com/google-deepmind/mujoco) | Warp and MuJoCo are the engines String World runs on. Newton only in the recorded rigid-contact study | Apache-2.0; model assets and the CUDA driver have separate terms |
| [Franka Emika Panda model from MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie/tree/370c43965323c0944b433b202aac5058b5f907a9/franka_emika_panda) | Robot-tracking study and rendered replay; no model meshes redistributed here | [Apache-2.0 model license](runs/panda_study/MODEL-LICENSE.txt) |
| AeroSandbox, NeuralFoil | Aerodynamics | MIT |
| [FluidX3D](https://github.com/ProjectPhysX/FluidX3D) 60db47c, Copyright (c) 2022-2026 Dr. Moritz Lehmann | Studied, run and measured before `solvers/ovair` was written. Learned from it: moving the air in place in one buffer and storing it in 16 bits. No FluidX3D code is included. Lehmann, *Computation* 10(6), 92 (2022); Lehmann et al., *Phys. Rev. E* 106, 015308 (2022) | Own licence: free for public research, education and personal use; no commercial or military use |
| [XLB](https://github.com/Autodesk/XLB) f81f882, Copyright 2023 Autodesk Inc | Studied for `solvers/ovair`. Learned from it: showing a wake as Q-criterion surfaces coloured by speed, drawn while it is computed. No XLB code is included | Apache-2.0 |
| [PhantomGaze](https://github.com/loliverhennigh/PhantomGaze), the renderer XLB uses | Studied for the films of `solvers/ovair` (`film.rs`). Learned from it: one ray for each pixel through the whole field to the first place above a level, lit by the slope there. Written anew in WGSL; no PhantomGaze code is included | Apache-2.0 |
| [jpeg-encoder](https://crates.io/crates/jpeg-encoder) 0.6.1 | Pictures of these films in `solvers/ovair`. This software is based in part on the work of the Independent JPEG Group | (MIT OR Apache-2.0) AND IJG |
| Geier, Pasquali and Schönherr, *J. Comput. Phys.* 348 (2017); Bailey et al., ICPP 2009 | The cumulant collision and the AA pattern in `solvers/ovair`, from the papers | Papers |
| [MimicDuo](https://github.com/mimicduo/MimicDuo) v0.1.0, Copyright (c) 2026 MimicDuo Authors. Jia et al., [arXiv 2612.45358](https://arxiv.org/abs/2612.45358) | Motion page: moves the Unitree G1 after a person. Weights and robot model are downloaded by the app from the authors, with their LICENSE; none are included here. `ovperson.py` runs the network with NumPy code of its own, written after theirs | [MIT + NO CLAUDE, MITNC-1.0](https://github.com/mimicduo/MimicDuo/blob/main/LICENSE): MIT terms for everyone except Anthropic and those acting for it. Whoever passes the weights or work derived from them on has to pass on its notices and section 2, and may not give them to Anthropic. Independent users may work on it with tools of their choice (section 2c) |
| Unitree G1 model | A robot on the Motion page, downloaded by the app | BSD-3-Clause |
| [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) | The other robots on the Motion page and in goals. Each is downloaded when it is first used | Each model has its own license: Apache-2.0, BSD-3-Clause, MIT and others; its LICENSE file comes with it |
| [InstantHMR](https://huggingface.co/momolesang/InstantHMR), `medium-commercial` models | Motion page: finds a person's pose in a film. Downloaded by the app | Code Apache-2.0; models under the SAM License, which allows commercial use but no military use and follows trade controls |
| RF-DETR Nano, ONNX Runtime, OpenCV | Motion page: finds the person and runs the models | Apache-2.0; MIT; Apache-2.0 |
| Magpylib, scikit-rf, NumPy, SciPy, scikit-fem, scikit-image, Cantera, Bokeh | Magnetics, RF, numerical computing, finite elements, reactions and plots | BSD-3-Clause |
| PyAMG, CoolProp | Fast solving of large systems; fluid properties | MIT |
| [Gmsh](https://gmsh.info) | Meshing | GPL-2.0-or-later with exceptions |
| manifold3d | Solid booleans on meshes | Apache-2.0 |
| psutil | Free memory, before another simulation starts | BSD-3-Clause |
| FastAPI, Pydantic, MCP SDK, Trimesh | Gateway, validation, MCP and mesh handling | MIT |
| Uvicorn, websockets | HTTP and live events | BSD-3-Clause |
| Watchdog | File monitoring | Apache-2.0 |
| [uv](https://github.com/astral-sh/uv) | Python environment management; its `uv` and `uvx` programs are inside the desktop packages | MIT or Apache-2.0; [notice](desktop/assets/UV-LICENSE) |
| Matplotlib, Pillow | Plot and image production | Matplotlib project license (PSF-derived); MIT-CMU for Pillow |
| React, Vite, Tailwind CSS, Radix UI, shadcn/ui, Three.js, React Three Fiber, Drei, Motion, NumberFlow, gpucanvas | Interface and rendering | MIT |
| TypeScript, Oxlint | Type checking and lint | Apache-2.0 (TypeScript); MIT (Oxlint) |
| D3 array, scale and shape | Chart math | ISC |
| [Rune](https://github.com/anomalyco/rune) and rune-kit | Desktop app: window, drawing and components | MIT; [notice](desktop/assets/RUNE-LICENSE) |
| Rune `rune-layout`, changed copy | `desktop/patches/rune-layout`: one fix for a crash after the window rests | MIT; [notice](desktop/patches/rune-layout/LICENSE) |
| [Lobe Icons](https://github.com/lobehub/lobe-icons) 1.107.0 | Agent logos in `ui/public/agents` and company logos in `ui/public/makers`. The names and logos are trademarks of their owners and only show which agent and model is in use | MIT for the drawings |
| [Bloub](https://github.com/jeremy-prt/bloub), Copyright (c) 2026 Jérémy Perret | How the four workers move (a face on a soft body, posed for every frame) was learned from it, for `desktop/src/bots.rs` and `ui/src/lib/bots.ts`. The shapes, moods and code are OpenVertical's own | MIT; [notice](ui/BLOUB-LICENSE.txt) |
| [CLI kit](https://github.com/benjilx/cli-kit) f59fe7b, Copyright (c) 2026 Ben Gordon | Spinners, bars and the rising water in the terminal: `backend/cli_kit.py`, an unchanged copy | MIT; [notice](backend/CLI-KIT-LICENSE.txt) |
| wry, winresource | Desktop app: system web view for interactive plots; Windows program icon | Apache-2.0 or MIT (wry); MIT (winresource) |
| [Geist](https://github.com/vercel/geist-font) (Fontsource; also in the desktop app, [notice](desktop/assets/GEIST-LICENSE)) | Interface typeface | OFL-1.1 |
| [Keyline Icons](https://keylineicons.com/icons) | Interface icons | MIT; [included notice](ui/KEYLINE-LICENSE.txt) |
| [Bklit UI](https://github.com/bklit/bklit-ui), visx-pattern | Vendored chart code and patterns | MIT; [Bklit notice](ui/BKLIT-LICENSE.txt) and [visx notice](ui/src/components/charts/patterns/LICENSE-visx-pattern). No Bklit Studio code is included. |
| [T3 Code](https://github.com/pingdotgg/t3code), Copyright (c) 2026 T3 Tools Inc. | How the agents' logs and limits are read and counted was learned from it, for `backend/usage.py`. The code is our own | MIT |
| [LiteLLM price list](https://github.com/BerriAI/litellm) | Prices of models for the cost estimate, fetched once a day. Not shipped | MIT |
| T3 Code, Codex | Coding agent used to build OpenVertical | T3 Code: MIT. Codex CLI: Apache-2.0. Hosted model services have their own terms. |
| Fireworks Nexus / Nexus Auto | Model routing used through ChatGPT during the build | Hosted service terms; no model weights or API credentials are distributed |
| FFmpeg | Local film encoding | Terms depend on build options (LGPL/GPL; libx264 encoding uses a GPL-enabled build). No FFmpeg binaries are shipped. |

Dependency names and versions are in the package manifests and lockfiles. This inventory covers the tools and copied components used to build and demonstrate the project; for transitive dependencies and assets, consult the package's own notices.

The STRING replay and trailer publish OpenVertical plots of locally generated simulation output. They do not package upstream solver source, checkpoints, robot meshes, assets, or third-party reference videos. See [STRING's component notices](https://github.com/ExcitedButter/String/blob/main/String_World/FEM/THIRD_PARTY_NOTICES.md) and [source provenance](https://github.com/ExcitedButter/String/blob/main/String_World/ARCHITECTURE.md#source-boundary) before redistributing any upstream components.

The launch film uses OpenVertical's interface, simulation plots, mark and synthesized sound effects. The editable renderer and shot list are in [media/launch](media/launch). Fonts used in rendering are not bundled.
