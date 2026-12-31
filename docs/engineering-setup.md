# OpenVertical setup

To use OpenVertical on your own goals you need only section 1 or the [desktop app](#desktop-app), and a signed-in agent. The solver sections below are for rerunning the recorded reference studies.

| Goal | What you need | Platform scope |
| --- | --- | --- |
| Run goals in the browser | Git, uv, Node.js 24/npm, modern browser | Windows, macOS or Linux; no NVIDIA GPU required. WebGL is used for interactive 3D. |
| Rerun the mounting-tab or grille studies | Above, Python 3.12 via uv, CAD environment and Docker; magnetic environment for mounting tab | CPU runs. Verified on Windows x64. Linux and macOS depend on compatible wheels and a working container; Intel and Apple Silicon Macs are not locally verified. |
| Run the coupled reference mission and engineering verification | Above plus solver environments, Runout, STRING Agent, the engineering skill repos, Kelvin, and the recommended NVIDIA driver | Recorded reference run on Windows x64 with CUDA. NVIDIA-equipped Linux x64 is a target, not a verified full rerun. No native CUDA path on macOS. |
| Regenerate upstream material simulations | Upstream per-case setup, exact assets, compatible NVIDIA CUDA environment for GPU runs; C++ toolchain for the CPU filament example | Separate from replay and from the verification command. The repository ships replay frames and verification summaries, not the raw solver outputs. |

## 1. Run it in the browser

### Install the three prerequisites

- **Windows:** Install [Git for Windows](https://git-scm.com/install/windows), [Node.js 24](https://nodejs.org/en/download) (which includes npm), and [uv](https://docs.astral.sh/uv/getting-started/installation/). Use PowerShell. If you use WSL2 instead, install all tools inside the Linux distribution and keep the clone in its Linux home directory; do not share a Windows `.venv` or `node_modules` with WSL.
- **macOS:** Install [Git](https://git-scm.com/install/mac) (the Xcode Command Line Tools are one option), [Node.js 24](https://nodejs.org/en/download), and [uv](https://docs.astral.sh/uv/getting-started/installation/). On Apple Silicon, prefer native ARM64 builds for all three. Use Terminal.
- **Linux:** Install Git from your distribution, then [Node.js 24](https://nodejs.org/en/download) and [uv](https://docs.astral.sh/uv/getting-started/installation/). The Linux setup was checked on Ubuntu 24.04 x86-64 under WSL2; older distributions and other CPU architectures may have different wheel availability.

Open a **new** terminal after installation so the updated PATH is loaded:

```sh
git --version
node --version
npm --version
uv --version
```

Use Node `v24.x`. You do not need to install or activate Python separately; uv installs Python 3.14 for the gateway when needed. Internet is needed on the first install to download source and packages.

### Start the local app

These commands are the same in PowerShell, Bash and Zsh:

```sh
git clone https://github.com/amugoodbad229/openvertical.git
cd openvertical
uv sync --locked --project backend --python 3.14
npm --prefix ui ci
npm --prefix ui run build
uv run --locked --project backend python -m backend
```

Leave that terminal running and open **http://127.0.0.1:8000**. The terminal shows the agents it found, the toolbox as it installs, and every goal at work. `--port` picks another port, `NO_COLOR=1` turns the colours off, and output sent to a file is plain log lines. Type a goal to start. That needs one signed-in [agent](#the-workbench-any-goal); the app shows which ones it found.

In a second terminal in the repo root, run:

```sh
node scripts/smoke_workbench.mjs
```

It checks the UI, API, WebSocket, four replay downloads and sampled frames, CAD/flow artifacts, and verification report. It does not start any solvers. If you cannot run the app, you can still download the public [mounting-tab](../runs/mounting_tab/README.md) and [grille](../runs/grille_study/README.md) files.

Clean-checkout verification: the locked backend install, frontend install/build, and single-server smoke test passed on **Windows 11 x64** and **Ubuntu 24.04 x86-64 under WSL2**. The Windows development proxy also passed. GPU and optional solver paths are not covered by the smoke test.

**Every push is tested on macOS (Apple M2 Pro), Windows and Linux** by [test.yml](../.github/workflows/test.yml). On the Mac that covers the service, the web page, the desktop app, `ovair`, `ovem` and `ovfem` on Metal against known answers, and `ovrans` on the processor. Not covered: `ovrans` on an Apple graphics card, the packaged Mac app, and speed and heat of a real Mac.

**Developing the UI:** keep the backend running on port 8000 and run `npm --prefix ui run dev` in a second terminal. Visit **http://127.0.0.1:5173**. The dev server proxies API, artifacts and WebSocket requests. Run `node scripts/smoke_workbench.mjs http://127.0.0.1:5173` to check that path. Serve only on loopback; the local app is not a hardened public service.

## Desktop app

`desktop/` is the product as a native program, drawn with [Rune](https://github.com/anomalyco/rune) rather than a browser. It shows the same goals as **http://127.0.0.1:8000**: it uses the service on that port if one is running, and otherwise starts it. On closing, it stops a service it started itself, unless a run is still going.

Every start opens on the agents, their sign-ins, the computer and the toolbox. The app looks for these itself, so they show at once, while the service gets ready behind it. A goal sent before then starts when it is.

It needs one signed-in [agent](#the-workbench-any-goal) and, on the first start, the internet. Nothing else has to be installed: [uv](https://docs.astral.sh/uv/) is in the package, and fetches Python and the engineering libraries a goal needs into `~/.openvertical`. KiCad, MATLAB and other design programs are not needed.

**The toolbox** sets itself up on the first start. The opening screen shows each tool arriving, by name and with what it is for:

| Tool | For |
|---|---|
| AgentCAD | CAD models |
| Runout | Fit and clearance |
| BaratiLab skills | Mechanical design procedures |
| Kelvin | Circuits and boards: schematic, layout, simulation, parts, datasheets, manufacturing files |
| OpenTac | Touch sensors: a flexible grid of pressure points and its printed case |
| OpenFOAM | Air, water and heat in 3D: whole bodies, pumps, pipes, fans, free surfaces, combustion |
| FoamWin GPU | Native Windows GPU OpenFOAM (zero WSL, ~25× faster on NVIDIA GPUs; auto-installed only on Windows x64 + NVIDIA) |
| ovair | GPU wakes and wind loads on NVIDIA, AMD, Intel and Apple GPUs (native Rust/wgpu: Vulkan, Metal, DX12) |
| PyFR | High-order GPU shocks and wakes (Metal, OpenCL, CUDA, HIP) |
| SU2 | Wing sections, shocks and nozzles |
| NGSolve | Magnets, iron, actuators and charged parts, with the steel's own B-H curve |
| CalculiX | Metal that yields, contact, bolts, buckling, creep |
| Engineering libraries | Stress, heat, electricity, magnets, radio and chemistry: NumPy, SciPy, scikit-fem, PyAMG, Gmsh, build123d, trimesh, Manifold, scikit-image, Magpylib, scikit-rf, CoolProp, Cantera, Bokeh |
| MimicDuo | A film of a person to a robot's motion |
| String World | The physics engine for everything that moves, touches, flows or rings: mechanisms, robots, sand, liquid, sound, touch |

String World runs on two engines that come with it: NVIDIA Warp for its particles and MuJoCo for its robots. String Agent, its robot-learning half, is not installed: it is a separate program on top of String World, which works without it.

Aerodynamic goals get seven skills with the workflow for each kind of study, learned from a wind tunnel study, about 45 papers and our own runs. They give the order of decisions and proofs, never settings to copy; exact solver calls stand in the head of `ovflow.py`, `ovpyfr.py`, `ovfoam.py`, `ovair.py` and `ovaero.py`: aero-study (plan, conditions, meshes, matching a known case, better shapes), aero-fast (shocks, choking, heating), aero-moving (shedding, stability, flutter), aero-eddies (stall, buffet, detailed turbulence, noise), aero-rotor (propellers, fans, turbines), aero-ground (cars, buildings, wind) and aero-particles (drops, ice, dust). `ovair.py` drives our native Rust/`wgpu` D3Q27 Geier K17 cumulant solver (`solvers/ovair`, 55 B/cell with `f16`, running natively on Vulkan, Metal and DX12 across Windows, macOS and Linux on NVIDIA, AMD, Intel and Apple GPUs); `ovpyfr.py` runs PyFR across Metal, OpenCL, CUDA and HIP; `ovfoam.py` automatically accelerates OpenFOAM RANS solves natively on Windows NVIDIA GPUs (~25× faster, zero WSL) via FoamWin (`gpuSimpleFoam.exe`) or on Linux NVIDIA via `brae`, falling back cleanly to CPU OpenFOAM elsewhere; and `ovperson.py` uses DirectML GPU acceleration (`onnxruntime-directml`) on Windows across AMD, NVIDIA and Intel GPUs. `ovair` films the vortices of the wake (Q criterion, coloured by speed) on the graphics card, out of every cell of the running flow and with one ray for each point of the picture; both apps show it while it still solves, and turned by hand it shows the last moment from all round. It was written after studying the code of [XLB](https://github.com/Autodesk/XLB) and [FluidX3D](https://github.com/ProjectPhysX/FluidX3D). OpenVertical detects the OS, CPU, GPU vendor/VRAM and RAM at startup and downloads only matching platform and GPU packages.

Kelvin comes with six skills written for it here, in [backend/agent_kit/skills](../backend/agent_kit/skills): schematic, layout, power, interference, review and fabrication.

String World's sound, robots and particles (sand, powder, snow, dough, foam, water) run on every computer, about six times faster on an NVIDIA card. [ovgrains.py](../backend/agent_kit/ovgrains.py) sets its particle solver up and checks it: a sand column spreads within 20% of the laboratory measurement, and water in a tank swings within 3% of the wave formula. Its cloth, solid and air solvers are C++ for NVIDIA cards and have to be compiled, so agents only read those. Heat, electricity, magnets, radio, chemistry and ordinary strength checks come from the engineering libraries.

OpenFOAM and SU2 are used through [ovfoam.py](../backend/agent_kit/ovfoam.py) and [ovflow.py](../backend/agent_kit/ovflow.py). OpenFOAM gives a simple car body, the Ahmed body with a 25 degree rear window, a drag of 0.282 with 178,000 cells, 0.292 with 323,000 and 0.282 with 562,000; the wind tunnel measured 0.285. With a 10 degree window it gives 0.264, about 15% more than the tunnel, so treat the drag of a new shape as good to 15% and differences between designs as better than that. SU2 gives a NACA 0012 section at 10 degrees a lift of 1.076 and a drag of 0.0144 on its default mesh, where NASA's reference has 1.091 and 0.0123, and the pressure behind a Mach 2 shock within 0.3%. NGSolve, through [ovmag.py](../backend/agent_kit/ovmag.py), gives the pull of the electromagnet of [TEAM problem 20](https://www.compumag.org/wp/team/) within 2% of the load cell from 1000 to 5000 ampere-turns, and the flux in the thin steel of TEAM problem 13 within about 3% of the search coils; the weak stray field in the open air beside that steel comes out 6 to 14% high, so do not rely on it for such values. CalculiX gives the stress of a yielding bar exactly and the force of a pressed ball within 2% of Hertz.

**Solvers that improve themselves.** String World's self-evolution improves its own string solvers: try a change, measure it against a fixed reference, keep it only when it is better, record every attempt. It works on strings alone and needs String Agent, so [ovevolve.py](../backend/agent_kit/ovevolve.py) applies the same rules to any physics, and the skill [evolve-solver](../backend/agent_kit/skills/evolve-solver/SKILL.md) teaches an agent when and how. An agent writes the reference first (`evolve/NAME/judge.py`); it cannot be changed after the first trial, and solver and judge run in separate processes. A control case that the search never sees decides whether the solver is general. Replaying String's five published steps for a harp string gives its published errors: 385.2, 82.02, 3.333, 1.475 and 0.696 µm. After the audit the service measures a finished solver once more and keeps it in `~/.openvertical/methods`, where later goals find it. The workflow shows it as a card with every round.

**Newer versions.** The app asks the makers every six hours. When one has something newer, an icon appears at the bottom of the sidebar. Choosing it fetches the new version beside the old one, runs that tool's own test on this computer, and only then puts it in place. Libraries need no update: every goal gets the current ones. OpenFOAM on Windows and MimicDuo change only with the app, because OpenFOAM publishes no checksums and MimicDuo's models belong to one version.

You can already work meanwhile; an agent uses the tools that are there when its turn starts. It takes one to four minutes on a fast connection. The tools take 4.6 GB of disk (measured on Windows, December 2026) and the service another 0.2 GB; the opening screen shows the estimate, and 7 GB has to be free to start. A download that fails is tried again every five minutes. Kelvin has no version for Intel Macs or for ARM Windows and Linux, String World and MimicDuo have none for Intel Macs, and OpenFOAM has none here for Macs yet; the rest works without them.

[backend/toolbox.json](../backend/toolbox.json) is the whole list. To add a tool or a set of skills, add an entry: `downloads` (for each system a zip, or conda-forge packages in `conda`, with the SHA-256 of what is fetched), `tool` (a Python program) or `repo` (files of a repository at one commit), and in `use` what an agent should know about it, in `title` the name on the screen, in `label` what it is for, in `name` the name in full, in `disk` the megabytes it takes once installed, and for skills in `when` which stage each one is for and what it is good at. Agents are offered the skills of their own stage; the others are only named, because most of those need a trained model, a machine or an account. Versions are pinned, so an update of the app that changes one makes every installation fetch the new version.

**Install:** on Windows, run `openvertical-windows-x86_64-setup.exe`. It installs for your user account only, without administrator rights. On Linux, install the `.deb` or unpack the `.tar.gz`.

**The warning on the first start.** The packages are not signed yet, so the system does not know their maker. Only continue with a file you got from this project's own release page.

- **Windows** says "Windows protected your PC". Choose **More info**, then **Run anyway**. If Smart App Control is on, Windows blocks unsigned apps without that choice.
- **macOS** refuses the first time. Close the message, open **System Settings > Privacy & Security**, and choose **Open Anyway** next to OpenVertical.
- **Linux** does not warn.

**Uninstall** removes the app and everything it fetched. Your goals and their results, your motions and the solvers your goals evolved (`runs`, `motions` and `methods` in `~/.openvertical`) stay unless you choose otherwise. Agents are your own programs and are not touched.

| System | How |
| --- | --- |
| Windows, installed | **Settings > Apps > OpenVertical > Uninstall**. It asks whether to delete your goals too |
| Windows, from the zip | Run `Uninstall OpenVertical.cmd` in its folder, then delete the folder |
| Linux | `sudo apt remove openvertical`, or delete the unpacked folder |
| macOS | Move the app to the Trash |

macOS and Linux do not run a program's own uninstaller, so the app asks the system to watch it, with a LaunchAgent or a systemd user unit. When the app has been gone for a minute, `~/.openvertical/cleanup.sh` removes everything but the goals, and then the watcher and itself. An update does not set it off. On Linux without systemd, run `openvertical --uninstall` before removing the app.

`openvertical --uninstall` does the same at once, on every system. `--uninstall --purge` also deletes your goals. On Windows, `--uninstall --quiet` asks nothing and keeps them.

Building needs [Rust](https://rustup.rs). On Windows, use the MSVC toolchain and the Visual Studio C++ build tools (`rustup toolchain install stable-x86_64-pc-windows-msvc`), and add `+stable-x86_64-pc-windows-msvc` after `cargo` if another toolchain is your default.

```sh
cd desktop
cargo run                # against the checkout's own service
cargo test
cargo install --git https://github.com/anomalyco/rune --rev 5c80d78b8028ce258864d3b4225f4f44ee2a67a1 rune-cli
cargo build --release
for s in ovair ovfem ovem; do cargo build --release --manifest-path ../solvers/$s/Cargo.toml; done   # our own GPU solvers
# a package for the system it runs on, in target/bundle; UV is the folder that holds uv and uvx
rune bundle --bin-path target/release/openvertical --resource "$UV/uv:service/bin/uv" --resource "$UV/uvx:service/bin/uvx" \
  $(for s in ovair ovfem ovem; do echo --resource ../solvers/$s/target/release/$s:service/bin/$s; done)
```

On Windows the names end in `.exe`, and two additions make the setup file and the zip's uninstaller: `--format win-dir,win-zip,win-setup --resource "assets/uninstall.cmd:Uninstall OpenVertical.cmd"`.

Rune's `.deb` has no entries for its folders, and `dpkg` refuses it. Repack it before handing it out:

```sh
dpkg-deb -R target/bundle/openvertical_0.1.0_amd64.deb /tmp/ov && dpkg-deb --root-owner-group -b /tmp/ov target/bundle/openvertical_0.1.0_amd64.deb
```

Each package has to be built on its own system: Windows gives a folder, a zip and a setup file, macOS an app and a disk image, Linux a folder, a tar.gz, a deb and an AppImage. Windows x64 and Linux x64 (Ubuntu 24.04 under WSL2) have been built and run. On macOS the app is built and its tests pass, but the package and its watcher are untested. Interactive plots and animations open inside the window on Windows and macOS, and in the browser on Linux.

`OPENVERTICAL_URL` points the app at a service somewhere else.

## Run verification by discipline

Use the named groups below once the solver environments and candidate artifacts are available. Groups overlap where one check covers multiple disciplines. Combining groups does not run the same check twice.

| Group | Coverage |
| --- | --- |
| `mechanical` | Parametric CAD, manufacturability and assembly, structural and thermal checks, mesh independence |
| `electronics` | Board rules, routing and connectivity, coupling inputs |
| `fluids` | Aero estimates, channel flow and heat transfer |
| `fields` | Aero and magnetic estimates, RF and wave propagation |
| `simulation` | Vibration, rigid contact, particle and continuum cases |
| `workflow` | Parallel candidate timing; requires a fresh run |

```sh
uv run --locked --project backend python -m backend.tests.test_engineering_analyses --reuse-runs --group mechanical --group electronics
```

With `--reuse-runs`, the suite reads existing candidate outputs and may still run individual verification workers. Parallel timing is explicitly skipped, not marked passed. Selecting a group, selecting individual checks, or reusing runs writes a separate `runs/verification_partial.json` by default. Use `--report` for another output path. Only a fresh unfiltered run defaults to the workbench report.

## Check the solvers field by field

```sh
uv run --project backend python backend/tests/disciplines.py            # every field, one after another
uv run --project backend python backend/tests/disciplines.py sound rf   # some of them
```

Each case solves a small problem with a known answer, with the same libraries and helper modules a goal gets, in a process of its own. It prints the measured and the known value, the time, the memory, and at the end which libraries were used, so one that nothing uses can go.

## The workbench: any goal

Type a goal and press **Send**. An agent CLI you are signed in to does the work: [Claude Code](https://claude.com/claude-code), [Codex](https://developers.openai.com/codex/cli), [OpenCode](https://opencode.ai/docs/), [Pi](https://pi.dev), Antigravity or DeepSeek. Every start shows the ones it found and what this computer can compute with; sign in there if needed (it opens that agent's own login; OpenVertical never handles the password).

The list in the message box holds every model of every signed-in agent, and starts on the one you use in that agent. Pick another at any time, also halfway: one model can plan, a second build, a third answer a question about it. They hand over through **plan.md** in the goal's folder, which the service rewrites before and after every turn: the goal, the conversation and who said what, the requirements with their last measured values, the steps, what was tried, what still fails, and the notes each agent leaves for the next. Under the list is how hard the model should think, with the levels that model really has; each remembers its own. Claude Code also offers **Ultracode** (several agents share the work) and, on the models that have it, **Fast**, which Anthropic bills to usage credits; Codex offers **Fast**. Claude Code and DeepSeek cannot list their models, so new ones of theirs come with an update of OpenVertical.

Attach drawings, photos, data sheets or CAD files with the paperclip, by pasting, or by dropping them on the window. They are copied into the goal's folder and the agent opens them. Agents can also search the web, if yours has that turned on.

A message that only asks something is answered in the conversation and changes nothing. Otherwise the agent always writes a plan, or brings the last one up to date. When something that matters is unclear it asks first, with likely answers to pick from; what you leave open, it decides. Then it goes on by itself. **Plan** in the conversation shows the estimate, what it assumed and the skills it opened. The work goes round a loop:

1. **Design**: the agent sizes the thing and writes the sources that generate it.
2. **Simulate**: the agent writes one script for each simulation the goal needs, such as `simulate_heat.py` and `simulate_stress.py`; OpenVertical runs them at the same time. One that needs another's result waits for it.
3. **Verify**: the agent writes `verify.py`, which measures the delivered files and tests the simulation by another route; OpenVertical runs it. Results an agent only claims are discarded.
4. **Audit**: a second agent with no memory of the work tries to prove it wrong, requirement by requirement.

When numbers decide how good the design is, OpenVertical searches them itself: after the first simulation it builds eight designs across the ranges the agent gave, simulates several at the same time on coarse settings, tries four more around the best, and builds the one that holds every limit with at least 1 % to spare and serves the goal best, such as the lightest. That one is then simulated in full and tested like any other. An agent only gets the work back when no size in the ranges is enough and the shape or the material has to change.

Whatever fails goes back to the stage at fault, and everything after it runs again: a product that misses a limit goes back to Design, a simulation that has not converged or disagrees with an independent method goes back to Simulate, and a weak test goes back to Verify. A wrong simulation or test is fixed before the design is judged by it. After a design change the same scripts simply run again, without an agent. The loop stops when everything passes, after `OPENVERTICAL_FIXES` fixes (**Keep going** allows more), or when the agent gives evidence that no design can meet the goal. Limits that move and checks that disappear between attempts are recorded and given to the auditor.

The status is **verified** only when every check passes and the audit accepts every requirement. **Partial** means something has no proof yet (for example, it needs a physical test); **failed** means a check or requirement still fails.

Everything stays in one window: your goals on the left, the conversation, and the results. **Overview** has the main things on one screen: the simulations side by side or the model, every check with its value and limit (what failed comes first), and the workflow below. While a run works, the checks are the latest ones, and they turn pale once the design they were measured on is being changed. The other tabs show one of these at full size, or the plots, files and report. **Workflow** shows every piece of work as a card: the tool it uses, the numbers it reads, what it measured and how long it took, with wires from each size to the simulations that read it and on to the tests. Point at a card to see only its wires. Click a stage or a card to see what it measured, what failed and what changed. After a search, **Viewer** also shows one simulation in every size that was tried, side by side. Several goals can run at once.

**The product and its parts.** The design agent makes the case, the circuit board and the touch sensor a goal needs as separate files, and one assembly of all of them. The **Viewer** shows each by itself and all together, and follows every new version while the agent works. A switch shows them assembled, exploded, or laid out on a table with their names; a board comes apart into its components when it is looked at alone. **PCB** goes through the board step by step: prompt, schematic, layout, 3D, review, assembly and change, by hand or by pressing play.

**Motion.** On the Motion page a film of a person becomes the motion of a robot, tested in physics. Choose one of ten humanoids of MuJoCo Menagerie, or add your own as a `.zip` with its MJCF or URDF and meshes. The Unitree G1 runs on MimicDuo, a trained controller; the others on a planner that needs no training but sees the whole simulated state, so a pass says that the body and its motors can do it, not that the robot's own software can. A goal can also be a movement: a robot arm that repeats what a person did, a linkage, a gripper. Attach a motion capture file (`.bvh`) or describe the movement. The agent carries it over to the robot within its joint limits, drives it in physics with motors that have real limits, and writes `motion.glb`. The **Viewer** plays it with a time line: every measured signal runs along it with its limit, red where it breaks it, and a ghost shows the motion that was asked for. Drag anywhere on the time line to look at a moment. A humanoid can also do the motion in physics, on its own feet, with the same planner as on the Motion page.

**Learn.** The sleeping bot floats over the work. Click it: it puts its glasses on and turns into a chat window, and back when you click it again. It explains what the agents are doing right now and why, with the physics and the numbers of your own goal. It uses the model picked in the message box, works beside the loop, and does not change its files. The talk stays with the goal, in `lessons`.

**Side by side.** When really different designs could win, the plan offers two or three ways to build it and waits for your pick. Each one you keep gets its own agent, design, simulations and tests, all at the same time, and **Data** plots them against each other. Each costs a whole run of your subscription, so untick what you do not want. A message then changes the design you have open. How many simulations of one design run together depends on the memory that is free: another starts only when there is room for it, and those on the graphics card take turns.

You can write at any time. A message sent while a run works stops it, and the next run takes over from where it was; a question is answered and the work goes on. A message sent in a finished goal starts the next numbered run from a copy of the previous one; **Files** marks what changed and shows the difference. The desktop app shows a download icon at the top right when a newer version is published. **Data** plots every check across runs, and every design a run evaluated in `sweep.json`. The page says whether OpenVertical searched those sizes itself or the agent reported them; reported ones are not run again.

Each run has its own folder under `~/.openvertical/runs/<id>/`. Settings, set before starting the backend: `OPENVERTICAL_RUNS` (folder), `OPENVERTICAL_PARALLEL` (runs at once, default 3), `OPENVERTICAL_FIXES` (fixes before it stops, default 8), `OPENVERTICAL_TIMEOUT_S` (limit per agent turn, default 10800), `OPENVERTICAL_SCRIPT_MINUTES` (limit per simulation or test script, default 5; a plan can ask for more).

**Security:** Claude Code runs commands as your user account; a hook blocks stopping processes by name, which prevents accidents and is not a security boundary. Pi and OpenCode run the same way, with the same guard. Antigravity runs as you without it. Codex and DeepSeek work inside their own sandboxes. With any of them, OpenVertical runs the resulting `simulate.py` and `verify.py` as you, outside any sandbox. Keep the server on `127.0.0.1` and do not offer it to other people without running each goal in a container. Runs use your agent subscription or API budget.

The verification tests certify what they measure, on simulations. They do not replace physical testing or an engineer's sign-off.

The viewer and its data are bundled, so running the app does not require a plotting server. To regenerate them with the raw simulation outputs available locally:

```sh
uv run --locked --project envs/plotting python scripts/build_interactive_plots.py
npm --prefix ui run build
```

## 2. Rerun the CPU studies

Install Docker Engine on Linux or a Docker-compatible desktop runtime configured for Linux containers on Windows/macOS. On Windows with Docker Desktop, select Linux containers and enable WSL integration if you run the tools from WSL. Keep the daemon running. Use these commands from the repo root:

```sh
docker info
docker pull opencfd/openfoam-default:2506
uv sync --locked --project envs/cad-ecad --python 3.12
uv sync --locked --project envs/aero-emag --python 3.12
uv run --locked --project envs/cad-ecad python -m backend.studies.mounting_tab
uv run --locked --project envs/cad-ecad python -m backend.studies.grille_study
uv run --locked --project backend python -m unittest backend.tests.test_mounting_tab_artifacts backend.tests.test_grille_study
```

The grille only needs the CAD environment and Docker. The mounting-tab script calls the aero/magnetics environment as well. The studies replace their saved outputs after a successful rerun; refresh the app to see them. Re-exporting STEP can change the embedded timestamp and its hash.

The tested container image was Linux/amd64. If a native ARM64 image is unavailable, an ARM host needs amd64 emulation or an x86-64 machine for these runs. On a runtime with emulation already enabled, try `DOCKER_DEFAULT_PLATFORM=linux/amd64` before both the pull and the solver commands: in Bash/Zsh, `export DOCKER_DEFAULT_PLATFORM=linux/amd64`; in PowerShell, `$env:DOCKER_DEFAULT_PLATFORM = "linux/amd64"`. Emulated runs may be slower and are not verified here.

## 3. Run the coupled mission and engineering verification

In addition to sections 1–2, allow for the tools below. This is the closest route to the recorded Windows x64 reference setup.

1. Install a compatible **NVIDIA CUDA driver** and confirm `nvidia-smi` works in the same shell that will run OpenVertical. If using WSL2, use the compatible Windows host driver with WSL GPU support. The viewer and CPU studies do not need it. A CPU fallback for some checks does not reproduce a CUDA validation run.
2. Install the **Kelvin CLI** from its [releases](https://github.com/hridaya423/kelvin/releases) or follow its [source build instructions](https://github.com/hridaya423/kelvin/blob/main/docs/development.md). The recorded CLI version was 0.2.0. Make sure `kelvin --version` works from the repo root. For the source route, use Rust and the platform build tools listed upstream; building the desktop UI is not the goal. Install [KiCad](https://www.kicad.org/download/) with stock libraries for independent PCB inspection and CLI checks; the recorded reference used KiCad 10.0.8. Add the relevant tool directories to PATH rather than copying executables into the repo.
3. Place upstream checkouts at the specified paths. The revisions below pin the local Runout and STRING sources used for this setup. The skill repositories are also pinned. If you already have a checkout at one of these paths, inspect it before replacing or switching it. Public source availability is not a blanket license grant; see [third-party notices](../THIRD_PARTY_NOTICES.md).

```sh
git clone https://github.com/Axial-Compute/runout.git vendor/runout
git -C vendor/runout checkout c8a167e3ddc31c0d8cedb65749456f2a40dd87ea
git clone https://github.com/ExcitedButter/String.git vendor/String
git -C vendor/String checkout f39e293a4775f7251f77d71a1070d1760801b5d3
git clone https://github.com/BaratiLab/mechanical-engineering-skills skills/cad-mechanical
git -C skills/cad-mechanical checkout 119b1a946e2ea43784f5d045057b59757a1a7dd1
git clone https://github.com/aklofas/kicad-happy skills/ecad-pcb
git -C skills/ecad-pcb checkout 6b9767e19979cdef91631573753b1547efdbeab9
uv sync --locked --project envs/gpu-sim --python 3.12
uv sync --locked --project envs/newton-contact --python 3.12
uv sync --locked --project envs/string-world --python 3.12
uv run --locked --project envs/gpu-sim runout doctor --json
```

Start **Run two candidates** from the workbench or run the mission from the repo root:

```sh
uv run --locked --project backend python -m backend.run_vertical_slice
```

To run the full engineering verifier instead, use the command below. It reruns the mission; running both commands is unnecessary unless you want both runs. The explicit report path preserves the original published report.

```sh
uv run --locked --project backend python -m backend.tests.test_engineering_analyses --report runs/local_verification_report.json
```

The last check validates bundled summary JSON for the four previously generated STRING World cases. It does **not** regenerate their raw particles, traces, or replay frames. To reproduce the physics generation itself, use the pinned upstream [STRING World instructions](https://github.com/ExcitedButter/String/tree/f39e293a4775f7251f77d71a1070d1760801b5d3/String_World) and the [reference evidence](../runs/engineering_evidence/INDEX.md). Higher-resolution runs may need materially more VRAM. The optional film rebuild also has [separate setup instructions](../media/launch/README.md).

## Hardware

**What the builder actually used:** Acer Nitro AN515-45 laptop, Windows 11 Home x64, AMD Ryzen 5 5600H (6 cores / 12 threads), 16 GB-class RAM (15.4 GiB reported by Windows), and NVIDIA GeForce RTX 3060 Laptop GPU (6 GB VRAM). Local setup checks used Node 24.24.0, npm 12.2.3 and Python 3.14.8 for the gateway on Windows. The published engineering checks are measurements on the reference cases, not benchmark promises for every model.

| Task | Recommended starting point | Why |
| --- | --- | --- |
| Browse saved studies | 4-core CPU, 8 GB RAM, 5 GB free SSD space; browser with WebGL for the 3D viewer | No CUDA or containers needed. |
| Rerun the CAD and CPU airflow examples | 6-core CPU, 16 GB RAM, 20 GB free SSD space | CAD wheels, separate environments and the container take most of the space. Allow about 6 GB of RAM for Docker on a 16 GB host as a starting point. |
| Run the coupled GPU reference suite | 8-core CPU, 32 GB RAM, 8–12 GB NVIDIA VRAM, 40 GB free SSD space | The recorded small cases ran on the 6 GB laptop; extra memory helps when the browser, Docker and solvers are all open. |
| Larger meshes, high-resolution material runs, or multiple heavy jobs | 12+ CPU cores, 64 GB RAM, 16–24 GB NVIDIA VRAM, 80 GB+ free SSD space | Planning guidance only. Check the specific solver, particle count and mesh before committing to a run. |

These are **recommendations**, not tested minimums or a guarantee that a specific high-resolution case fits.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| Git, uv or npm is not found | Open a fresh terminal and check the version commands. In WSL, install Linux tools inside the distribution. |
| Git reports an object-format mismatch | Use a current Git client and create a fresh clone. Do not fetch this SHA-256 repo into an independently initialized SHA-1 repo. |
| Locked install fails | Keep the committed lockfiles. Set up the documented Node/Python version and matching CPU architecture in a fresh clone. Check the first missing wheel or network error; do not silently regenerate the locks. |
| Port 8000 is in use | Stop the other local service, or use `--port 8010` in the one-server setup and open that same port. Pass the new URL to the smoke test. The Vite dev proxy expects port 8000 unless you update its config. |
| Browser shows no 3D or WebGPU | Try a current browser with hardware acceleration. The data, PNG results, STEP downloads and saved replays can still be inspected without the fast rendering path. |
| Docker cannot connect or cannot mount a path | Start the Docker service and use Linux containers. Give the runtime access to both the checkout and your system temporary directory. On WSL, enable integration for the active distribution. |
| `nvidia-smi` fails or a run runs out of VRAM | Use the viewer or CPU study first. For CUDA, check driver visibility in the same environment, close GPU-heavy apps, or use a larger NVIDIA machine. Closing browser tabs is not a substitute for enough solver memory. |
| Nothing can be sent | No agent is ready. Open **Bench** at the lower left and sign in to one. |
| A fresh browser does not see rebuilt results | Refresh the study tab. If you rebuilt the UI itself, run `npm --prefix ui run build` again and restart the server. |

[Architecture notes](../openvertical_blueprint.md) · [Original evidence index](../runs/engineering_evidence/INDEX.md)
