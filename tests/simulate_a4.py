"""Optional engineering tests. Runs external solvers only, no hardware access."""
from pathlib import Path
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "hardware/lnb-v1/pcb"
SIM = PCB / "A4-review/simulation"


def report(name, rows):
    path = Path(os.environ["A4_SIM_OUT"]) / (name + ".csv")
    with path.open("x", encoding="ascii", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


class Simulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dest = Path(os.environ["A4_SIM_OUT"])
        dest.mkdir(parents=True, exist_ok=False)
        cls.exe = shutil.which("ngspice_con") or shutil.which("ngspice")
        if not cls.exe:
            raise RuntimeError("ngspice is required")
        board = PCB / "SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2"
        if hashlib.sha256(board.read_bytes()).hexdigest() != "96a91e05bb3a3f1971ed3f596946b5464d4bfa4555ab8af4123a6bf4a766da90":
            raise RuntimeError("Re-extract A4 geometry for this PCB")

    def spice(self, deck):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test.cir").write_text(deck, encoding="ascii")
            p = subprocess.run([self.exe, "-n", "-b", "test.cir"], cwd=tmp,
                               capture_output=True, text=True, timeout=180)
            self.assertEqual(p.returncode, 0, p.stderr[-500:])
            self.assertNotRegex(p.stdout + p.stderr, r"(?i)aborted|failed|error:")
            return p.stdout

    def test_adm7170(self):
        template = (SIM / "adm7170.cir").read_text("ascii")
        rows = []
        for name, vin, rise, tc, cin, cout, level in [
                ("nominal",5,2,400,10,10,3.3), ("fast",5.25,0.5,200,11,11,3.34125),
                ("bias_estimate",5,2,400,5.5,7.5,3.3),
                ("slow",4.75,5,800,3.3,3.3,3.25875), ("edge",4.75,0.5,200,3.3,3.3,3.25875)]:
            params = f".param vin={vin} rise={rise}m tc={tc}u cin_eff={cin}u cout_eff={cout}u level={level}"
            data = self.spice(template.replace(template.splitlines()[1], params))
            row = dict(case=name, vin=vin, rise_ms=rise, settle_us=tc,
                       input_uf=cin, output_uf=cout, set_v=level)
            for k in ("t_vco","t_rx","t_cp","inrush","v5_avg","vco_avg","rx_avg","cp_avg"):
                row[k] = float(re.search("^"+k+r"\s+=\s+([0-9.e+-]+)", data, re.M)[1])
            for rail, current in [("vco",.080), ("rx",.262), ("cp",.016)]:
                self.assertAlmostEqual(row[rail+"_avg"],level/(1+.01*current/level),delta=.00002)
                self.assertTrue(0 < row["t_"+rail] < .009)
            self.assertGreater(row["inrush"], .44)
            rows.append(row)
        report("adm7170",rows)

    def test_thermal(self):
        data = self.spice((SIM / "thermal.cir").read_text())
        points = re.findall(r"^[012]\s+([\d.e+\- \t]+)$", data, re.M)
        self.assertEqual(len(points),6)
        rows = []
        for a,b in zip(points[:3],points[3:]):
            vals = list(map(float,a.split()+b.split()[1:]))
            for v,p,r in zip(vals[1:], [.45,1.1814,.136,.4454,.0272], [69,30.7,36.4,36.4,36.4]):
                self.assertAlmostEqual(v,vals[0]*p*r,delta=.0001)
            rows.append(dict(zip(["scale","U1_JC_K","U2_JA_K","U3_JA_K","U4_JA_K","U27_JA_K"],vals)))
        report("thermal",rows)


    def test_rf(self):
        import skrf as rf
        import numpy as np
        from skrf.media import CPW, MLine
        rows, sweep = [], []
        for stack, h, dk in [("3313", .0994, 4.1), ("7628", .2104, 4.4)]:
            for port, band, length in [("J1",(10.7,12.7),2.381), ("J2",(1.85,2.10),6.951)]:
                freq = rf.Frequency(*band, 201, unit="ghz")
                def section(w, gap=.25654):
                    return CPW(frequency=freq, z0_port=50, w=w*1e-3, s=gap*1e-3,
                               h=h*1e-3, t=35e-6, ep_r=dk, tand=.018,
                               diel="frequencyinvariant", has_metal_backside=True)
                line, pad = section(.168), section(.4064)
                mid = 100
                micro = MLine(frequency=freq, w=.168e-3, h=h*1e-3, t=35e-6,
                              ep_r=dk, tand=.018, diel="frequencyinvariant")
                z = line.z0.real[mid]
                self.assertGreater(z, pad.z0.real[mid])
                width = min(range(100,421,2), key=lambda w:abs(section(w/1000).z0.real[mid]-50))
                for pad_mm in (0,):
                    n = line.line(length, unit="mm")
                    self.assertTrue(n.is_passive())
                    rl = -n.s_db[:,0,0]
                    il = -n.s_db[:,1,0]
                    row = dict(stack=stack, port=port, pad_mm=pad_mm, narrow_mm=length,
                               z_mid_ohm=round(z,3), microstrip_ohm=round(micro.z0.real[mid],3), z_pad_ohm=round(pad.z0.real[mid],3),
                               width_trial_um=width, worst_rl_db=round(rl.min(),3),
                               worst_rl_ghz=round(freq.f[rl.argmin()]/1e9,6),
                               max_il_db=round(il.max(),3), loaded_min_rl_db="NA")
                    if port=="J1":
                        loads = rf.media.DefinedGammaZ0(frequency=freq,z0=50)
                        row["loaded_min_rl_db"] = round(min(
                            -(n ** loads.load(rf.mathFunctions.db_2_magnitude(-12)*np.exp(1j*phase))).s_db.max()
                            for phase in np.deg2rad(np.arange(0,360,5))),3)
                    rows.append(row)
                    for hz, a, b in zip(freq.f,rl,il):
                        sweep.append(dict(stack=stack,port=port,pad_mm=pad_mm,
                                          hz=round(hz),rl_db=round(a,6),il_db=round(b,6)))
        report("rf",rows)
        report("sweep",sweep)

    def test_vertical_launch_trial(self):
        import numpy as np
        import skrf as rf
        from scipy.constants import c
        # Parametric shunt only. These are not extracted connector capacitances.
        with (SIM / "section.csv").open(encoding="ascii") as f:
            sections = {(int(r["mask"]), float(r["width_um"])): r for r in csv.DictReader(f)
                        if r["stack"] == "3313" and int(r["mesh"]) == 24}
        rows = []
        for port, band, length in [("J1",(10.7,12.7),2.381), ("J2",(1.85,2.1),6.951)]:
            freq = rf.Frequency(*band,201,unit="ghz")
            def segment(mask, width, mm):
                r = sections[mask,width]
                z = float(r["z_ohm"])
                theta = freq.w * np.sqrt(float(r["eps_eff"])) * mm * 1e-3 / c
                co, si = np.cos(theta), 1j*np.sin(theta)
                abcd = np.array([[co, z*si], [si/z, co]]).transpose(2,0,1)
                return rf.Network(frequency=freq, a=abcd, z0=50)
            line = segment(1,168,length)
            for pf in (0, .05, .10, .20, .30, .50, 1.0):
                a = np.tile(np.eye(2,dtype=complex),(len(freq),1,1))
                a[:,1,0] = 1j*freq.w*pf*1e-12
                shunt = rf.Network(frequency=freq, a=a, z0=50)
                net = rf.Network(frequency=freq, a=a @ line.a, z0=50)
                np.testing.assert_allclose(net.s,(shunt ** line).s,atol=1e-10,rtol=0)
                np.testing.assert_allclose(abs(shunt.s[:,0,0])**2,
                    abs(50*a[:,1,0])**2/(4+abs(50*a[:,1,0])**2),atol=1e-12)
                self.assertTrue(net.is_lossless())
                rows.append(dict(port=port,length_mm=length,assumed_shunt_pF=pf,
                                 min_rl_db=round(-net.s_db[:,0,0].max(),3)))
        report("launch_trials",rows)

    def test_section(self):
        import numpy as np
        from scipy.constants import epsilon_0, c
        from skfem import MeshTri, Basis, ElementTriP1, asm, condense, solve
        from skfem.models.poisson import laplace
        import skrf as rf

        def caps(width, h, dk, mask, n):
            # Half-section with mirror plane through trace centre. Dimensions in um.
            a = width/2
            edge = a+256.54
            def axis(knots):
                return np.unique(np.concatenate([np.linspace(x,y,n+1)
                                 for x,y in zip(knots,knots[1:])]))
            x = axis([0,a-20,a,a+20,edge-20,edge,edge+20,edge+400,edge+3000])
            y = axis([-h,-25,0,15,35,50,120,500,3000])
            mesh = MeshTri.init_tensor(x,y)
            basis = Basis(mesh,ElementTriP1())
            x,y = mesh.p
            metal = (y>=0)&(y<=35)
            signal = metal&(x<=a)
            fixed = np.flatnonzero(signal|(metal&(x>=edge))|(y==-h))
            cx,cy = mesh.p[:,mesh.t].mean(axis=1)
            k = asm(laplace,basis)
            kd = k+(dk-1)*asm(laplace,basis.with_elements(np.where(cy<0)[0]))
            if mask:
                coated = (cy>0)&(cy<50)
                kd += 2.5*asm(laplace,basis.with_elements(np.where(coated)[0]))
            result = []
            for mat in (k,kd):
                u = solve(*condense(mat, x=signal.astype(float), D=fixed))
                result.append(round(2e15*epsilon_0*(u @ (mat @ u))))
            return dict(vacuum_ff_m=result[0],loaded_ff_m=result[1])

        rows, calls = [], []
        for stack,h,dk in [("3313",99.4,4.1),("7628",210.4,4.4)]:
            for mask in (False,True):
                for w,n in [(168,16),(168,24),(406.4,24),(148,16),(197.8,16),(257.4,16),(317,16),(376.6,16),(1600,24)]:
                    args = caps(w,h,dk,mask,n)
                    rows.append(dict(stack=stack,mask=int(mask),width_um=w,mesh=n,**args))
                    calls.append(("tools/call",dict(name="lnb_section", arguments=args)))
        for row,data in zip(rows,self.mcp(calls),strict=True):
            row.update(data)
            self.assertAlmostEqual(data["z_ohm"],1e15*np.sqrt(data["eps_eff"])/
                                   (c*row["loaded_ff_m"]),delta=1e-7)
        report("section",rows)
        lines = []
        for i in range(0,len(rows),9):
            coarse,line,pad = rows[i:i+3]
            self.assertLess(abs(line["z_ohm"]-coarse["z_ohm"]),.5)
            for port,band,length in [("J1",(10.7,12.7),2.381),("J2",(1.85,2.1),6.951)]:
                freq = rf.Frequency(*band,201,unit="ghz")
                def seg(r,dist):
                    media = rf.media.DefinedGammaZ0(frequency=freq,z0=r["z_ohm"],z0_port=50,
                        gamma=1j*freq.w*np.sqrt(r["eps_eff"])/c)
                    return media.line(dist,unit="mm")
                net = seg(line,length)
                self.assertTrue(net.is_lossless())
                lines.append(dict(stack=line["stack"],mask=line["mask"],port=port,
                    trace_mm=length,rl_min_db=round(-net.s_db[:,0,0].max(),3),
                    mismatch_max_db=round(-net.s_db[:,1,0].min(),3)))
        report("section_rl",lines)

    def mcp(self, requests):
        build = subprocess.check_output(["cargo","build","--locked","--features","mcp",
                                         "--bin","lnb-mcp","--message-format=json"],cwd=ROOT,text=True)
        exe = next(r["executable"] for r in map(json.loads,build.splitlines())
                   if r.get("executable") and r["target"]["name"]=="lnb-mcp")
        calls = [("initialize",{"protocolVersion":"2025-06-18"}),("notifications/initialized",{})]
        calls.extend(requests)
        lines = [json.dumps({"jsonrpc":"2.0","method":name,"params":args,
                            **({} if i==1 else {"id":i})}) for i,(name,args) in enumerate(calls)]
        reply = subprocess.check_output([exe],input="\n".join(lines)+"\n",text=True)
        rows = [json.loads(json.loads(s)["result"]["content"][0]["text"])["result"]
                for s in reply.splitlines()[1:]]
        return rows

    def test_noise(self):
        rows = self.mcp([("tools/call",dict(name="lnb_budget",arguments={"scenario":i})) for i in range(1,7)])
        self.assertEqual([r["scenario"] for r in rows],list(range(1,7)))
        report("noise",rows)


if __name__ == "__main__":
    unittest.main()
