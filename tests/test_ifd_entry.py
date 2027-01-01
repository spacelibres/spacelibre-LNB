"""Independent checks of the slot switch, not measurements of the card."""
from itertools import product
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
        pair("C219","4.7uF","VIN12_F","GND")
        pair("C220","22nF","SW_TSTART","GND")
        pair("R35","10000R","V1V8_IO","DIG_PG")
        for i,(r,a,b) in enumerate([(475000,"FUSE_OUT","SW_UV"),(82500,"SW_UV","GND"),
                                   (475000,"FUSE_OUT","SW_OV"),(59000,"SW_OV","GND"),
                                   (150000,"SW_MODE","GND"),(2550,"SW_ILIM","GND")],105):
            pair("R"+str(i),str(r)+"R",a,b)
        self.assertEqual(self.parts["U6"]["pinInfoMap"]["E12"]["net"],"DIG_PG")
        # Independently enumerate initial tolerance, drift, sense and leakage.
        signs = (-1,1)
        k = [(1+d*.001)*(1+t*.0025) for d,t in product(signs,repeat=2)]
        for rb,ref,expected in [(82500,1500,(9827,10449)),(82500,1450,(9491,10109)),
                                (59000,1500,(13175,13982)),(59000,1450,(12725,13527))]:
            mv = [(ref+d*30)*(1+475000*x/(rb*y))+i*.0001*475000*x
                  for x,y,d,i in product(k,k,signs,signs)]
            self.assertEqual((round(min(mv)),round(max(mv))),expected)
        limits = [4500*(1+.035*s)/(2.55*r) for s,r in product(signs,k)]
        self.assertEqual((int(min(limits)),round(max(limits))),(1696,1833))
        self.assertLess(max(limits),2100)
        self.assertLess(.95,150e3*.99**2*8e-6)
        self.assertLess(150e3*1.01**2*12e-6,2)
        timer = [22000*(1+.05*d)*(1+.003*t)*(1.5+.075*v)/(5+.5*i)
                 for d,t,v,i in product(signs,repeat=4)]
        self.assertEqual((round(min(timer),3),round(max(timer),3)),(5398.755,8109.255))
        self.assertLess(220*12.96/(min(limits)/1000-1),min(timer))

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
        ramp = [[0,127,0,0],[5000,255,0,2900000],[95000,255,2900000,3230000],
                [105000,255,3190000,3300000]]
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
