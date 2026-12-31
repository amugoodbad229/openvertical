OpenVertical solid screening
============================

The coupled workflow uses scikit-fem to assemble a steady thermal problem
and a small-strain, isotropic linear elastic solid. It transfers temperature
to the same tetrahedral mesh and combines thermal strain with mechanical
tractions. Native ovfem runs PCG on the selected graphics adapter. Meshing,
assembly, FP64 defect correction and postprocessing use the host. The
coupled driver defaults to gpu="force" and rejects a missing solver or a
residual above tolerance. The transient heat API also accepts gpu="force".

From the repository root in PowerShell, use a fresh output path for each study::

    $env:PYTHONPATH = "."
    cargo +stable-x86_64-pc-windows-msvc build --manifest-path solvers/ovfem/Cargo.toml --release --locked
    $env:OPENVERTICAL_OVFEM = (Resolve-Path solvers/ovfem/target/release/ovfem.exe).Path
    uv run --project envs/fem --frozen python -m unittest discover -s envs/fem -v
    uv run --project envs/fem --frozen python scripts/fem_string_rod.py runs/run_example_rod
    uv run --project envs/fem --frozen python scripts/fem_sleeve.py runs/run_example_sleeve
    uv run --project envs/fem --frozen python scripts/fem_step_check.py runs/run_example_sleeve

The rod check requires the String World checkout. It reads the upstream mesh
and checks uniform thermal expansion plus axial tension against the exact
small-strain solution. It does not run the nonlinear String twist scene.
The sleeve checks require no vendor checkout. Set OV_DEVICE to a substring
of a GPU name and OV_BACKEND to vulkan, dx12 or metal to override selection.

Using another part
------------------

Import ovfem and ovsolid from backend.agent_kit. For a STEP model in mm,
use ovfem.mesh(path, size=3, order=1).scaled(.001). For a String tet asset,
use ovsolid.string_mesh(path, metres_per_unit=1.) if its coordinates are in
metres. Apply scene transforms, constraints, materials and loads explicitly.
Use only a single connected body. Check imported geometry and surface
selections, including the loaded area, before accepting the applied load.

See scripts/fem_sleeve.py for the complete load setup. The solver takes
Cartesian tractions in Pa, surface heat flux positive inward in W/m²,
generation in W/m³ and film coefficients in W/(m² K). At least one exterior
surface must exchange heat. Constraints specify zero movement by vertex and
axis. Evaluate material data and service allowables for the temperature
range of interest. The example uses hypothetical values.

Result.save writes temperature and stress GLBs, raw SI arrays and a JSON
balance report. Peak stress uses quadrature values. Viewer stresses average
adjacent elements. Temperature is in °C, displacement in m and stress in Pa.
The symmetric example displays one eighth of the part. The STEP check
uses the full part with a different datum for rigid displacement.

Review three systematically refined grids in coarse-to-fine order. Keep
the same CAD, physics, support surfaces and load areas. The automatic
checks compare settings and bounding boxes, which cannot establish shape
identity. Review stress concentrations separately. Singular maxima and
oscillating refinement histories cannot establish mesh independence.

The example compares the sleeve temperature with steady radial conduction.
The insulated-wire test uses the two-region problem in scikit-fem Example 17
with independent dimensions and coefficients. For its equations see
https://scikit-fem.readthedocs.io/en/latest/listofexamples.html .
Mesh interchange uses https://pypi.org/project/meshio/ .

Manufacturing scope
-------------------

sleeve_fit checks an ideal concentric straight through-bore, stock wall,
nominal tool access and reach, and endpoint radial clearance using bilateral
diameter tolerances. The sleeve example applies the peak calculated movement
plus estimated discretization uncertainty as an outward allowance. Its
shaft and housing limits include assumed service conditions. This is a
screen for a turned part. Runout, surface finish, tolerance-dependent
contact, temperature-dependent properties, local plasticity, fatigue,
tool paths and process capability need separate evidence. Every report
keeps experimental validation and manufacturing release false.
