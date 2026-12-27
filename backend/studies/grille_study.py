"""Stationary ventilation grille: compare 40 and 20 mm streamwise depths."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

import numpy as np

from backend.studies.mounting_tab import CORNERS, IMAGE, ROOT, foam_list, plotting
from backend.workers.openfoam_worker import _channel, _hdr, _write

OUT = ROOT / "runs" / "grille_study"
DEPTHS = (40, 20)
PITCH = 10
OPENING = 8
INLET = 0.05
DENSITY = 1.2
VISCOSITY = 1.5e-5


def model(depth, out):
    from build123d import Align, Box, Pos, export_step, import_step
    width = 3 * PITCH
    part = Pos(0,-width/2,-width/2)*Box(depth,width,width,align=(Align.MIN,)*3)
    for y,z in product((-PITCH,0,PITCH), repeat=2):
        part -= Pos(-1,y-OPENING/2,z-OPENING/2)*Box(depth+2,OPENING,OPENING,align=(Align.MIN,)*3)
    dest = out/f"grille-{depth}.step"
    export_step(part,dest)
    reopened = import_step(dest)
    expected = depth*(width**2-9*OPENING**2)
    if len(reopened.solids()) != 1 or not np.isclose(reopened.volume,expected):
        raise RuntimeError("CAD aperture or volume check failed")
    return {"file":dest.name, "cad_volume_mm3":float(reopened.volume),
            "sha256":hashlib.sha256(dest.read_bytes()).hexdigest()}, reopened


def flow_case(depth, cell, root):
    cross = [-PITCH/2,-OPENING/2,OPENING/2,PITCH/2]
    xs, ys, zs = [-15,0,depth,65], cross, cross
    case = root/f"d{depth}-h{cell}"
    case.mkdir()
    _channel(case)
    coords = (xs,ys,zs)
    ijks = list(product(range(4),repeat=3))
    ids = {ijk:i for i,ijk in enumerate(ijks)}
    vertices = ["("+" ".join(str(axis[n]) for axis,n in zip(coords,ijk))+")" for ijk in ijks]
    blocks = {}
    for ijk in product(range(3),repeat=3):
        i,j,k = ijk
        if i==1 and (j,k)!=(1,1):
            continue
        n = [ids[tuple(v)] for v in CORNERS+ijk]
        sizes = tuple(round((axis[q+1]-axis[q])/cell) for axis,q in zip(coords,ijk))
        blocks[ijk] = (n,sizes)
    patches = {key:[] for key in ("inlet","outlet","symY0","symY1","symZ0","symZ1","grille")}
    sides = [((-1,0,0),(0,4,7,3),"inlet"),((1,0,0),(1,2,6,5),"outlet"),
             ((0,-1,0),(0,1,5,4),"symY0"),((0,1,0),(3,7,6,2),"symY1"),
             ((0,0,-1),(0,3,2,1),"symZ0"),((0,0,1),(4,5,6,7),"symZ1")]
    for ijk,(n,_) in blocks.items():
        for offset,face,key in sides:
            neighbor = tuple(a+b for a,b in zip(ijk,offset))
            if neighbor not in blocks:
                patch = key if any(q<0 or q>2 for q in neighbor) else "grille"
                patches[patch].append("("+" ".join(str(n[v]) for v in face)+")")
    patch_type = {key: "symmetryPlane" if key.startswith("sym") else
                  "wall" if key=="grille" else "patch" for key in patches}
    bcs = "\n".join(f"{key} {{ type {patch_type[key]}; faces ({' '.join(faces)}); }}"
                    for key,faces in patches.items())
    hexes = "\n".join("hex ("+" ".join(map(str,n))+") ("+" ".join(map(str,sizes))+") simpleGrading (1 1 1)"
                       for n,sizes in blocks.values())
    _write(case/"system/blockMeshDict",_hdr("dictionary","blockMeshDict")+
           f"scale 0.001;\nvertices ({' '.join(vertices)});\nblocks ({hexes});\nedges ();\nboundary ({bcs});\n")
    for field in ("U","p"):
        p = case/"0"/field
        orig = p.read_text().split("    walls")[0]
        extra = "".join(f"    {key} {{ type symmetryPlane; }}\n" for key in patches if key.startswith("sym"))
        wall = "noSlip" if field=="U" else "zeroGradient"
        initial = f"uniform ({INLET} 0 0)" if field=="U" else "uniform 0"
        orig = re.sub(r"(?<=internalField ).+?(?=;)",initial,orig)
        p.write_text(orig+extra+f"    grille {{ type {wall}; }}\n}}\n")
    p = case/"constant/transportProperties"
    p.write_text(p.read_text().replace("1e-5",str(VISCOSITY)))
    p = case/"system/controlDict"
    p.write_text(p.read_text().replace("endTime 200","endTime 1800").replace("writeInterval 1;","writeInterval 100;"))
    p = case/"system/fvSolution"
    p.write_text(p.read_text().replace("consistent yes","consistent no").replace("relTol 0.1;","relTol 0.01;"))
    cmd = ["docker","run","--rm","--mount",f"type=bind,source={case.as_posix()},target=/case",
           "--entrypoint","/bin/bash",IMAGE,"-lc",
           "cd /case && blockMesh > mesh.log 2>&1 && checkMesh > check.log 2>&1 && simpleFoam > solve.log 2>&1 && postProcess -func writeCellCentres -latestTime > centres.log 2>&1"]
    try:
        subprocess.run(cmd,check=True,timeout=300)
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
        raise RuntimeError("\n".join(log.read_text(errors="replace")[-2000:] for log in case.glob("*.log"))) from exc
    log = (case/"solve.log").read_text()
    final = max((d for d in case.iterdir() if d.is_dir() and d.name.isdigit()),key=lambda d:int(d.name))
    points = foam_list((final/"C").read_text(),"internalField").reshape(-1,3)*1000
    speed = np.linalg.norm(foam_list((final/"U").read_text(),"internalField").reshape(-1,3),axis=1)
    pressure = foam_list((final/"p").read_text(),"internalField")*DENSITY
    # Uniform face area and zero-gradient inlet pressure; the fixed outlet pressure is zero gauge.
    inlet_mask = np.isclose(points[:,0],points[:,0].min())
    drop = float(np.mean(pressure[inlet_mask]))
    residual = float(re.findall(r"global\s*=\s*([-+.0-9eE]+)",log)[-1])
    converged = "solution converged" in log.lower()
    if ("Mesh OK." not in (case/"check.log").read_text() or not np.isfinite(speed).all()
            or not np.isfinite(pressure).all() or abs(residual)>1e-6 or drop<=0 or not converged):
        raise RuntimeError(f"Grille {depth} mm, mesh {cell} mm did not verify: "
                           f"continuity={residual}, pressure={drop}, converged={converged}, iteration={final.name}")
    result = {"mesh_mm":cell,"cells":len(points),"pressure_drop_pa":drop,"peak_speed_m_s":float(speed.max()),
              "continuity_global":residual,"iterations":int(final.name),"converged":converged}
    print(depth, result, flush=True)
    return result,(points,speed)


def cad_preview(out, shapes):
    from build123d import Vector

    plt = plotting()
    fig, axes = plt.subplots(1, 2, figsize=(8.8, 3.3))
    fig.patch.set_facecolor("#151619")
    fig.subplots_adjust(left=.02, right=.98, bottom=.02, top=.88, wspace=.04)
    eye = np.array([-.72,-.51,.47])
    eye /= np.linalg.norm(eye)
    right = np.cross([0,0,1],eye)
    right /= np.linalg.norm(right)
    up = np.cross(eye,right)
    yy,xx = np.mgrid[:360,:480]
    for ax, solid, depth in zip(axes, shapes, DEPTHS):
        points, elements = solid.tessellate(0.1)
        coords = np.array([(p.X,p.Y,p.Z) for p in points])
        triangles = coords[np.array(elements)]
        normal = np.cross(triangles[:,1]-triangles[:,0], triangles[:,2]-triangles[:,0])
        normal /= np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-10)
        canvas = np.broadcast_to(np.array([21,22,25],dtype=np.uint8),(360,480,3)).copy()
        zbuf = np.full((360,480),-np.inf)
        for face,direction in zip(triangles,normal):
            if solid.is_inside(Vector(*(face.mean(axis=0)+direction*.01))):
                direction = -direction
            face = face - [20,0,0]
            u, v, z = face@right*6.4+240, -(face@up)*6.4+180, face@eye
            matrix = np.array([u,v,np.ones(3)])
            if abs(np.linalg.det(matrix))<1e-9:
                continue
            a,b,c = np.linalg.inv(matrix) @ np.stack([xx.ravel(), yy.ravel(), np.ones(xx.size)])
            depth_pixels = (a*z[0]+b*z[1]+c*z[2]).reshape(yy.shape)
            hit = ((a>=-1e-8)&(b>=-1e-8)&(c>=-1e-8)).reshape(yy.shape) & (depth_pixels>zbuf)
            shade = .61 + .33*np.clip(direction@np.array([-.64,-.4,.65]),-1,1)
            canvas[hit] = np.array([.87,.93,1])*shade*255
            zbuf[hit] = depth_pixels[hit]
        ax.imshow(canvas)
        ax.set_axis_off()
        ax.set_title(f"{int(100*depth/DEPTHS[0])}% chord · {depth} mm",pad=0)
    fig.savefig(out/"cad.png",dpi=145,facecolor=fig.get_facecolor())
    plt.close(fig)


def comparison_plot(out, cases, fields):
    from matplotlib.patches import Rectangle
    plt = plotting()
    fig,axes=plt.subplots(2,1,figsize=(8.8,3.9),layout="constrained",sharex=True)
    fig.patch.set_facecolor("#151619")
    vmax=max(c["fine"]["peak_speed_m_s"] for c in cases)
    for ax,case,(points,speed) in zip(axes,cases,fields):
        mid = np.isclose(points[:,2], min(z for z in np.unique(points[:,2]) if z>0))
        x,y = points[mid,:2].T
        image = ax.tripcolor(x,y,speed[mid],shading="gouraud",cmap="viridis",vmin=0,vmax=vmax)
        for bottom in (-5,4):
            ax.add_patch(Rectangle((0,bottom),case["depth_mm"],1,fc="#1c1d22",ec="white",lw=.8))
        ax.set(title=f'{case["chord_pct"]}% chord · {case["depth_mm"]} mm',
               ylabel="Height (mm)", aspect="equal",
               xlim=(-15,65),ylim=(-5,5),facecolor="#151619")
    axes[-1].set_xlabel("Streamwise distance (mm)")
    fig.colorbar(image, ax=axes,label="Air speed (m/s)",fraction=.036,shrink=.9)
    fig.savefig(out/"velocity.png",dpi=145,facecolor=fig.get_facecolor())
    plt.close(fig)


def main():
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="openvertical-grille-") as work:
        root=Path(work)
        models, shapes = zip(*(model(depth,root) for depth in DEPTHS))
        cad_preview(root, shapes)
        def study(depth):
            coarse,_=flow_case(depth,1,root)
            fine,field=flow_case(depth,.5,root)
            delta=abs(coarse["pressure_drop_pa"]-fine["pressure_drop_pa"])/fine["pressure_drop_pa"]*100
            return {"depth_mm":depth,"chord_pct":int(depth/DEPTHS[0]*100),"fine":fine,
                    "coarse":coarse,"mesh_change_pct":delta},field
        with ThreadPoolExecutor(max_workers=2) as pool:
            data=list(pool.map(study,DEPTHS))
        cases,fields=map(list,zip(*data))
        for case,geometry in zip(cases,models):
            case.update(geometry)
        comparison_plot(root,cases,fields)
        reduction=100*(1-cases[1]["fine"]["pressure_drop_pa"]/cases[0]["fine"]["pressure_drop_pa"])
        report={"inlet_m_s":INLET,"density_kg_m3":DENSITY,"open_area_pct":(OPENING/PITCH)**2*100,
                "cell_opening_mm":OPENING,"pitch_mm":PITCH,"cases":cases,"pressure_drop_reduction_pct":reduction}
        (root/"study.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
        OUT.mkdir(exist_ok=True)
        for name in ("grille-40.step","grille-20.step","cad.png","velocity.png","study.json"):
            temporary = OUT/("." + name + ".tmp")
            temporary.write_bytes((root/name).read_bytes())
            temporary.replace(OUT/name)
        print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
