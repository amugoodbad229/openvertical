"""Edit the real OpenVertical demo as a 52-second oblique, low-key film."""
from __future__ import annotations

import argparse
import math
import subprocess
import tempfile
import wave
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from media.launch.render_launch import (
    W, H, FPS, add_grain, apply_pool, composite_dof, transform_plate,
)

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "media/demo/cinematic"
DEFAULT_SOURCE = ROOT / "media/demo/goal-first/openvertical_goal_to_results.mp4"


@dataclass(frozen=True)
class Shot:
    name: str
    seconds: float
    start: float
    span: float
    crop: tuple[int,int,int,int]
    pitch: float
    roll: float
    yaw: float
    mag: float
    band: int
    blur: int
    drift: tuple[int,int]
    pool: tuple[float,float]
    from_uncut: bool = False


SHOTS = (
    Shot("Goal",       7.4, 1.9, 8.65, (510,395,1410,774), 33,-11,7, 1.64,112,12, (26,18), (.58,.47)),
    Shot("Run",        3.0,15.5, 2.50, (960,630,1370,785), 41,14,-8, 2.45,69,17, (18,-6), (.43,.34)),
    Shot("Assembly",   5.2,46.5, 5.10, (235,124,1392,960), 32,-12,7, 1.22,211,10, (-38,16), (.67,.61)),
    Shot("Circuit",    2.8,50.2, 2.50, (368,800,1052,1048), 40,15,-6, 2.52,89,15, (24,-7), (.54,.43)),
    Shot("Stress",     5.0,69.3, 5.40, (502,360,1712,883), 34,-11,7, 1.23,155,12, (-31,-13), (.63,.51)),
    Shot("Flow",       4.2,87.3, 4.45, (478,402,1630,1034), 32,12,-6, 1.33,145,11, (27,13), (.63,.50)),
    Shot("Field",      2.4,81.3, 2.85, (540,322,1504,842), 36,-14,8, 1.27,149,12, (-22,12), (.60,.49)),
    Shot("Robot",      5.5,103.6, 6.50, (457,183,1739,811), 31,11,-7, 1.24,166,11, (30,-16), (.64,.58)),
    Shot("Fracture",   5.0,297.4, 4.40, (822,446,1659,950), 34,-12,7, 1.73,137,12, (28,-9), (.57,.47), True),
    Shot("Comparison", 3.5,37.0, 6.80, (96,0,1824,1080),    9,0,2,  .94,350,4,  (19,-14), (.91,.80)),
)

TITLE_S, MARK_S = 4, 4


def ff(args: list[str], **opts):
    return subprocess.run(["ffmpeg","-hide_banner","-loglevel","error",*args], check=True, **opts)


NORMALIZE_UNCUT = "scale=1728:1080,pad=1920:1080:96:0:color=black,"


def grab(path: Path, at: float, crop=None, *, uncut=False) -> Image.Image:
    w,h = W,H
    vf = NORMALIZE_UNCUT.rstrip(",") if uncut else "scale=1920:1080"
    if crop:
        x,y,x2,y2=crop
        w,h=x2-x,y2-y
        vf+=f",crop={w}:{h}:{x}:{y}:exact=1"
    r = ff(["-ss",str(at),"-i",str(path),"-vf",vf,"-frames:v","1","-f","rawvideo",
            "-pix_fmt","rgb24","pipe:1"], stdout=subprocess.PIPE)
    return Image.frombytes("RGB", (w,h), r.stdout)


