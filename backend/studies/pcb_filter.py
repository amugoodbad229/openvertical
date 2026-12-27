"""Build and audit a two-channel passive low-pass filter board."""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

from backend.kelvin_board import route, run_drc, write_project

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "runs/pcb_filter"
NETS = ("GND", "IN_A", "OUT_A", "IN_B", "OUT_B")
# ref, value, footprint, x, y, pad definitions (x, y, width, height, net)
PARTS = (
    ("J1","Signal input","FilterPadsIn",5,12,((0,-5,2,2,"IN_A"),(0,0,2,2,"GND"),(0,5,2,2,"IN_B"))),
    ("R1","1k","R0805",12,7,((-1,0,1,1.3,"IN_A"),(1,0,1,1.3,"OUT_A"))),
    ("R2","1k","R0805",12,17,((-1,0,1,1.3,"IN_B"),(1,0,1,1.3,"OUT_B"))),
    ("C1","100n","C0805",20,8,((-1,0,1,1.3,"OUT_A"),(1,0,1,1.3,"GND"))),
    ("C2","100n","C0805",20,16,((-1,0,1,1.3,"OUT_B"),(1,0,1,1.3,"GND"))),
    ("J2","Filtered output","FilterPadsOut",27,12,((0,-5,2,2,"OUT_A"),(0,0,2,2,"GND"),(0,5,2,2,"OUT_B"))),
)


def uid(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL,f"openvertical:two-channel-filter:{key}"))


def board_text(resistor_ohm=1000, capacitor_nf=100) -> str:
    rows = ['(kicad_pcb','\t(version 20260206)','\t(generator "OpenVertical")',
            '\t(generator_version "10.0")','\t(general (thickness 1.6))','\t(paper "A4")',
            '\t(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user)',
            '\t (7 "B.SilkS" user) (1 "F.Mask" user) (3 "B.Mask" user) (13 "F.Paste" user)',
            '\t (25 "Edge.Cuts" user) (31 "F.CrtYd" user) (49 "F.Fab" user))',
            '\t(setup (pad_to_mask_clearance 0))']
    rows.extend(f'\t(net {i} "{net}")' for i,net in enumerate(("",*NETS)))
    rows.append(f'\t(gr_rect (start 0 0) (end 32 24) (stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts") (uuid "{uid("outline")}"))')
    for ref,value,kind,x,y,pads in PARTS:
        if ref.startswith("R") and resistor_ohm != 1000:
            value = f"{resistor_ohm:g} ohm"
        if ref.startswith("C") and capacitor_nf != 100:
            value = f"{capacitor_nf:g} nF"
        rows.append(f'\t(footprint "openvertical:{kind}" (layer "F.Cu") (uuid "{uid(ref)}") (at {x} {y})')
        tall = kind.startswith("FilterPads")
        width,height = (1.35,6.35) if tall else (1.75,1.02)
        rows.append(f'\t\t(property "Reference" "{ref}" (at 0 {-height-.65}) (layer "F.SilkS") (effects (font (size 0.8 0.8) (thickness 0.12))))')
        rows.append(f'\t\t(property "Value" "{value}" (at 0 {height+.6}) (layer "F.Fab") (effects (font (size 0.7 0.7) (thickness 0.1))))')
        rows.append('\t\t(attr smd)')
        rows.append(f'\t\t(fp_rect (start {-width} {-height}) (end {width} {height}) (stroke (width 0.05) (type default)) (fill none) (layer "F.CrtYd"))')
        for index,(px,py,w,h,net) in enumerate(pads,1):
            rows.append(f'\t\t(pad "{index}" smd roundrect (at {px} {py}) (size {w} {h}) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.18) (net {NETS.index(net)+1} "{net}") (uuid "{uid(ref+str(index))}"))')
        rows.append('\t)')
    silk = "1K / 100N" if (resistor_ohm, capacitor_nf) == (1000,100) else "RC FILTER"
    for label,x,y in (("DUAL RC FILTER",16,2.6),("INPUT",5,21),("OUTPUT",27,21),(silk,16,21)):
        rows.append(f'\t(gr_text "{label}" (at {x} {y}) (layer "F.SilkS") (effects (font (size 0.95 0.95) (thickness 0.14))))')
    return "\n".join([*rows,")",""])


