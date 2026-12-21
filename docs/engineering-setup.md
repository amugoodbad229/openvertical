# OpenVertical setup

Start with **View saved studies**. Install solvers only for the jobs you want to rerun. The workbench does not require a model provider or paid subscription to display evidence or run the predefined local solver workflows.

| Goal | What you need | Platform scope |
| --- | --- | --- |
| View saved studies, download CAD and replay simulations | Git, uv, Node.js 24/npm, modern browser | Windows, macOS or Linux; no NVIDIA GPU required. WebGL is used for interactive 3D. |
| Rerun the mounting-tab or grille studies | Above, Python 3.12 via uv, CAD environment and Docker; magnetic environment for mounting tab | CPU runs. Verified on Windows x64. Linux and macOS depend on compatible wheels and a working container; Intel and Apple Silicon Macs are not locally verified. |
| Run the coupled reference mission and engineering verification | Above plus solver environments, Runout, STRING Agent, the engineering skill repos, Kelvin, and the recommended NVIDIA driver | Recorded reference run on Windows x64 with CUDA. NVIDIA-equipped Linux x64 is a target, not a verified full rerun. No native CUDA path on macOS. |
| Regenerate upstream material simulations | Upstream per-case setup, exact assets, compatible NVIDIA CUDA environment for GPU runs; C++ toolchain for the CPU filament example | Separate from replay and from the verification command. The repository ships replay frames and verification summaries, not the raw solver outputs. |

## 1. View saved studies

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
uv run --locked --project backend uvicorn backend.server:app --host 127.0.0.1 --port 8000
```

Leave that terminal running and open **http://127.0.0.1:8000**. Start with **CAD Study → Mounting tab**, **Grille Study**, **Simulations**, or **Verification**. A fresh checkout does not contain locally generated cooling-duct candidate folders. A blank live workbench is normal until the local mission has run; the saved-study tabs work immediately.

In a second terminal in the repo root, run:

```sh
node scripts/smoke_workbench.mjs
```

It checks the UI, API, WebSocket, four replay downloads and sampled frames, CAD/flow artifacts, and verification report. It does not start any solvers. If you cannot run the app, you can still download the public [mounting-tab](../runs/mounting_tab/README.md) and [grille](../runs/grille_study/README.md) files.

Clean-checkout verification: the locked backend install, frontend install/build, and single-server smoke test passed on **Windows 11 x64** and **Ubuntu 24.04 x86-64 under WSL2**. The Windows development proxy also passed. macOS is documented but was not tested on a Mac; GPU and optional solver paths are not covered by the smoke test.

**Developing the UI:** keep the backend running on port 8000 and run `npm --prefix ui run dev` in a second terminal. Visit **http://127.0.0.1:5173**. The dev server proxies API, artifacts and WebSocket requests. Run `node scripts/smoke_workbench.mjs http://127.0.0.1:5173` to check that path. Serve only on loopback; the local app is not a hardened public service.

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
uv sync --locked --project envs/contact-sim --python 3.12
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
| Fresh workbench has no run cards | Open the bundled study tabs. Run a local mission only after its solver dependencies have been installed. |
| A fresh browser does not see rebuilt results | Refresh the study tab. If you rebuilt the UI itself, run `npm --prefix ui run build` again and restart the server. |

[Architecture notes](../openvertical_blueprint.md) · [Original evidence index](../runs/engineering_evidence/INDEX.md)
