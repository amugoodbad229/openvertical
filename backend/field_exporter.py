import matplotlib
import numpy as np
import trimesh


def export_scalar_glb(
    stl_path: str,
    vertex_scalars: np.ndarray,
    out_glb_path: str,
    cmap: str = "turbo",
    subdivisions: int = 0,
) -> str:
    """Maps GPU continuum scalar fields (von Mises Stress, Temp, Velocity, |B|) onto mesh vertices for Three.js."""
    mesh = trimesh.load(stl_path, force="mesh")
    for _ in range(int(subdivisions)):
        mesh = mesh.subdivide()
    vertex_scalars = np.asarray(vertex_scalars, dtype=float).ravel()
    if len(vertex_scalars) != len(mesh.vertices):
        vertex_scalars = np.resize(vertex_scalars, len(mesh.vertices))
    v_min, v_max = float(vertex_scalars.min()), float(vertex_scalars.max())
    normed = (vertex_scalars - v_min) / (v_max - v_min + 1e-12)
    colormap = matplotlib.colormaps[cmap]
    rgba = (colormap(normed) * 255).astype(np.uint8)
    mesh.visual.vertex_colors = rgba
    mesh.export(out_glb_path)
    return out_glb_path
