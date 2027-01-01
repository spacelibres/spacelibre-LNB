"""Regression checks on the native JLCEDA PCB and both independent exports."""
from collections import Counter, defaultdict
import csv
from fractions import Fraction
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "hardware/ifd/adi"
PROJECT = ROOT / "SpaceLibre-IFD-ADI"
REVIEW = ROOT / "review"


def records(path):
    for row in path.read_text(encoding="utf8").splitlines():
        if row and not row.endswith("|||"):
            h, v = row.removesuffix("|").split("||", 1)
            yield json.loads(h), json.loads(v)


def load(name):
    return json.loads((REVIEW / name).read_bytes())["components"]


class AdiBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sch, cls.pcb = load("native.json"), load("board.json")
        cls.footprints = defaultdict(dict)
        cls.objects = defaultdict(list)
        cls.boards = []
        for h, v in records(PROJECT / "pcb/PCB1.epcb2"):
            if h["type"] == "DOCHEAD":
                kind, uid = v["docType"], v["uuid"]
                if kind == "PCB":
                    cls.boards.append(uid)
            if kind == "FOOTPRINT" and h["type"] == "PAD":
                cls.footprints[uid][h["id"]] = v
            if kind == "PCB":
                cls.objects[h["type"]].append((h.get("id"), v))
        cls.refs = {v["value"]: v["parentId"] for _, v in cls.objects["ATTR"]
                    if v["key"] == "Designator" and v["valueVisible"]}

    def test_paste_library_and_supplier(self):
        props = {c["props"]["Designator"]:c["props"] for c in self.sch.values()}
        for export in (self.sch,self.pcb):
            u6 = export[props["U6"]["Unique ID"]]["props"]
            self.assertEqual((u6["Supplier"],u6["Supplier Part"],u6["Manufacturer Part"]),
                             ("LCSC","C6755022","XCAU15P-2FFVB676I"))
            self.assertEqual(u6["Footprint"], "ad27100000000001")
            self.assertEqual(u6["3D Model"],"beebddd0c70e4b42a3c21ca05d8ac78e|0819f05c4eef4c71ace90d822a990e87")
            self.assertEqual(u6["3D Model Transform"],"1062.99,1062.99,0,0,0,0,0,0,0")
        # Check both embedded libraries. A stale schematic copy can undo the
        # repair on the next transfer to PCB even if the last Gerber was good.
        ids = {props[k]["Footprint"]: k for k in ("U2","U5","U6","T1","U25")}
        for path in (PROJECT/"pcb/PCB1.epcb2",PROJECT/"sch/Schematic1/P1.esch2"):
            ordinary,split,windows = Counter(),Counter(),Counter()
            ref = None
            for h,v in records(path):
                if h["type"]=="DOCHEAD":
                    ref = ids.get(v["uuid"])
                if not ref:
                    continue
                if h["type"]=="META" and ref=="U6":
                    # The library's similarly named package has a different
                    # land and stencil. Do not relabel this as the stock part.
                    self.assertEqual((v["title"], v["source"]), ("SL_FFVB676_REVIEW", ""))
                if h["type"]=="FILL" and v["layerId"]==7:
                    self.assertEqual(v["fillStyle"],"SOLID")
                    windows[ref]+=1
                if h["type"]!="PAD":
                    continue
                paste = v["topPasteExpansion"],v["bottomPasteExpansion"]
                if (ref,v["num"]) in (("T1","G"),("U5","EP"),("U25","21")):
                    self.assertEqual(paste,(-3937,-3937))
                    split[ref]+=1
                elif ref!="U25":
                    self.assertEqual(paste,(0,0),(ref,v["num"]))
                    ordinary[ref]+=1
                    if ref=="U6":
                        self.assertEqual(v["defaultPad"]["padType"],"OVAL")
                        for k in ("width","height"):
                            self.assertAlmostEqual(v["defaultPad"][k]*.0254,.50)
                        self.assertAlmostEqual(v["topSolderExpansion"]*.0254,.075)
            self.assertEqual(ordinary,{"U2":196,"U5":68,"U6":676,"T1":3})
            self.assertEqual(split,{"T1":6,"U5":1,"U25":1})
            self.assertEqual(windows,{"T1":42,"U5":25,"U25":4})

    def test_step_stencil_and_if_launch(self):
        with (ROOT/"stencil.csv").open(encoding="utf8") as f:
            self.assertEqual(list(csv.reader(f))[1:],[
                ["T","base","120","","","","","2060","review"],
                ["T","J1","80","5.800","76.750","11.050","82.050","5","review"],
                ["T","J4","80","17.700","83.900","23.000","89.100","5","review"],
                ["B","base","100","","","","","15","review"]])
        def mm(v,*keys):
            return tuple(round(v[k]*.0254,5) for k in keys)
        j1 = dict(self.objects["COMPONENT"])[self.refs["J1"]]
        self.assertEqual((j1["layerId"],j1["angle"],mm(j1,"x","y")),(1,90,(8.4,79.4)))
        self.assertCountEqual([(v["layerId"],mm(v,"startX","startY","endX","endY","width"))
                               for _,v in self.objects["LINE"] if v["netName"]=="IF_IN"],
                              [(15,(8.81,79.4,10.06,79.4,.13)),(1,(13.18492,79.4,10.06,79.4,.18))])
        self.assertFalse(any(v["netName"]=="IF_IN" for _,v in self.objects["ARC"]))
        self.assertCountEqual([mm(v,"centerX","centerY") for _,v in self.objects["VIA"]
                               if v["netName"]=="IF_IN" and v["ruleName"]=="L1-L2"],
                              [(8.81,79.4),(10.06,79.4)])
        grounds = {mm(v,"centerX","centerY") for _,v in self.objects["VIA"]
                   if v["netName"]=="GND" and not v["ruleName"]}
        for xs,ys in [((7.95,8.85,9.70,10.55),(77.45,81.36)),((6.93,9.86),(78.32,80.47))]:
            self.assertTrue({(x,y) for x in xs for y in ys} <= grounds)

    def test_physical_pad_to_schematic(self):
        prof = json.loads((PROJECT / (PROJECT.name + ".eprj3")).read_bytes())["profile"]
        self.assertEqual(self.boards, list(prof["pcbs"]))
        self.assertEqual(prof["pcbs"][self.boards[0]]["board"], self.objects["META"][0][1]["board"])
        self.assertEqual(self.sch.keys(), self.pcb.keys())
        instances = dict(self.objects["COMPONENT"])
        self.assertEqual(len(instances), 308)
        self.assertEqual(set(instances), set(self.refs.values()))
        expected = {}
        for uid, c in self.sch.items():
            props, board = c["props"], self.pcb[uid]
            ref = props["Designator"]
            part = self.refs[ref]
            self.assertEqual(instances[part]["attrs"]["Unique ID"], uid)
            for attr in ("Device", "Footprint", "Designator", "Manufacturer Part", "Supplier Part"):
                self.assertEqual(props.get(attr) or "", board["props"].get(attr) or "", ref)
            pins = {i: p["net"] for i, p in c["pinInfoMap"].items()}
            self.assertEqual(pins, {i: p["net"] for i, p in board["pinInfoMap"].items()}, ref)
            pads = self.footprints[props["Footprint"]]
            self.assertEqual({p["num"] for p in pads.values()}, set(pins), ref)
            for pid, pad in pads.items():
                expected[part, pad["num"], pid] = pins[pad["num"]]
        actual = self.objects["PAD_NET"]
        self.assertEqual(len(actual), 2098)
        self.assertEqual({tuple(json.loads(i)[1:]): v["padNet"] for i, v in actual}, expected)

    def test_adc_receiver_terminations(self):
        devices = dict(self.objects["COMPONENT"])
        self.assertEqual({r for r,uid in self.refs.items() if devices[uid]["layerId"]==2},
                         {"C96","R102","R103","C217","U24","R104"})
        for ref,pair,centre,angle in [("R102","SR_ADC",(54,65.91),0),
                                      ("R103","SYNCB",(48.69,71.8),270)]:
            obj = devices[self.refs[ref]]
            part = self.sch[obj["attrs"]["Unique ID"]]["props"]
            self.assertEqual((part["Manufacturer Part"],part["Value"]),("ERJ-1GNF1000C","100R"))
            self.assertEqual(obj["angle"]%360, angle)
            self.assertLess(math.dist(centre, [obj[k]*.0254 for k in ("x","y")]),1e-6)
            silk, = [v for _,v in self.objects["ATTR"] if v.get("key")=="Designator"
                     and v.get("value")==ref]
            self.assertTrue(silk["layerId"]==4 and silk["mirror"] and silk["valueVisible"])
            for pad in self.footprints[part["Footprint"]].values():
                sign = 1 if pad["num"]=="2" else -1
                self.assertAlmostEqual(pad["centerX"]*.0254,sign*.29,places=6)
                self.assertAlmostEqual(pad["defaultPad"]["width"]*.0254,.26,places=6)
                self.assertAlmostEqual(pad["defaultPad"]["height"]*.0254,.30,places=6)
                net = pair + ("_P" if sign==1 else "_N")
                pad_xy = ((54+sign*.29,65.91) if ref=="R102" else (48.69,71.8-sign*.29))
                seg, = [v for _,v in self.objects["LINE"] if v["layerId"]==2 and v["netName"]==net]
                a,b = ([seg[p+k]*.0254 for k in "XY"] for p in ("start","end"))
                self.assertLess(math.dist(b,pad_xy),1e-6)
                for k in (0,1):
                    self.assertAlmostEqual(abs(a[k]-b[k]),.51,places=6)
                self.assertAlmostEqual(seg["width"]*.0254,.13,places=6)
                vias = [(v["centerX"]*.0254,v["centerY"]*.0254)
                        for _,v in self.objects["VIA"] if v["netName"]==net]
                self.assertEqual(len(vias),2)
                self.assertTrue(any(math.dist(a,v)<1e-6 for v in vias))

    def test_vco_bypass(self):
        devices = dict(self.objects["COMPONENT"])
        cap = devices[self.refs["C96"]]
        chip = devices[self.refs["U5"]]
        self.assertEqual((cap["layerId"],cap["angle"]%360),(2,180))
        self.assertEqual((chip["layerId"],chip["angle"]%360),(1,270))
        def xy(v,a="x",b="y"):
            return (round(v[a]*.0254,5),round(v[b]*.0254,5))
        self.assertEqual(xy(cap),(49.275,50.55))
        silk, = [v for _,v in self.objects["ATTR"] if v["key"]=="Designator" and v["value"]=="C96"]
        self.assertTrue(silk["mirror"] and silk["valueVisible"] and silk["layerId"]==4)
        self.assertEqual(xy(silk),(49.275,51.72))
        comp = self.sch[cap["attrs"]["Unique ID"]]
        self.assertEqual((comp["props"]["Manufacturer Part"],comp["props"]["Value"]),
                         ("0402B104K160NT","100nF"))
        vco = self.sch[chip["attrs"]["Unique ID"]]
        pad, = [v for v in self.footprints[vco["props"]["Footprint"]].values() if v["num"]=="10"]
        x,y = xy(chip)
        dx,dy = xy(pad,"centerX","centerY")
        self.assertEqual((x+dy,y-dx),(49.75,50.75))
        self.assertEqual(vco["pinInfoMap"]["10"]["net"],"V3V3_VCO")
        wires = {(v["layerId"],v["netName"],xy(v,"startX","startY"),xy(v,"endX","endY"))
                 for _,v in self.objects["LINE"]}
        vias = {(v["netName"],xy(v,"centerX","centerY")) for _,v in self.objects["VIA"]}
        self.assertIn((1,"V3V3_VCO",(49.75,50.75),(49.75,49.75)),wires)
        for pin,net,via in [("1","V3V3_VCO",(49.75,49.75)),("2","GND",(48.8,49.61))]:
            self.assertEqual(comp["pinInfoMap"][pin]["net"],net)
            self.assertIn((net,via),vias)
            self.assertIn((2,net,via,(via[0],50.55)),wires)
            pad, = [p for p in self.footprints[comp["props"]["Footprint"]].values() if p["num"]==pin]
            x,y = xy(cap)
            self.assertLess(abs(x-pad["centerX"]*.0254-via[0]),.06)
            self.assertGreater(y-via[1]-.5*pad["defaultPad"]["height"]*.0254,.50)

    def test_edge_fingers(self):
        edge = next(c for c in self.sch.values() if c["props"]["Designator"] == "J3")
        with (REVIEW / "contacts.csv").open(encoding="utf8", newline="") as f:
            table = list(csv.DictReader(f))
        nets = {r["pin"]: r["net"] for r in table}
        self.assertEqual(len(table), 64)
        self.assertEqual(nets, {n: p["net"] or "-" for n, p in edge["pinInfoMap"].items()})
        for k in ("A1", "B31"):
            self.assertEqual(nets[k], "PRES")
        self.assertEqual(nets["A11"], "PERST_N")
        for i, (rx, tx) in enumerate(zip([14, 19, 23, 27], [16, 21, 25, 29])):
            for j, side in enumerate("PN"):
                self.assertEqual(nets[f"B{rx+j}"], f"PCIE_RX{i}_{side}")
                self.assertEqual(nets[f"A{tx+j}"], f"EDGE_TX{i}_{side}")
        for p in self.footprints[edge["props"]["Footprint"]].values():
            key = p["num"]
            self.assertEqual(p["layerId"], 1 if key[0] == "B" else 2)
            self.assertAlmostEqual(p["defaultPad"]["width"] * .0254, .7, places=4)
            self.assertAlmostEqual(p["defaultPad"]["height"] * .0254,
                                   3.2 if key in {"A1", "B31"} else 4.2, places=4)
            self.assertAlmostEqual((p["centerY"] + p["defaultPad"]["height"]/2)*.0254,
                                   5.6, places=4)
            self.assertLess(p["topPasteExpansion"], -100)
            self.assertLess(p["bottomPasteExpansion"], -100)

    def test_ffvb676_and_unused_rx_returns(self):
        u6 = dict(self.objects["COMPONENT"])[self.refs["U6"]]
        part = self.sch[u6["attrs"]["Unique ID"]]["props"]
        def xy(v,a,b):
            return tuple(round(v[k]*.0254,5) for k in (a,b))
        self.assertEqual((u6["angle"],u6["layerId"],xy(u6,"x","y")),(0,1,(79,44)))
        rows = "A B C D E F G H J K L M N P R T U V W Y AA AB AC AD AE AF".split()
        expected = [(row+str(col+1),(col-12.5,12.5-i)) for i,row in enumerate(rows) for col in range(26)]
        self.assertCountEqual([(v["num"],xy(v,"centerX","centerY"))
                               for v in self.footprints[part["Footprint"]].values()],expected)
        routes = {(kind,xy(v,"startX","startY"),xy(v,"endX","endY"),v.get("angle") or 0)
                  for kind in ("LINE","ARC") for _,v in self.objects[kind]
                  if v["netName"]=="GND" and v["layerId"]==1 and abs(v["width"]*.0254-.14)<1e-6}
        vias = {xy(v,"centerX","centerY") for _,v in self.objects["VIA"]
                if v["netName"]=="GND" and v["viaType"]=="NORMAL" and
                xy(v,"holeDiameter","viaDiameter")==(.2,.4)}
        for x in (66.5,67.5):
            for y in (51.5,49.5,47.5,45.5,43.5):
                via = x+.5,y-.5
                self.assertIn(("LINE",(x,y),via,0),routes)
                self.assertIn(via,vias)
            # Tangent to the straight and diagonal sections at the R-row pad.
            a = x,42.32
            b = round(x-.18/math.sqrt(2),5),round(42.5+.18/math.sqrt(2),5)
            self.assertIn(("LINE",(x,41.5),a,0),routes)
            self.assertIn(("ARC",a,b,45),routes)
            self.assertIn(("LINE",b,(x-.5,43),0),routes)
            self.assertIn((x-.5,43),vias)

    def test_diode_returns(self):
        # Both escapes stay on L1. The ends overlap the existing grounded
        # annular rings, with neither drill centre in the BGA land.
        def coord(v,a,b):
            return tuple(round(v[k]*.0254,5) for k in (a,b))
        for start,end,via in [((78.5,41.5),(78.046,41.046),(78,41)),
                              ((79.5,41.5),(79.954,41.954),(80,42))]:
            seg, = [v for _,v in self.objects["LINE"] if v["layerId"]==1
                    and coord(v,"startX","startY")==start]
            self.assertEqual(seg["netName"],"GND")
            self.assertEqual(coord(seg,"endX","endY"),end)
            self.assertAlmostEqual(seg["width"]*.0254,.13,places=5)
            drill, = [v for _,v in self.objects["VIA"] if coord(v,"centerX","centerY")==via]
            self.assertEqual(drill["netName"],"GND")
            self.assertEqual(coord(drill,"holeDiameter","viaDiameter"),(.2,.4))
            self.assertLess(math.dist(end,via),.1)

    def test_keyway_and_nonplated_tooling(self):
        def mm(path):
            return [x if i and path[i-1]=="ARC" or isinstance(x,str) else round(x*.0254, 5)
                    for i,x in enumerate(path)]
        loops = [v for _,v in self.objects["POLY"] if v["layerId"] == 11]
        self.assertTrue(all(v["locked"] and not v["netName"] for v in loops))
        edge, *holes = sorted(loops, key=lambda v: -len(v["path"]))
        self.assertEqual(mm(edge["path"][28:39]), [56.2,.5,56.2,7.56,"ARC",-180,
                                                   58.1,7.56,"L",58.1,.5])
        self.assertCountEqual([mm(h["path"]) for h in holes], [
            [a,y,"ARC",180,b,y,"ARC",180,a,y]
            for a,b,y in [(5.91,9.09,9.35),(5.91,9.09,94.75),(152.41,155.59,105)]])
        openings = []
        for _,v in self.objects["FILL"]:
            if v["layerId"] in (5,6):
                self.assertTrue(v["locked"] and v["fillStyle"]=="SOLID")
                self.assertEqual(len(v["path"]),1)
                openings.append((v["layerId"],mm(v["path"][0])))
        self.assertCountEqual(openings, [(layer,[a,0,"L",b,0,b,5.66,a,5.66,a,0])
                                         for layer in (5,6) for a,b in [(45,56.2),(58.1,79.3)]])
        # Straight exit followed by opposite-sweep tangent arcs. The full
        # endpoint audit below also checks the transition to the next line.
        for net,layer,x,y,dx,dy in (("SLOT12",1,45.65,5.3,.5,2),("GND",2,77.65,5.075,.48,1.35)):
            def select(kind,sx,sy):
                one, = [v for _,v in self.objects[kind]
                        if v["layerId"]==layer and v["netName"]==net
                        and mm([v["startX"],v["startY"]])==[round(sx,5),round(sy,5)]]
                return one
            for w,px,py in [(select("LINE",x,3.5),x,y),
                            (select("ARC",x,y),x+dx/2,y+dy/2),
                            (select("ARC",x+dx/2,y+dy/2),x+dx,y+dy)]:
                self.assertEqual(mm([w["endX"],w["endY"]]),[round(px,5),round(py,5)])

    def test_outline_clearance_matrix(self):
        # JLCEDA Pro 4.1.140 stores the SAFE matrix in mil. The board
        # outline / pour intersection is distinct from the SMD clearance.
        rule, = [v for key, v in self.objects["RULE"]
                 if json.loads(key) == ["RULE", "SAFE", "copperThickness1oz"]]
        self.assertEqual(rule["ruleState"], "DEFAULT")
        context = rule["ruleContext"]
        self.assertEqual(context["isForAll"], "ALL")
        spacing, = context["safeSpacing"]
        self.assertTrue(spacing["isOpen"])
        self.assertEqual(spacing["content"][11], [11.8]*7 + [14] + [11.8]*3)

    def test_stack_and_copper(self):
        layers = {v["layerId"] for _, v in self.objects["LAYER"]
                  if v["use"] and 15 <= v["layerId"] <= 46}
        self.assertEqual(layers, set(range(15, 21)))
        self.assertEqual(len([v for _, v in self.objects["POLY"] if v["layerId"] == 11]), 4)
        self.assertEqual({v["layerId"] for _, v in self.objects["POUR"] if v["netName"] == "GND"},
                         {1, 15, 17, 20})
        self.assertEqual(len(self.objects["POUR"]), len(self.objects["POURED"]))
        self.assertCountEqual([v["netName"] for _, v in self.objects["VIA"] if v["ruleName"]],
                              ["IF_IN", "IF_IN", "RF_EXT", "RF_EXT"])
        ends, routed = defaultdict(list), set()
        for kind in ("LINE", "ARC"):
            self.assertTrue(self.objects[kind])
            for _, v in self.objects[kind]:
                layer, net = v["layerId"], v["netName"]
                self.assertNotIn(layer, {17, 20})
                if layer == 15:
                    self.assertIn(net, {"IF_IN", "RF_EXT"})
                self.assertGreaterEqual(v["width"]*.0254, .12699)
                routed.add(net)
                if kind == "ARC":
                    self.assertTrue(0 < abs(v["angle"]) < 180)
                    continue
                a, b = [(v[p+"X"], v[p+"Y"]) for p in ("start", "end")]
                for x, y in [(a, b), (b, a)]:
                    ends[net, layer, x].append((y[0]-x[0], y[1]-x[1]))
        for k, vectors in ends.items():
            if len(vectors) == 2:
                (x, y), (u, v) = vectors
                self.assertGreater(abs(x*u+y*v), 1e-7, k)
        for stem in ("DCLK", "SR_ADC", "GTREF", "SR_FPGA", "SYNCB", "GT_RX0", "GT_RX1",
                     "PCIE_REF", *(f"PCIE_{d}{i}" for d in ("RX", "TX") for i in range(4))):
            self.assertLessEqual({stem+"_P", stem+"_N"}, routed)
        reports = json.loads((REVIEW / "pcb-drc.json").read_bytes())
        self.assertIsInstance(reports, list)
        reported = []
        for group in reports:
            self.assertEqual(group["name"], "Clearance Error")
            for category in group["list"]:
                self.assertEqual(category["name"], "Board Outline to SMD Pad")
                for item in category["list"]:
                    # Still on hold. Fail on any issue outside the documented keyway.
                    reported.append(item["obj2"]["suffix"].split()[-1])
                    self.assertEqual(item["explanation"]["param"]["minDistance"], "0.2mm")
                    self.assertEqual(item["explanation"]["param"]["shouldBe"], ">= 0.3mm")
                    self.assertTrue(item["visible"])
        self.assertCountEqual(reported, ["J3_A11", "J3_A12", "J3_B11", "J3_B12"])

    def test_attenuator_chains(self):
        # Traverse the actual ordered copper primitives (including arcs).
        # A duplicate path would raise vertex degree or leave unvisited edges.
        def point(x,y):
            return round(x*25400),round(y*25400)

        for net,src,dst,load in (
                ("DSA_CLK",(27900000,53000000),(22600000,63400000),(24417185,61100000)),
                ("DSA_DATA",(27900000,52300000),(22600000,63900000),(24417185,62500000)),
                ("DSA_LE",(27900000,51700000),(22600000,64400000),(24417185,63900000))):
            graph = defaultdict(list)
            def join(a,b):
                graph[a].append(b)
                graph[b].append(a)
            for kind in ("LINE","ARC"):
                for _,s in self.objects[kind]:
                    if s["netName"]==net:
                        join(*[(s["layerId"],point(s[p+"X"],s[p+"Y"])) for p in ("start","end")])
            for _,s in self.objects["VIA"]:
                if s["netName"]==net:
                    pt = point(s["centerX"],s["centerY"])
                    join((1,pt),(19,pt))
            self.assertEqual({k for k,v in graph.items() if len(v)==1}, {(1,src),(1,dst)})
            self.assertLessEqual(max(map(len,graph.values())),2)
            visited = set()
            curr = (1,src)
            while curr not in visited:
                visited.add(curr)
                if curr==(1,dst):
                    break
                curr, = set(graph[curr])-visited
            self.assertEqual(visited,set(graph))
            self.assertTrue(any(layer==1 and math.dist(pt,load)<50000 for layer,pt in visited))

        # VCCA is pin 16. VCCB is pin 15, on a separate supply.
        for ref, x in (("C177", 26.3), ("C176", 29.9)):
            cap = dict(self.objects["COMPONENT"])[self.refs[ref]]
            self.assertEqual((cap["angle"],cap["layerId"],point(cap["x"],cap["y"])),
                             (90,1,(round(x*1e6),56700000)))
            self.assertIn((round(x*1e6),58300000), {
                point(v["centerX"],v["centerY"]) for _,v in self.objects["VIA"]
                if v["netName"]=="GND"})
        feed = [v for t in ("LINE","ARC") for _,v in self.objects[t]
                if v["netName"]=="V1V8_IO" and v["layerId"]==1
                and 26<=v["startX"]*.0254<=28 and 54.2<v["startY"]*.0254<56.7]
        self.assertEqual(len(feed),5)
        for v in feed:
            self.assertAlmostEqual(v["width"]*.0254,.25)
        self.assertEqual(sum(point(s[p+"X"],s[p+"Y"])==(26200000,54600000)
                             for s in feed for p in ("start","end")),2)

    def test_routes_by_net_and_layer(self):
        groups = defaultdict(list)
        lengths = Counter()
        for kind in ("LINE", "ARC"):
            for _, seg in self.objects[kind]:
                net, layer = seg["netName"], seg["layerId"]
                points = [seg[key] for key in ("startX", "startY", "endX", "endY")]
                deg = seg.get("angle", 0)
                groups[net, layer].append([round(x*25400) for x in points]+[round(deg*1e6)])
                a = abs(math.radians(deg))
                chord = math.dist(points[:2], points[2:])*.0254
                lengths[net] += chord if not a else chord*a/(2*math.sin(a/2))
        via_count = Counter(v["netName"] for _, v in self.objects["VIA"])
        with (ROOT / "expansion.csv").open(encoding="utf8", newline="") as stream:
            for pin in csv.DictReader(stream):
                net = pin["net"]
                if net == "GND":
                    continue
                layers = sorted(layer for name, layer in groups if name == net)
                self.assertGreater(lengths[net], 0)
                self.assertEqual(layers, list(map(int, pin["layer_ids"].split())))
                self.assertEqual(via_count[net], int(pin["vias"]))
                if net.endswith(("_P", "_N")):
                    self.assertAlmostEqual(lengths[net], float(pin["length_mm"]), delta=.00051)
        # Same P/N polarity through the two equal-value coupling capacitors.
        paths = [("CLK2950", "DCLK"), ("CLK184", "GTREF"), ("SR_ADC",), ("SR_FPGA",),
                 ("SYNCB",), ("PCIE_REF",)]
        paths.extend((f"TX{i}", f"GT_RX{i}") for i in range(2))
        for i in range(4):
            paths.extend([(f"PCIE_RX{i}",), (f"PCIE_TX{i}", f"EDGE_TX{i}")])
        for stems in paths:
            totals = [sum(lengths[s+"_"+p] for s in stems) for p in "PN"]
            self.assertGreater(min(totals), 0)
            self.assertLess(abs(totals[0]-totals[1]), .05, stems)

        env = os.environ.copy()
        if not env.get("CARGO_TARGET_DIR"):
            work = tempfile.TemporaryDirectory(prefix="ifd-pcb-")
            self.addCleanup(work.cleanup)
            env.update(CARGO_TARGET_DIR=work.name, CARGO_INCREMENTAL="0")
        output = subprocess.check_output(
            ["cargo", "build", "--locked", "--features", "mcp", "--bin", "lnb-mcp",
             "--message-format=json"], cwd=ROOT.parents[2], text=True, env=env)
        exe = next(obj["executable"] for obj in map(json.loads, output.splitlines())
                   if obj.get("executable") and obj["target"]["name"] == "lnb-mcp")
        req = [dict(jsonrpc="2.0", id=0, method="initialize", params=dict(
            protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="pcb", version="1"))),
            dict(jsonrpc="2.0", method="notifications/initialized")]
        for i, rows in enumerate(groups.values(), 1):
            req.append(dict(jsonrpc="2.0", id=i, method="tools/call",
                            params=dict(name="lnb_ifd_routes", arguments=dict(segments=rows, inspect_lines=True))))
        payload = "".join(json.dumps(x)+"\n" for x in req)
        responses = subprocess.check_output([exe], input=payload, text=True, timeout=60)
        results = {r["id"]: r["result"] for r in map(json.loads, responses.splitlines())}
        self.assertEqual(set(results), set(range(len(groups)+1)))
        ground_vias = {(round(v["centerX"]*25400), round(v["centerY"]*25400))
                       for _, v in self.objects["VIA"] if v["netName"] == "GND"}
        # Keep a review record for every finding. It is not a waiver or
        # a signal-integrity verdict. Never accept an overlap on any net.
        with (REVIEW / "junctions.csv").open(encoding="utf8", newline="") as stream:
            audit = list(csv.DictReader(stream))
        physical = {1:1, 15:2, 16:3, 17:4, 18:5, 19:6, 20:7, 2:8}
        actual = []
        for i, ((net, layer), rows) in enumerate(groups.items(), 1):
            self.assertFalse(results[i]["isError"])
            report = json.loads(results[i]["content"][0]["text"])["result"]
            self.assertEqual(report["segments"], len(rows))
            self.assertEqual(report["scope"], "shared_endpoints_and_straight_centrelines")
            pairs = report["line_pairs"]
            self.assertEqual(pairs["lines"], sum(not r[4] for r in rows))
            self.assertFalse(pairs["truncated"])
            self.assertEqual(pairs["overlaps"], 0, (net, layer))
            self.assertEqual(len(pairs["findings"]), pairs["crossings"]+pairs["tees"])
            for item in pairs["findings"]:
                # Independently intersect the two implicit Cartesian lines.
                def implicit(index):
                    x,y,u,v,sweep = rows[index]
                    self.assertEqual(sweep, 0)
                    return y-v, u-x, x*v-u*y
                a,b,c = implicit(item["segments"][0])
                d,e,f = implicit(item["segments"][1])
                x = Fraction(b*f-e*c, a*e-d*b)
                y = Fraction(c*d-f*a, a*e-d*b)
                actual.append((net, physical[layer], item["reason"], round(x), round(y)))
            for finding in report["violations"]:
                self.assertEqual(finding["reason"], "branch", (net, layer, finding))
                if net=="GND":
                    self.assertEqual(layer, 1)
                    self.assertIn(tuple(finding["at_nm"]), ground_vias)
                actual.append((net, physical[layer], "branch", *finding["at_nm"]))
        self.assertCountEqual(actual, [(r["net"],int(r["layer"]),r["kind"],int(r["x_nm"]),int(r["y_nm"]))
                                       for r in audit])
        self.assertEqual(Counter(p[2] for p in actual), {"branch":46, "crossing":15, "tee":60})
        self.assertFalse(any(n in {"DSA_CLK","DSA_DATA","DSA_LE"} for n,*_ in actual))
