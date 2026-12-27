"""Rebuild the mounting-tab reference study. Run in envs/cad-ecad from the repo root."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from itertools import permutations, product
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "runs" / "mounting_tab"
IMAGE = "opencfd/openfoam-default:2506"
# Two non-overlapping CAD primitives, XYZ dimensions and origins in millimetres.
BOXES = [((0, 0, -8), (50, 4, 16)), ((40, 4, -8), (10, 14, 16))]
CORNERS = np.array([(0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1)])
SECTION = [(0,0),(50,0),(50,18),(40,18),(40,4),(0,4)]


def plotting():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.style.use("dark_background")
    return plt


def write_plot(fig, ax, path, title):
    fig.patch.set_facecolor("#151619")
    ax.set_facecolor("#151619")
    ax.set_title(title, loc="left", pad=12)
    ax.set_aspect("equal")
    fig.savefig(path, dpi=135, bbox_inches="tight", facecolor=fig.get_facecolor())


def mesh(cad, step):
    from build123d import Vector
    xyz = np.stack(np.meshgrid(
        np.linspace(0, 50, round(50/step)+1), np.linspace(0, 18, round(18/step)+1),
        np.linspace(-8, 8, 9), indexing="ij"), axis=-1)
    offsets = [[(0,0,0), tuple(np.eye(3, dtype=int)[a]), tuple(1-np.eye(3, dtype=int)[c]), (1,1,1)]
               for a, _, c in permutations(range(3))]
    from functools import lru_cache
    @lru_cache(maxsize=None)
    def inside_xy(i, j):
        mid = (xyz[i,j,0] + xyz[i+1,j+1,0]) / 2
        return cad.is_inside(Vector(mid[0], mid[1], 0))
    elements = []
    for index in np.ndindex(tuple(np.array(xyz.shape[:3])-1)):
        if not inside_xy(*index[:2]):
            continue
        for tet in offsets:
            indices = np.ravel_multi_index((np.array(tet)+index).T, xyz.shape[:3])
            elements.append(indices)
    used, t = np.unique(elements, return_inverse=True)
    return xyz.reshape(-1,3)[used], t.reshape(-1,4)


def structural(cad, step, out=None):
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve
    x,t = mesh(cad, step)
    verts = x[t]
    a = np.concatenate((np.ones((len(t),4,1)), verts), axis=2)
    volume = abs(np.linalg.det(a))/6
    grad = np.linalg.inv(a)[:,1:,:]
    b = np.zeros((len(t),6,12))
    for i in range(4):
        dx,dy,dz = grad[:,:,i].T
        j = 3*i
        b[:,0,j],b[:,1,j+1],b[:,2,j+2] = dx,dy,dz
        b[:,3,j],b[:,3,j+1] = dy,dx
        b[:,4,j+1],b[:,4,j+2] = dz,dy
        b[:,5,j],b[:,5,j+2] = dz,dx
    E, nu, load = 69000, .33, 30
    shear = E/(2*(1+nu))
    lam = E*nu/((1+nu)*(1-2*nu))
    d = np.diag([2*shear]*3+[shear]*3)
    d[:3,:3] += lam
    ke = (b.transpose(0,2,1)@d@b)*volume[:,None,None]
    dofs = (3*t[:,:,None]+np.arange(3)).reshape(-1,12)
    k = coo_matrix((ke.ravel(), (np.broadcast_to(dofs[:,:,None], ke.shape).ravel(),
                                 np.broadcast_to(dofs[:,None,:], ke.shape).ravel())),
                   shape=(x.size,x.size)).tocsr()
    faces = np.sort(t[:,[(0,1,2),(0,1,3),(0,2,3),(1,2,3)]].reshape(-1,3), axis=1)
    faces,count = np.unique(faces, axis=0, return_counts=True)
    faces = faces[count==1]
    end = faces[np.all(np.isclose(x[faces,0],50), axis=1)]
    tri = x[end]
    areas = np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)/2
    f = np.zeros(x.size)
    np.add.at(f, (3*end+1).ravel(), np.repeat(-load*areas/areas.sum()/3,3))
    fixed = np.repeat(np.isclose(x[:,0],0),3)
    u = np.zeros_like(f)
    u[~fixed] = spsolve(k[~fixed][:,~fixed], f[~fixed])
    r = k@u-f
    reaction = r.reshape(-1,3).sum(axis=0)
    if np.linalg.norm(reaction-[0,load,0]) > 1e-6 or abs(volume.sum()-cad.volume) > 1e-5:
        raise RuntimeError("FEA force balance or CAD volume match failed")
    s = (d@b@u[dofs,None]).squeeze(-1)
    vm = np.sqrt(.5*((s[:,0]-s[:,1])**2+(s[:,1]-s[:,2])**2+(s[:,2]-s[:,0])**2)+3*(s[:,3:]**2).sum(axis=1))
    tip = float(f@u/load)
    if out:
        from matplotlib.collections import PolyCollection
        plt = plotting()
        fig,ax = plt.subplots(figsize=(8,4.3),layout="constrained")
        # Stress from the layer adjacent to z=0; average the six tetrahedra in each XY cell.
        center = verts.mean(axis=1)
        h = step
        dx,dy = center[(center[:,2]>=0)&(center[:,2]<2),:2].T
        keys = np.c_[np.floor(dx/h)*h, np.floor(dy/step)*step]
        grid, idx, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
        values = np.bincount(idx, weights=vm[(center[:,2]>=0)&(center[:,2]<2)])/counts
        polygons = grid[:,None,:] + np.array([[0,0],[h,0],[h,step],[0,step]])
        coll = PolyCollection(polygons, array=values, cmap="magma", edgecolors="none")
        ax.add_collection(coll); ax.autoscale(); ax.set(xlabel="x (mm)",ylabel="y (mm)")
        fig.colorbar(coll,ax=ax,label="von Mises stress (MPa)")
        write_plot(fig,ax,out/"fea.png","Structural FEA · mid-width stress")
        plt.close(fig)
    return {"tetrahedra":len(t),"tip_mm":tip,"p95_stress_mpa":float(np.percentile(vm,95)),
            "reaction_n":float(reaction[1]),"free_residual_n":float(np.linalg.norm(r[~fixed]))}


def foam_list(text, expr):
    data = re.search(expr+r"\s*nonuniform\s+List<\w+>\s+\d+\s*\((.*?)\)\s*;",text,re.S)
    if not data:
        raise RuntimeError("OpenFOAM field not found: "+expr)
    return np.fromstring(data.group(1).replace("("," ").replace(")"," "),sep=" ")


def aerodynamics(cad, out):
    from build123d import Vector
    from backend.workers.openfoam_worker import _channel, _hdr, _write
    inlet = .02
    xs,ys,zs = [-60,0,40,50,140],[-40,0,4,18,60],[-8,8]
    indices = list(product(range(len(xs)),range(len(ys)),range(2)))
    vertices = {k:i for i,k in enumerate(indices)}
    lines = [f"({xs[i]} {ys[j]} {zs[k]})" for i,j,k in indices]
    blocks = {}
    solid_area = 0
    for i,j in product(range(len(xs)-1),range(len(ys)-1)):
        dx,dy = xs[i+1]-xs[i],ys[j+1]-ys[j]
        if cad.is_inside(Vector(xs[i]+dx/2,ys[j]+dy/2,0)):
            solid_area += dx*dy
            continue
        n = [vertices[tuple(k)] for k in CORNERS+[i,j,0]]
        blocks[(i,j)] = (n,dx,dy)
    if abs(solid_area*16 - cad.volume) > 1e-5:
        raise RuntimeError("CFD cutout does not match STEP volume")
    patches = {key:[] for key in ("inlet","outlet","walls","part","frontAndBack")}
    for (i,j),(n,_,_) in blocks.items():
        sides = [(-1,0,[0,4,7,3],"inlet"),(1,0,[1,2,6,5],"outlet"),
                 (0,-1,[0,1,5,4],"walls"),(0,1,[3,7,6,2],"walls")]
        for di,dj,face,key in sides:
            q,r = i+di,j+dj
            if (q,r) not in blocks:
                boundary = key if not (0<=q<len(xs)-1 and 0<=r<len(ys)-1) else "part"
                patches[boundary].append([n[p] for p in face])
        patches["frontAndBack"] += [[n[p] for p in f] for f in ([0,3,2,1],[4,5,6,7])]
    with tempfile.TemporaryDirectory(prefix="openvertical-cfd-") as folder:
        case = Path(folder)
        _channel(case)
        dict_blocks = "\n".join(f"hex ({' '.join(map(str,n))}) ({round(dx/.8)} {round(dy/.8)} 1) simpleGrading (1 1 1)"
                              for n,dx,dy in blocks.values())
        dict_patches = "\n".join(f"{k} {{ type {('empty' if k=='frontAndBack' else 'wall' if k in ('walls','part') else 'patch')}; faces ({' '.join('('+' '.join(map(str,face))+')' for face in faces)}); }}"
                                  for k,faces in patches.items())
        _write(case/"system/blockMeshDict",_hdr("dictionary","blockMeshDict")+
               f"scale 0.001;\nvertices ({' '.join(lines)});\nblocks ({dict_blocks});\nedges ();\nboundary ({dict_patches});\n")
        for field,bc in [("U","noSlip"),("p","zeroGradient")]:
            p=case/"0"/field
            p.write_text(p.read_text().replace("    walls",f"    part {{ type {bc}; }}\n    walls").replace("(0.05 0 0)", f"({inlet} 0 0)"))
        dict_path=case/"system/controlDict"
        dict_path.write_text(dict_path.read_text().replace("endTime 200","endTime 1500").replace("writeInterval 1;","writeInterval 50;"))
        p = case/"system/fvSolution"
        p.write_text(p.read_text().replace("consistent yes","consistent no").replace("relTol 0.1;","relTol 0.01;"))
        p = case/"constant/transportProperties"
        p.write_text(p.read_text().replace("1e-5","1.5e-5"))
        args = ["docker","run","--rm","--mount",f"type=bind,source={case.as_posix()},target=/case",
                "--entrypoint","/bin/bash",IMAGE,"-lc",
                "cd /case && blockMesh > log.mesh 2>&1 && checkMesh > log.check 2>&1 && simpleFoam > log.solve 2>&1 && postProcess -func writeCellCentres -latestTime > log.centres 2>&1"]
        try:
            subprocess.run(args,check=True,timeout=300)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            logs = [f.read_text(errors="replace")[-1500:] for f in sorted(case.glob("log.*"))]
            raise RuntimeError("OpenFOAM case failed:\n" + "\n".join(logs)) from exc
        last = max((p for p in case.iterdir() if p.is_dir() and p.name.isdigit()),key=lambda p:int(p.name))
        pos = foam_list((last/"C").read_text(),"internalField").reshape(-1,3)
        u = foam_list((last/"U").read_text(),"internalField").reshape(-1,3)
        p = foam_list((last/"p").read_text(),"internalField")
        log = (case/"log.solve").read_text()
        mass = float(re.findall(r"global\s*=\s*([-+.0-9eE]+)",log)[-1])
        if "Mesh OK." not in (case/"log.check").read_text() or not np.isfinite(u).all() or abs(mass)>1e-4:
            raise RuntimeError("OpenFOAM mesh/field/continuity check failed")
        speed = np.linalg.norm(u,axis=1)
        if speed.max() <= inlet or not np.isfinite(p).all():
            raise RuntimeError("Expected a finite flow speedup around the tab")
        plt = plotting()
        from matplotlib.patches import Polygon
        fig,ax=plt.subplots(figsize=(9,4.8),layout="constrained")
        artist=ax.tripcolor(pos[:,0]*1000,pos[:,1]*1000,speed,shading="gouraud",cmap="viridis")
        ax.add_patch(Polygon(SECTION,fc="#17181c",ec="white",lw=1.2))
        ax.set(xlabel="x (mm)",ylabel="y (mm)")
        fig.colorbar(artist,ax=ax,label="air speed (m/s)")
        write_plot(fig,ax,out/"airflow.png","Airflow around the CAD section")
        plt.close(fig)
        return {"cells":len(u),"peak_m_s":float(speed.max()),"inlet_m_s":inlet,"continuity_global":mass,
                "iterations":int(last.name),"converged":"solution converged" in log.lower()}


def magnetics(out):
    import magpylib as mag
    polarization = .10  # tesla; prescribed uniformly along +Y, not material solved
    sources = []
    specs = json.loads((out/"geometry.json").read_text())
    for origin,dim in specs["boxes_mm"]:
        origin,dim = np.array(origin)*1e-3,np.array(dim)*1e-3
        sources.append(mag.magnet.Cuboid(dimension=dim,position=origin+dim/2,polarization=(0,polarization,0)))
    source = mag.Collection(*sources)
    probes = np.array([[.03,.025,0],[.03,.1,0],[.03,1.0,0]])
    b = source.getB(probes)
    moment = polarization*specs["volume_mm3"]*1e-9/(4*np.pi*1e-7)
    dipole = 2e-7*moment
    err = abs(b[-1,1]-dipole)/dipole
    if not np.isfinite(b).all() or err>.08 or b[0,1]<=0 or np.any(np.diff(np.linalg.norm(b,axis=1))>=0):
        raise RuntimeError("Magnetic field or far-field dipole check failed")
    x,y=np.linspace(-20,70,180),np.linspace(-18,55,146)
    xx,yy=np.meshgrid(x,y)
    xyz=np.stack([xx,yy,np.zeros_like(xx)],axis=-1)*1e-3
    field=source.getB(xyz)
    plt = plotting()
    from matplotlib.patches import Polygon
    fig,ax=plt.subplots(figsize=(8,4.9),layout="constrained")
    import matplotlib.colors as colors
    artist=ax.pcolormesh(x,y,np.linalg.norm(field,axis=-1)*1e3,cmap="plasma",norm=colors.LogNorm(vmin=.05,vmax=100))
    ax.add_patch(Polygon(SECTION,fc="#17181c",ec="white",lw=1.2))
    ax.scatter(30,25,marker="+",color="white",s=100)
    ax.set(xlabel="x (mm)",ylabel="y (mm)")
    fig.colorbar(artist,ax=ax,label="magnetic flux density |B| (mT)")
    write_plot(fig,ax,out/"magnetics.png","Magnetostatics · mid-width field")
    plt.close(fig)
    (out/"magnetics.json").write_text(json.dumps({"probe_mt":float(np.linalg.norm(b[0])*1000),
        "dipole_delta_pct":float(err*100),"polarization_t":polarization},indent=2)+"\n")


def run_study(out):
    from build123d import Align,Box,Pos,export_step,export_stl,import_step
    import trimesh
    out.mkdir(parents=True,exist_ok=True)
    cad=None
    for origin,dim in BOXES:
        box=Pos(*origin)*Box(*dim,align=(Align.MIN,)*3)
        cad=box if cad is None else cad+box
    step=out/"mounting_tab.step"
    export_step(cad,step)
    cad=import_step(step)
    export_stl(cad,out/"mounting_tab.stl")
    view=trimesh.load(out/"mounting_tab.stl",force="mesh")
    if not view.is_watertight or len(cad.solids())!=1 or not np.isclose(view.volume,cad.volume):
        raise RuntimeError("CAD round trip failed: expected one closed solid")
    view.export(out/"mounting_tab.glb")
    geom={"volume_mm3":cad.volume,"boxes_mm":BOXES,"step_sha256":hashlib.sha256(step.read_bytes()).hexdigest()}
    (out/"geometry.json").write_text(json.dumps(geom,indent=2)+"\n")
    print("CAD exported",flush=True)
    coarse=structural(cad,.5)
    fine=structural(cad,.4,out)
    change=100*abs(fine["tip_mm"]-coarse["tip_mm"])/fine["tip_mm"]
    if change>15 or not 0.01<fine["tip_mm"]<1:
        raise RuntimeError(f"FEA deflection check failed: {coarse=} {fine=} {change=}")
    print("FEA solved",flush=True)
    aero=aerodynamics(cad,out)
    print("OpenFOAM solved",flush=True)
    subprocess.run(["uv","run","--project","envs/aero-emag","python","-m","backend.studies.mounting_tab",
                    "--magnetics","--output",str(out)],cwd=ROOT,check=True,timeout=180,
                   env={key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"})
    report={"geometry":geom,"fea":{**fine,"coarse":coarse,"mesh_change_pct":change,"load_n":30},
            "airflow":aero,"magnetics":json.loads((out/"magnetics.json").read_text())}
    (out/"study.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--magnetics", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output",type=Path,default=OUT)
    args=parser.parse_args()
    out=args.output.resolve()
    if args.magnetics:
        magnetics(out)
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    # Keep the saved case intact if any solver fails during a rebuild.
    with tempfile.TemporaryDirectory(prefix="mounting-tab-", dir=out.parent) as staging:
        stage = Path(staging)
        run_study(stage)
        out.mkdir(parents=True, exist_ok=True)
        for name in ("mounting_tab.step", "mounting_tab.stl", "mounting_tab.glb", "geometry.json",
                     "fea.png", "airflow.png", "magnetics.png", "study.json"):
            (stage/name).replace(out/name)


if __name__=="__main__":
    main()
