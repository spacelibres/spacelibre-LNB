"""Independent checks of the slot switch, not measurements of the card."""
from itertools import product
from fractions import Fraction
from math import floor, ceil
import unittest

from test_ifd_adc import fixture
from test_ifd_multiband import TOOL, config
from test_ifd_pcb import PROJECT, load, records
from test_ifd_session import binary, batch


class Entry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = {c["props"]["Designator"]: c for c in load("native.json").values()}
        cls.exe = binary("lnb-mcp","mcp")

    def test_footprint(self):
        part = self.parts["U25"]["props"]
        self.assertEqual(part["Manufacturer Part"],"MAX17613AATP+T")
        # ADI 90-0409. Check pitch and numbering, not just pad count.
        pads = {}
        for h,v in records(PROJECT/"pcb/PCB1.epcb2"):
            if h["type"]=="DOCHEAD":
                match = v["uuid"]==part["Footprint"]
            if match and h["type"]=="PAD":
                self.assertEqual((v["layerId"],v["hole"],v["padAngle"]),(1,None,0))
                pads[int(v["num"])] = tuple(round(x*.0254,5) for x in
                    [v["centerX"],v["centerY"],v["defaultPad"]["width"],v["defaultPad"]["height"]])
        expected = {21:(0,0,2.85,2.85)}
        for i,x in enumerate((-1,-.5,0,.5,1)):
            expected[i+1] = (x,-1.925,.3,.6)
            expected[i+6] = (1.925,x,.6,.3)
            expected[i+11] = (-x,1.925,.3,.6)
            expected[i+16] = (-1.925,-x,.6,.3)
        self.assertEqual(pads,expected)

    def test_switch_network_and_corners(self):
        def pair(ref, value, a, b):
            part = self.parts[ref]
            self.assertEqual(part["props"]["Value"],value)
            self.assertEqual([part["pinInfoMap"][p]["net"] for p in "12"],[a,b])

        pair("C218","470nF","FUSE_OUT","GND")
        pair("C219","4.7uF","SW_OUT","GND")
        pair("R111","0.33R","SW_OUT","VIN12_F")
        pair("C220","39nF","SW_TSTART","GND")
        pair("R35","10000R","V1V8_IO","DIG_PG")
        for i,(r,a,b) in enumerate([(475000,"FUSE_OUT","SW_UV"),(82500,"SW_UV","GND"),
                                   (470000,"FUSE_OUT","SW_OV"),(59000,"SW_OV","GND"),
                                   (150000,"SW_MODE","GND"),(2490,"SW_ILIM","GND")],105):
            pair("R"+str(i),str(r)+"R",a,b)
        self.assertEqual(self.parts["U6"]["pinInfoMap"]["E12"]["net"],"DIG_PG")
        # Independently enumerate initial tolerance, drift, sense and leakage.
        signs = (-1,1)
        k = [(1+d*.001)*(1+t*.0025) for d,t in product(signs,repeat=2)]
        for rb,ref,expected in [(82500,1500,(9827,10449)),(82500,1450,(9491,10109))]:
            mv = [(ref+d*30)*(1+475000*x/(rb*y))+i*.0001*475000*x
                  for x,y,d,i in product(k,k,signs,signs)]
            self.assertEqual((round(min(mv)),round(max(mv))),expected)
        limits = [4500*(1+.035*s)/(2.49*r) for s,r in product(signs,k)]
        self.assertEqual((floor(min(limits)),ceil(max(limits))),(1737,1878))
        self.assertLess(max(limits),2100)
        self.assertLess(.95,150e3*.99**2*8e-6)
        self.assertLess(150e3*1.01**2*12e-6,2)
        timer = [39000*(1+.02*d)*(1+.003*t)*(1.5+.075*v)/(5+.5*i)
                 for d,t,v,i in product(signs,repeat=4)]
        self.assertEqual((round(min(timer),3),round(max(timer),3)),(9872.747,13964.769))
        self.assertLess(220*12.96/(min(limits)/1000-1),min(timer))

    def test_charge_deadline(self):
        cfg = config(1975000000,source="J1")
        hi = 2**32-1
        vectors = list(product((1,181,220,230,239,240,1000),
                               (0,1,1250,1350,1500,1501,1696,1735),(0,60,hi)))
        vectors += [(230,1500,458),(230,1500,459)]
        rows = batch(self.exe,[cfg]+[dict(cfg,charge_case=v) for v in vectors],TOOL)
        for key in ("charge_upper_us","charge_before_timer"):
            self.assertIsNone(rows[0]["entry"][key])
        for row,(cap,ma,ramp) in zip(rows[1:],vectors,strict=True):
            e = row["entry"]
            self.assertEqual(e["c220_pf"],39000)
            self.assertEqual(e["timer_us"],[9872,13965])
            # Independent charge balance in nC. Bound the switched load by
            # the top of each interval, rounding available mA down.
            ticks = ramp
            for low,high in zip((0,1000,2000,3000,4000,5000),(1000,2000,3000,4000,5000,12560)):
                net = floor(1736 - ma * min(Fraction(high,5000),1))
                charge = cap*(high-low)
                span = ceil(Fraction(charge,net))
                self.assertLess((span-1)*net,charge)
                self.assertGreaterEqual(span*net,charge)
                ticks += span
            self.assertEqual(e["charge_upper_us"],ticks)
            self.assertIs(e["charge_before_timer"],ticks<9872)
            self.assertIsNone(e["power_chain_match"])
            self.assertFalse(e["inrush_verified"] or row["stream_authorized"])
        self.assertTrue(rows[-2]["entry"]["charge_before_timer"])
        self.assertFalse(rows[-1]["entry"]["charge_before_timer"])
        invalid = [None,[],[1,0],[230,1500,60,0],[0,1,2],[1001,1,2],[230,1736,60],
                   [230,-1,60],[230,1500,hi+1],[True,1,2],[1,1.5,2],[1,1,False]]
        batch(self.exe,[dict(cfg,charge_case=v) for v in invalid],TOOL,invalid=True)

    def test_charge_and_surge_limits(self):
        cfg = config(1975000000,source="J1")
        # One illustrative sweep only. For a qualified part use *different*
        # min and max capacitances for the two checks below.
        bounds = [(94,94),(95,95),(233,233),(234,234),(95,233),(94,234)]
        cases = [dict(cfg,charge_case=[hi+6,1500,60],
                      series_case=[12960,15000,16740,lo,6,100000]) for lo,hi in bounds]
        rows = batch(self.exe,cases,TOOL)
        for row,(lo,hi) in zip(rows,bounds,strict=True):
            e = row["entry"]
            self.assertIs(e["charge_before_timer"],hi<=233)
            self.assertIs(e["damped_below_limit"],lo>=95)
            self.assertFalse(row["hardware_run"] or row["stream_authorized"] or e["inrush_verified"])
            self.assertIsNone(e["power_chain_match"])

    def test_murata_reflow_lands(self):
        codes = {"GRM21BR60J226ME39L","GRM21BR71E475KA73L","GCM21B5C2A393GE02L"}
        for parts in (self.parts,{v["props"]["Designator"]:v for v in load("board.json").values()}):
            cap = parts["C220"]["props"]["Footprint"]
            original = parts["C218"]["props"]["Footprint"]
            self.assertNotEqual(cap,original)
            owners = {ref for ref,c in parts.items() if c["props"]["Footprint"]==cap}
            self.assertEqual(len(owners),42)
            self.assertEqual(owners,{ref for ref,c in parts.items()
                                     if c["props"].get("Manufacturer Part") in codes})
            self.assertEqual([ref for ref,c in parts.items() if c["props"]["Footprint"]==original],
                             ["C218"])
        for file in ("pcb/PCB1.epcb2","sch/Schematic1/P1.esch2"):
            expected = {cap:(.76,1.30),original:(1.02,1.42)}
            coords = {k:[] for k in expected}
            for h,v in records(PROJECT/file):
                if h["type"]=="DOCHEAD":
                    uid = v["uuid"]
                if h["type"]=="PAD" and uid in expected:
                    p = v["defaultPad"]
                    self.assertEqual((v["layerId"],v["hole"],p["padType"]),(1,None,"RECT"))
                    coords[uid].append((v["num"],*[round(n*.0254,5) for n in
                                      (v["centerX"],v["centerY"],p["width"],p["height"])]))
            for uid,dim in expected.items():
                self.assertCountEqual(coords[uid],[("1",-.98,0,*dim),("2",.98,0,*dim)])

    def test_series_pads_and_no_bypass(self):
        parts = self.parts
        for source in (parts,{v["props"]["Designator"]:v for v in load("board.json").values()}):
            self.assertEqual(source["R111"]["props"]["Manufacturer Part"],"WFMB2512R3300FEA")
            self.assertEqual(source["R110"]["props"]["Manufacturer Part"],"RT0603BRD072K49L")
            nodes = {(ref,pin) for ref,item in source.items() for pin,info in item["pinInfoMap"].items()
                     if info["net"]=="SW_OUT"}
            self.assertEqual(nodes,{("U25","13"),("U25","14"),("U25","15"),("C219","1"),("R111","1")})
            for ref in ("U7","U8"):
                for pin,info in source[ref]["pinInfoMap"].items():
                    if "VIN" in info["name"]:
                        self.assertEqual(info["net"],"VIN12_F")
        for file in ("pcb/PCB1.epcb2","sch/Schematic1/P1.esch2"):
            coords = []
            for h,v in records(PROJECT/file):
                if h["type"]=="DOCHEAD":
                    match = v["uuid"]==parts["R111"]["props"]["Footprint"]
                if match and h["type"]=="PAD":
                    a = v["defaultPad"]
                    self.assertEqual((v["hole"],v["layerId"],a["padType"]),(None,1,"RECT"))
                    coords.append((v["num"],*[round(n*.0254,5) for n in
                                   (v["centerX"],v["centerY"],a["width"],a["height"])]))
            self.assertCountEqual(coords,[("1",-2.975,0,1.55,3.60),("2",2.975,0,1.55,3.60)])

    def test_series_rc_pulse(self):
        from math import exp
        cfg = config(1975000000,source="J1")
        hi = 2**32-1
        vectors = [[12960,15000,t,c,l,e] for t,c,l,e in product(
            (1,1300,5000,15000,16740,30000,hi),(1,49,69,84,176,1000),(1,6,1000),(0,25000))]
        vectors.extend([[0,60000,hi,1000,1000,hi],[14000,14000,1,1,1,0],[0,0,1,1,1,0]])
        results = batch(self.exe,[cfg]+[dict(cfg,series_case=v) for v in vectors],TOOL)
        self.assertIsNone(results[0]["entry"]["damped_upper_uv"])
        self.assertIsNone(results[0]["entry"]["damped_below_limit"])
        for row,(start,peak,ns,b,c,extra) in zip(results[1:],vectors,strict=True):
            entry = row["entry"]
            self.assertEqual(entry["series_mohm"],[324,336])
            self.assertEqual(entry["current_limit_ma"],[1737,1878])
            self.assertEqual(entry["seti_ohm"],2490)
            # Exact exponential for the ideal worst constant source.
            residual = (peak-start)*1000*exp(-ns/(324*b))
            exact = peak*1000-residual*b/(b+c)+extra
            result = entry["damped_upper_uv"]
            self.assertGreaterEqual(result+1e-7,exact)
            # Independent rational bound before the sixteen ceiling errors.
            remaining = max(Fraction(0),1-Fraction(ns,16*324*b))**16
            model = peak*1000-(peak-start)*1000*remaining*b/(b+c)+extra
            self.assertLessEqual(ceil(model),result)
            self.assertLess(result,model+17)
            self.assertIs(entry["damped_below_limit"], result<14000000)
            self.assertIsNone(entry["power_chain_match"])
            self.assertFalse(entry["inrush_verified"] or row["stream_authorized"])
        invalid = [[],None,vectors[0][1:],vectors[0]+[0]]
        for i,v in [(0,-1),(0,16000),(1,60001),(2,0),(2,hi+1),(3,0),(3,1001),
                    (4,0),(4,1001),(5,False),(5,hi+1),(5,1.5)]:
            bad = vectors[0].copy()
            bad[i] = v
            invalid.append(bad)
        batch(self.exe,[dict(cfg,series_case=v) for v in invalid],TOOL,invalid=True)

    def test_divider_identity_and_sheet(self):
        # Both devices used to share a single library entry. Independently
        # check the text shown to an assembler and the two exported values.
        attrs, text, devices = {}, {}, {}
        for h,v in records(PROJECT/"sch/Schematic1/P1.esch2"):
            if h["type"]=="DOCHEAD":
                page = v["docType"]=="SCH_PAGE"
            if page and h["type"]=="COMPONENT":
                devices[h["id"]] = v
            if page and h["type"]=="ATTR" and v["key"]=="Designator":
                attrs[v["value"]] = v["parentId"]
            if page and h["type"]=="TEXT":
                text.setdefault((v["x"],v["y"]),[]).append(v["value"])
        board = {v["props"]["Designator"]: v["props"] for v in load("board.json").values()}
        for part in (board["C220"],self.parts["C220"]["props"]):
            self.assertEqual((part["Manufacturer"],part["Tolerance"]),("Murata","2%"))
        for ref,value,mpn in (("C220","39nF","GCM21B5C2A393GE02L"),
                              ("R105","475000R","RT0603BRD07475KL"),
                              ("R107","470000R","RT0603BRD07470KL"),
                              ("R108","59000R","RT0603BRD0759KL"),
                              ("R110","2490R","RT0603BRD072K49L"),
                              ("R111","0.33R","WFMB2512R3300FEA")):
            origin = devices[attrs[ref]]
            self.assertEqual(text[origin["x"]-16,origin["y"]-21],[value])
            for part in (board[ref],self.parts[ref]["props"]):
                self.assertEqual((part["Value"],part["Manufacturer Part"]),(value,mpn))
        self.assertNotEqual(board["R105"]["Device"],board["R107"]["Device"])

    def test_overvoltage_envelope(self):
        def ohm(n):
            return int(self.parts[f"R{n}"]["props"]["Value"].removesuffix("R"))

        signs = (-1,1)
        k = [(1+Fraction(a,1000))*(1+Fraction(b,400)) for a,b in product(signs,repeat=2)]

        def corners(top,sense):
            # Solve KCL from the bottom-leg current plus signed pin leakage.
            vals = []
            for a,b,d,i in product(k,k,signs,signs):
                mv = sense+30*d
                ua = 1000*mv/(ohm(108)*b)+Fraction(i,10)
                vals.append(mv+ua*top*a/1000)
            return [floor(min(vals)),ceil(max(vals))]

        previous = corners(475000,1500)
        trip,back = (corners(ohm(107),level) for level in (1500,1450))
        self.assertEqual(previous,[13174,13982])
        self.assertEqual(trip,[13051,13851])
        self.assertEqual(back,[12606,13400])
        self.assertGreater(trip[0],12960)
        self.assertLess(trip[1],previous[1])
        self.assertGreater(min(trip[0]-12960,14000-trip[1]),
                           min(previous[0]-12960,14000-previous[1]))
        mx = 2**32-1
        rows = [[1,1,0],[100,1300,18999],[100,1300,19000],[100,1300,19001],[mx,mx,mx]]
        cfg = config(1975000000,source="J1")
        outputs = batch(self.exe,[cfg]+[dict(cfg,surge_bounds=r) for r in rows],TOOL)
        self.assertIsNone(outputs[0]["entry"]["surge_upper_uv"])
        self.assertIsNone(outputs[0]["entry"]["surge_below_limit"])
        for (slew,delay,extra),out in zip(rows,outputs[1:],strict=True):
            entry = out["entry"]
            self.assertEqual((entry["trip_mv"],entry["recovery_mv"]),(trip,back))
            self.assertEqual((entry["normal_margin_mv"],entry["regulator_margin_mv"]),(91,149))
            value = trip[1]*1000+slew*delay+extra
            self.assertEqual(entry["surge_upper_uv"],value)
            self.assertIs(entry["surge_below_limit"],value<14000000)
            self.assertIsNone(entry["power_chain_match"])
            self.assertFalse(out["hardware_run"] or out["stream_authorized"] or entry["inrush_verified"])
        malformed = [None,[],[1,1],[1,1,1,0],[0,1,0],[1,0,0],[1,1,-1],
                     [False,1,1],[1,1.5,0],[1,1,mx+1]]
        batch(self.exe,[dict(cfg,surge_bounds=row) for row in malformed],TOOL,invalid=True)

    def test_bounds_and_missing_data(self):
        base = config(1975000000,source="J1")
        hi = 2**32-1
        good = [11040,12960,1696,100,3019,True]
        rows = [good,[11040,11040,1,0,0,True]]
        for i,value in [(0,11039),(0,12961),(1,12961),(1,11039),(2,0),(2,1697),
                        (3,101),(4,3020),(5,False)]:
            rows.append(good[:i]+[value]+good[i+1:])
        rows.append([hi]*5+[True])
        outputs = batch(self.exe,[base]+[dict(base,slot_window=w) for w in rows],TOOL)
        empty = outputs[0]["entry"]
        for key in ("upper_mw","window_ok","power_chain_match"):
            self.assertIsNone(empty[key])
        for i,(w,out) in enumerate(zip(rows,outputs[1:],strict=True)):
            entry = out["entry"]
            self.assertEqual(entry["load_ceiling_ma"],1696)
            self.assertEqual(entry["upper_mw"],(w[1]*w[2]+999)//1000+w[4])
            self.assertIs(entry["window_ok"],i<2)
            self.assertIs(entry["power_chain_match"],None if i<2 else False)
            self.assertFalse(entry["inrush_verified"] or out["hardware_run"] or out["stream_authorized"])
        bad = [None,good[:-1],good+[1],good[:-1]+[1]]
        for v in (-1,2**32,True,1.5,"11040"):
            bad.append([v]+good[1:])
        batch(self.exe,[dict(base,slot_window=w) for w in bad],TOOL,invalid=True)

    def test_full_chain(self):
        ramp = [[0,127,0,0,0,0],[5000,255,0,2900000,0,3350000],
                [95000,255,2900000,3230000,3200000,3350000],
                [105000,255,3190000,3300000,3200000,3350000]]
        window = [11900,12100,1000,100,0,True]
        for cfg in (config(1975000000,source="J1"),config(2000000000,source="J1"),
                    config(175000000,675000000),config(175000000,675000000,1975000000,2575000000)):
            full = dict(fixture(cfg),ramp_trace=ramp,slot_window=window)
            cases = [full,dict(full,slot_window=window[:-1]+[False]),dict(full,ramp_trace=ramp[:-1]),
                     {k:v for k,v in full.items() if k!="slot_window"}]
            for out,want in zip(batch(self.exe,cases,TOOL),(True,False,False,None),strict=True):
                self.assertIs(out["entry"]["power_chain_match"],want)
                self.assertFalse(out["entry"]["inrush_verified"] or out["stream_authorized"] or
                                 out["manufacturing_released"] or out["hardware_run"])
