"""Synthetic ngspice sweep of the two U5.6 branches. No hardware or IBIS.
Use a fresh A4_SIM_OUT. The source impedance, edge and external capacitance
are deliberately varied hypotheses. No measured waveforms are inferred.
"""
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

PCB = Path(__file__).resolve().parents[1] / "hardware/lnb-v1/pcb"
REPORT = PCB / "A4-review"
COLUMNS = ["duty_pct", "driver_ohm", "load_pf", "edge_ns", "min_v", "max_v",
           "high_ns", "low_ns", "duty_hse_pct", "mid_rises", "mid_falls", "duty_fpc_pct", "fpc_rises", "fpc_falls"]


def sweep():
    out = Path(os.environ["A4_SIM_OUT"])
    out.mkdir(exist_ok=False)
    drc = json.loads((REPORT / "A4-drc.json").read_bytes())
    board = PCB / "SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2"
    assert hashlib.sha256(board.read_bytes()).hexdigest() == drc["pcb_sha256"]
    with (PCB / "A4-bom.csv").open(encoding="utf8") as stream:
        parts = {r["ref"]:r["mpn"] for r in csv.DictReader(stream)}
    assert parts["R63"] == parts["R21"] == "0402WGF330JTCE"
    with (PCB / "A4-pins.csv").open() as stream:
        pins = {(r["ref"],r["pin"]):r["net"] for r in csv.DictReader(stream)}
    assert pins["R63","1"] == pins["U19","2"] == pins["U5","6"] == "CLK_DRV"
    assert parts["U19"] == "74LVC1G34GW,125"
    assert pins["R21","1"] == pins["U19","4"] == "FPC_DRV"
    assert pins["U19","5"] == pins["C99","1"] == "D3V3"
    assert pins["R63","2"] == pins["U7","5"] == "HSE_25"
    assert pins["R21","2"] == pins["J4","18"] == "CLK_25"
    sim = shutil.which("ngspice_con") or shutil.which("ngspice")
    if not sim:
        raise RuntimeError("Requires ngspice")
    template = (REPORT / "simulation/clock.cir").read_text("ascii")
    with (out / "clock.csv").open("x",newline="",encoding="ascii") as dst:
        csvout = csv.writer(dst, lineterminator="\n")
        csvout.writerow(COLUMNS)
        grid = ((45,50,55),(15,30),(1,10,30),(1,3))
        if os.getenv("A4_CLOCK_FINE") == "1":
            grid = ((45,55),(30,),(30,),(3,))
            template = template.replace("0.01n","0.001n")
        for duty, driver, load, edge in itertools.product(*grid):
            deck = template.format(edge=edge, plateau=40*duty/100-edge, driver=driver, load=load,
                                   hse_ps=drc["clock_mcu"]["length_mm"]*6,
                                   fpc_ps=drc["clock_export"]["length_mm"]*6)
            with tempfile.TemporaryDirectory() as td:
                Path(td,"test.cir").write_text(deck,encoding="ascii")
                r = subprocess.run([sim,"-n","-b","test.cir"],cwd=td,capture_output=True,
                                   text=True,timeout=30,check=True)
                values = {}
                for key in ("vmin","vmax","hi","lo","width","jwidth"):
                    m = re.search(r"(?m)^"+key+r"\s*=\s*(\S+)",r.stdout)
                    if not m:
                        raise ValueError((key,r.stdout,r.stderr))
                    values[key]=float(m[1])
                samples = [tuple(map(float,ln.split())) for ln in
                           Path(td,"wave.dat").read_text("ascii").splitlines()]
                levels=[v>=1.65 for t,v,_,_ in samples if 80e-9<=t<120e-9]
                assert len(levels)>3000
                rises=sum(not a and b for a,b in zip(levels,levels[1:]))
                falls=sum(a and not b for a,b in zip(levels,levels[1:]))
                ext=[v>=1.65 for t,_,_,v in samples if 80e-9<=t<120e-9]
                csvout.writerow([duty,driver,load,edge,values["vmin"],values["vmax"],
                                 round(values["hi"]*1e9,5),round(values["lo"]*1e9,5),
                                 round(values["width"]*1e9*2.5,5),rises,falls,
                                 round(values["jwidth"]*1e9*2.5,5),
                                 sum(not a and b for a,b in zip(ext,ext[1:])),
                                 sum(a and not b for a,b in zip(ext,ext[1:]))])
    print(out / "clock.csv")


if __name__ == "__main__":
    sweep()