def plate(image: Image.Image, s: Shot, t: float, i: int) -> Image.Image:
    u=t/s.seconds
    dx,dy=s.drift
    wide=s.name=="Comparison"
    brightness=1.33 if wide else (1.52 if s.name in ("Goal","Run","Fracture","Circuit") else 1.27)
    image=ImageEnhance.Brightness(image).enhance(brightness)
    warped=transform_plate(image, mag=s.mag*(1+.034*u), pitch=s.pitch, roll=s.roll+(0.9*u),
                           yaw=s.yaw+.8*u, tx=dx*(u-.5), ty=dy*(u-.5),
                           focal=1990 if wide else 1360)
    m=composite_dof(warped,band_y=H/2+dy*(u-.5), slope=math.tan(math.radians(s.roll)),band_width=s.band,blur=s.blur)
    lit=apply_pool(m,cx=W/2+dx*(u-.5)+(-44 if s.roll<0 else 46),cy=H/2+dy*(u-.5),
                   rx=s.pool[0]*W,ry=s.pool[1]*H,flag=None)
    return Image.fromarray(add_grain(lit,i).astype(np.uint8),"RGB")


def cover(t: float) -> Image.Image:
    im=Image.new("RGB",(W,H),"black")
    d=ImageDraw.Draw(im)
    font=ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf",86)
    u=min(1,t/.8)
    style=round(242*u*u*(3-2*u))
    d.text((W/2,H/2),"OpenVertical — Design. Simulate. Verify.",font=font,
           fill=(style,style,style),anchor="mm")
    return im.filter(ImageFilter.GaussianBlur(14*(1-u))) if u<1 else im


def mark() -> Image.Image:
    source=ROOT / "media/launch/source/logo_still.png"
    return Image.open(source).convert("RGB").resize((W,H),Image.Resampling.LANCZOS)


def encoder(out: Path) -> subprocess.Popen:
    return subprocess.Popen(
        ["ffmpeg","-y","-hide_banner","-loglevel","error","-f","rawvideo",
         "-pix_fmt","rgb24","-s",f"{W}x{H}","-framerate",str(FPS),"-i","pipe:0",
         "-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2",
         "-pix_fmt","yuv420p",str(out)],stdin=subprocess.PIPE,
    )


def moving_job(args) -> Path:
    source,s,idx,folder=args
    path=folder/f"{idx:02d}.mp4"
    count=round(s.seconds*FPS)
    x,y,x2,y2=s.crop
    w,h=x2-x,y2-y
    factor=s.seconds/s.span
    dec=subprocess.Popen(["ffmpeg","-hide_banner","-loglevel","error","-ss",str(s.start),
         "-threads","2","-i",str(source),"-an","-vcodec","rawvideo",
         "-filter_threads","2","-vf",(NORMALIZE_UNCUT if s.from_uncut else "") +
         f"crop={w}:{h}:{x}:{y}:exact=1,setpts=(PTS-STARTPTS)*{factor:.9f},fps={FPS}",
         "-threads","2","-pix_fmt","rgb24","-frames:v",str(count),"-f","rawvideo","pipe:1"],stdout=subprocess.PIPE)
    enc=encoder(path)
    assert dec.stdout and enc.stdin
    initial=grab(source,.1) if idx==0 else None
    previous=None
    try:
        for i in range(count):
            pixels=dec.stdout.read(w*h*3)
            if len(pixels)!=w*h*3:
                raise RuntimeError(f"Short read from {s.name} at frame {i}")
            raw=Image.frombytes("RGB",(w,h),pixels)
            if initial is not None and i<round(.6*FPS):
                current=initial
            else:
                current=plate(raw,s,i/FPS,idx*1000+i)
            if previous is not None and i!=round(.6*FPS):
                frame=Image.blend(current,previous,.11)
            else:
                frame=current
            enc.stdin.write(frame.tobytes())
            previous=current
    finally:
        dec.stdout.close()
        enc.stdin.close()
        input_rc, output_rc=dec.wait(),enc.wait()
    if input_rc or output_rc:
        raise RuntimeError(f"Encode failed for {s.name}: {input_rc}, {output_rc}")
    print(f"Cut {idx+1}: {s.name}",flush=True)
    return path


