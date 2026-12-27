"""Validate and visualize native STRING World sand PLY frames."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs/granular_study"
FLOOR = .13
DT_FRAME = .0002 * 35


def read_positions(path):
    raw = path.read_bytes()
    header, delim, data = raw.partition(b"end_header\n")
    match = re.search(rb"element vertex (\d+)", header)
    if not delim or not match or b"binary_little_endian" not in header:
        raise ValueError(f"Unrecognized PLY positions: {path.name}")
    n = int(match[1])
    if len(data) != n * 12:
        raise ValueError(f"PLY count mismatch: {path.name}")
    return np.frombuffer(data,dtype="<f4").reshape(n,3)


def project(points):
    x,y,z = (points.reshape(-1,3) - [0.5,0.5,FLOOR]).T
    return np.stack((640+2450*x-1530*y, 510+510*x+750*y-1460*z),axis=1)


def draw_frame(points, shade, i, total, spread, height):
    canvas = Image.new("RGB",(1280,720),"#111620")
    d = ImageDraw.Draw(canvas)
    regular = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf",20)
    bold = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf",33)
    d.text((30,24),"Dry sand column collapse",font=bold,fill="#f5eeea")
    d.text((31,70),"Frictional material points · fixed floor",font=regular,fill="#a5afbb")
    for pos in np.linspace(.33,.67,13):
        for seg in ([[pos,.33,FLOOR],[pos,.67,FLOOR]],[[.33,pos,FLOOR],[.67,pos,FLOOR]]):
            a,b=project(np.asarray(seg))
            d.line((tuple(a),tuple(b)),fill="#263040",width=1)
    pix=project(points)
    for j in np.argsort(points[:,0]+points[:,1]):
        x,y=pix[j]
        col=(int(140+105*shade[j]),int(87+93*shade[j]),int(36+64*shade[j]))
        d.ellipse((x-2.1,y-2.1,x+2.1,y+2.1),fill=col)
    d.rounded_rectangle((28,607,1252,690),10,fill="#161d29",outline="#354155")
    d.text((46,623),f"Frame {i+1:02} / {total:02}     Simulated t = {i*DT_FRAME:.3f} s",font=regular,fill="#eee9e2")
    d.text((46,652),f"90% width: {spread:.3f} m     95th-percentile height above floor: {height:.3f} m",
           font=regular,fill="#bec7d3")
    return canvas


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw",type=Path,default=OUT/"raw")
    p.add_argument("--out",type=Path,default=OUT)
    a=p.parse_args()
    files=sorted(a.raw.glob("sim_*.ply"))
    if len(files)!=96:
        raise ValueError(f"Expected 96 saved states, found {len(files)}")
    states=np.stack([read_positions(path) for path in files])
    if not np.isfinite(states).all() or states.min()<0 or states.max()>1:
        raise ValueError("Non-finite or out-of-domain particles")
    x0,x1=np.percentile(states[:,:,0],(5,95),axis=1)
    spread=x1-x0
    height=np.percentile(states[:,:,2],95,axis=1)-FLOOR
    if not (spread[-1]>1.5*spread[0] and height[-1]<.5*height[0]):
        raise ValueError("Column did not show expected spreading and height loss")
    if float(states[:,:,2].min()) < FLOOR-.003:
        raise ValueError("Particles penetrated the floor beyond the check tolerance")
    summary={"case":"Dry sand column collapse","solver":"STRING World MPM + Warp 1.16.0",
             "device":"CUDA / RTX 3060 Laptop GPU","grid_axis":64,"particles":int(states.shape[1]),
             "frame_count":len(states),"simulation_s":round((len(states)-1)*DT_FRAME,6),
             "friction_angle_deg":35,"floor_z_m":FLOOR,
             "width_90_initial_m":float(spread[0]),"width_90_final_m":float(spread[-1]),
             "height_p95_initial_m":float(height[0]),"height_p95_final_m":float(height[-1]),
             "min_z_m":float(states[:,:,2].min()),
             "checks":{"all_positions_finite":True,"constant_particle_count":True,"within_domain":True,
                       "spreads_and_loses_height":True,"floor_bound_ok":True}}
    a.out.mkdir(parents=True,exist_ok=True)
    shade=np.random.default_rng(8).uniform(0,1,states.shape[1])
    with tempfile.TemporaryDirectory(prefix="openvertical-sand-") as td:
        folder=Path(td)
        for i,x in enumerate(states):
            im=draw_frame(x,shade,i,len(states),spread[i],height[i])
            im.save(folder/f"{i:03}.png")
            if i in (0,len(states)-1):
                im.save(a.out/("initial.png" if i==0 else "final.png"))
        subprocess.run(["ffmpeg","-v","error","-y","-framerate","24","-i",str(folder/"%03d.png"),
                        "-vf","tpad=stop_mode=clone:stop_duration=2","-c:v","libx264","-preset","veryfast",
                        "-crf","18","-pix_fmt","yuv420p","-movflags","+faststart",str(a.out/"replay.mp4")],check=True)
    (a.out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,indent=2))


if __name__=="__main__":
    main()