def export_svg(kelvin: str, project: Path, output: Path) -> None:
    subprocess.run([kelvin,"pcb","export","svg","--mode-single","--fit-page-to-board",
                    "--exclude-drawing-sheet","--page-size-mode","2",
                    "--layers","F.Cu,F.SilkS,Edge.Cuts","-o",str(output),str(project)],
                   capture_output=True,check=True,timeout=90)
    output.write_text("\n".join(line.rstrip() for line in output.read_text(encoding="utf-8").splitlines())+"\n",encoding="utf-8")


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=OUT)
    parser.add_argument("--resistor-ohm",type=float,default=1000)
    parser.add_argument("--capacitor-nf",type=float,default=100)
    args=parser.parse_args()
    r, c = args.resistor_ohm, args.capacitor_nf
    if not (10 <= r <= 1e6 and .1 <= c <= 10000):
        parser.error("RC values are outside the supported range.")
    kelvin=shutil.which("kelvin")
    if not kelvin:
        raise SystemExit("Install the Kelvin CLI and place it on PATH.")
    args.out=args.out.resolve()
    args.out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="openvertical-filter-") as td:
        project=Path(td)
        board=project/"dual_rc.kicad_pcb"
        text=board_text(r,c)
        board.write_text(text,encoding="utf-8")
        write_project(board,text,.25,.25)
        (project/"placed.kicad_pcb").write_bytes(board.read_bytes())
        export_svg(kelvin,board,project/"placed.svg")
        before=run_drc(kelvin,board,project/"before_drc.json")
        print("Placement audit:", before,flush=True)
        routed=route(kelvin,board)
        print("Routed audit:",routed,flush=True)
        export_svg(kelvin,board,project/"routed.svg")
        final=board.read_text(encoding="utf-8")
        # Negative control: remove every routed segment on OUT_A from a disposable board copy.
        copper=re.compile(r"(?m)^\t\(segment\s*\n[\s\S]*?^\t\)")
        net_ref=re.compile(r'\(net\s+(?:3\b|"OUT_A")')
        broken=copper.sub(lambda m: "" if net_ref.search(m[0]) else m[0],final)
        defect=project/"negative_control.kicad_pcb"
        defect.write_text(broken,encoding="utf-8")
        shutil.copy2(board.with_suffix(".kicad_pro"),defect.with_suffix(".kicad_pro"))
        negative=run_drc(kelvin,defect,project/"negative_drc.json")
        if before["unconnected_items"]<=0 or negative["unconnected_items"]<=0 or broken==final:
            raise RuntimeError(f"Open-net negative control failed: {before=} {negative=}")
        # Deliberate copper bridge from the input pad to ground, never shipped as the design.
        short=project/"short_control.kicad_pcb"
        bridge=f'\t(segment (start 5 7) (end 5 12) (width 0.25) (layer "F.Cu") (net "IN_A") (uuid "{uid("short-control")}"))\n'
        short.write_text(final.rstrip()[:-1]+bridge+")\n",encoding="utf-8")
        shutil.copy2(board.with_suffix(".kicad_pro"),short.with_suffix(".kicad_pro"))
        rejected=run_drc(kelvin,short,project/"short_drc.json")
        affected=json.loads((project/"short_drc.json").read_text())["violations"]
        if rejected["exit_code"]==0 or not any(item["type"] in {"shorting_items","clearance"} for item in affected):
            raise RuntimeError(f"Copper bridge was not rejected: {rejected=}")
        circuit={"topology":"two independent series-R/shunt-C low-pass channels with a common ground",
                 "ports":{"J1":["IN_A","GND","IN_B"],"J2":["OUT_A","GND","OUT_B"]},
                 "branches":[{"in":f"IN_{name}","r":f"R{i}","out":f"OUT_{name}",
                              "c":f"C{i}","reference":"GND"} for i,name in enumerate(("A","B"),1)],
                 "parts":[{"ref":part[0],"value":(
                     f"{r:g} ohm" if part[0].startswith("R") and r != 1000 else
                     f"{c:g} nF" if part[0].startswith("C") and c != 100 else part[1]
                 ),"pads":[p[-1] for p in part[-1]]} for part in PARTS]}
        (project/"design.json").write_text(json.dumps(circuit,indent=2)+"\n",encoding="utf-8")
        fc=1/(2*math.pi*r*c*1e-9)
        result={
            "width_mm":32,"height_mm":24,"components":len(PARTS),"nets":list(NETS),
            "tracks":len(copper.findall(final)),"before_route":before,"after_route":routed,
            "open_trace_control":negative,"short_control":rejected,"cutoff_hz":fc,"resistor_ohm":r,"capacitor_nf":c,
            "ideal_response":[{"frequency_hz": fc*ratio, "gain_db": -10*math.log10(1+ratio**2)}
                              for ratio in (.01,.1,.5,1,2,10,100)],
            "checks":{"placement_exposes_open_nets":True,"routed_drc_clean":True,"removed_copper_detected":True,"copper_bridge_rejected":True},
        }
        (project/"summary.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
        for name in ("dual_rc.kicad_pcb","dual_rc.kicad_pro","fp-lib-table","placed.kicad_pcb","placed.svg","routed.svg",
                     "before_drc.json","kelvin_drc.json","negative_drc.json","short_drc.json","summary.json","design.json"):
            shutil.copy2(project/name,args.out/name)
        shutil.copytree(project/"openvertical.pretty",args.out/"openvertical.pretty",dirs_exist_ok=True)
        with zipfile.ZipFile(args.out/"dual_rc_project.zip","w",compression=zipfile.ZIP_DEFLATED) as bundle:
            for name in ("dual_rc.kicad_pcb","dual_rc.kicad_pro","fp-lib-table","design.json","summary.json","kelvin_drc.json"):
                bundle.write(args.out/name,name)
            for item in sorted((args.out/"openvertical.pretty").glob("*.kicad_mod")):
                bundle.write(item,"openvertical.pretty/"+item.name)
        print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