def foley(dest: Path):
    sr=48000
    n=52*sr
    wave_data=np.zeros((n,2),dtype=np.float32)
    rng=np.random.default_rng(715)
    def transient(t,length,gain,pan=0):
        j=int(t*sr)
        hs=int(length*sr)
        x=rng.normal(0,1,hs).astype(np.float32)
        sp=np.convolve(x,np.ones(8,dtype=np.float32)/8,mode="same")
        env=np.exp(-np.arange(hs)/(hs*.27))*np.minimum(np.arange(hs)/140,1)
        y=sp*env*gain
        wave_data[j:j+hs,0]+=y*(.8-pan*.2)
        wave_data[j:j+hs,1]+=y*(.8+pan*.2)
    for i,t in enumerate(np.arange(.92,6.93,.079)):
        transient(t+rng.uniform(-.011,.011),.027,rng.uniform(.021,.041),math.sin(i*.3)*.16)
    transient(9.8,.14,.087)
    for i,t in enumerate((10.4,15.6,18.4,23.4,27.6,30,35.5)):
        transient(t+.08,.053,.042,(-1)**i*.18)
    taper=np.linspace(0,1,200,dtype=np.float32)
    wave_data[:200]*=taper[:,None]
    with wave.open(str(dest),"wb") as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(sr)
        f.writeframes(np.clip(wave_data*32767,-32768,32767).astype("<i2").tobytes())


def review(source: Path, capture: Path):
    imgs=[("Normal app",grab(source,.10))]
    for idx,s in enumerate(SHOTS):
        image=grab(capture if s.from_uncut else source, s.start+s.span*.55,s.crop,uncut=s.from_uncut)
        imgs.append((s.name,plate(image,s,s.seconds*.55,idx)))
    imgs.extend((("End copy",cover(2)),("Logo",mark())))
    cols,tw,th=3,640,360
    sheet=Image.new("RGB",(cols*tw,math.ceil(len(imgs)/cols)*(th+24)),(18,22,30))
    d=ImageDraw.Draw(sheet)
    for j,(name,im) in enumerate(imgs):
        x,y=j%cols*tw,j//cols*(th+24)
        sheet.paste(im.resize((tw,th),Image.Resampling.LANCZOS),(x,y))
        d.text((x+9,y+th+5),name,fill="white")
    sheet.save(OUT/"review-optics.jpg",quality=91)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,default=DEFAULT_SOURCE)
    p.add_argument("--capture",type=Path,default=DEFAULT_SOURCE.with_name("live-capture.mp4"))
    p.add_argument("--stills",action="store_true")
    p.add_argument("--workers",type=int,default=3)
    args=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    source=args.source.resolve()
    capture=args.capture.resolve()
    assert abs(sum(s.seconds for s in SHOTS)+TITLE_S+MARK_S-52)<.001
    review(source,capture)
    if args.stills:
        return
    with tempfile.TemporaryDirectory(prefix="openvertical-cinematic-") as tmp:
        folder=Path(tmp)
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            shots=list(pool.map(moving_job,[(capture if s.from_uncut else source,s,i,folder) for i,s in enumerate(SHOTS)]))
        end=folder/"end.mp4"
        enc=encoder(end)
        assert enc.stdin
        white_mark=mark().tobytes()
        for i in range(TITLE_S*FPS):
            enc.stdin.write(cover(i/FPS).tobytes())
        for _ in range(MARK_S*FPS):
            enc.stdin.write(white_mark)
        enc.stdin.close()
        if enc.wait():
            raise RuntimeError("End card encode failed")
        audio=folder/"foley.wav"
        foley(audio)
        concat=folder/"shots.txt"
        concat.write_text("".join(f"file '{clip.as_posix()}'\n" for clip in shots+[end]),encoding="utf-8")
        ff(["-y","-f","concat","-safe","0","-i",str(concat),"-i",str(audio),
            "-c:v","copy","-c:a","aac","-b:a","160k","-movflags","+faststart",
            "-map","0:v","-map","1:a",str(OUT/"openvertical_cinematic_proof.mp4")])


if __name__=="__main__":
    main()
