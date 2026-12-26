"""Read the saved JLC Pro PCB section, excluding embedded library drawings."""
import csv
import json
import re
from pathlib import Path
import unittest
import hashlib
import math
from collections import defaultdict

A4 = (Path(__file__).resolve().parents[1] /
      "hardware/lnb-v1/pcb/SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2")

MOUNTS = {(-12, 42), (47, 42), (-12, -7), (47, -7)}


def endpoints(v):
    return tuple(complex(v[key+"X"], v[key+"Y"])*.0254 for key in ("start", "end"))


def path_mm(v):
    """Only for centre-line intersections. At most 1 degree and 0.025 um sagitta."""
    a, b = endpoints(v)
    yield a
    if "angle" in v:
        theta = math.radians(v["angle"])
        center = (a+b)/2 + 0.5j*(b-a)/math.tan(theta/2)
        steps = math.ceil(abs(v["angle"]))
        assert abs(a-center)*(1-math.cos(theta/(2*steps))) < .000025
        for k in range(1, steps):
            t = theta*k/steps
            yield center + (a-center)*complex(math.cos(t),math.sin(t))
    yield b


def sections(v):
    path = list(path_mm(v))
    for a,b in zip(path,path[1:]):
        yield (a.real,a.imag,b.real,b.imag)


def records(board=A4):
    # JLC Pro appends revisions. Empty bodies delete the previous record.
    current = {}
    active = False
    for line in board.read_text(encoding="utf-8-sig").splitlines():
        if not line:
            continue
        header, body = line.split("||", 1)
        body = body.removesuffix("|")
        h = json.loads(header)
        if h["type"] == "DOCHEAD":
            active = json.loads(body)["docType"] == "PCB"
        elif active:
            key = h["type"], h.get("id")
            if body:
                current[key] = json.loads(body)
            else:
                current.pop(key, None)
    for (kind, uid), value in current.items():
        yield kind, uid, value


class BoardTests(unittest.TestCase):
    def test_adm7170_limits(self):
        # ADM7170 Table 1, only within the specified headroom/load range.
        from fractions import Fraction
        self.assertEqual([3300000 * (1 + Fraction(k, 80)) for k in (-1, 1)],
                         [3258750, 3341250])

    def test_a4_model_bindings(self):
        required = {"C5595958":["42052506442c4335a4520307c53f71d9","98.425,78.74,0,0,0,0,0,0,0"],"C55079546":["812d39a44f444693974195bfaab1f09e","196.85,114.173,0,0,0,0,0,0,0"],"C2674501":["20a47645f8fd4816a1fc8bd1ab7e68b6","141.7323,259.8425,0,0,0,0,0,0,0"]}
        for path in (A4, A4.parents[1] / "sch/Schematic1/P1.esch2"):
            devices = {}
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if not line or "||" not in line:
                    continue
                header, body = line.split("||", 1)
                if json.loads(header)["type"] == "META" and body != "|":
                    attrs = json.loads(body.removesuffix("|")).get("attributes", {})
                    if attrs.get("Order code") == "C3172691":
                        self.assertTrue(attrs["3D Model"].startswith("993d7ef7b2814e1b98902f9dc313c0b5"))
                        self.assertEqual(attrs["3D Model Title"], "CONN-SMD_20449-001E")
                        devices[attrs["Order code"]] = attrs
                    elif attrs.get("Supplier Part"):
                        devices[attrs["Supplier Part"]] = attrs
            with (A4.parents[2] / "A4-bom.csv").open(encoding="utf8") as f:
                for row in csv.DictReader(f):
                    part = row["lcsc"]
                    d = devices[part]
                    self.assertEqual(d["Manufacturer Part"], row["mpn"], row["ref"])
                    self.assertTrue(d.get("3D Model Title"), row["ref"])
                    self.assertTrue(d.get("3D Model"), row["ref"])
                    if part in required:
                        self.assertEqual([d["3D Model"], d["3D Model Transform"]], required[part])

    def test_a4_schematic(self):
        self.check_sheet(A4, "A4", 30)

    def test_a4_audit_matches_saved_copper(self):
        folder = A4.parents[2] / "A4-review"
        with (folder / "A4-net-audit.csv").open(encoding="utf8") as f:
            audit = list(csv.DictReader(f))
        drc = json.loads((folder / "A4-drc.json").read_text("utf8"))
        self.assertEqual(drc["pcb_sha256"], hashlib.sha256(A4.read_bytes()).hexdigest())
        self.assertEqual(drc["items"], [])
        sheet = A4.parents[1] / "sch/Schematic1/P1.esch2"
        self.assertEqual(drc["schematic_sha256"], hashlib.sha256(sheet.read_bytes()).hexdigest())
        self.assertEqual(drc["erc_items"], [])
        with (folder.parent / "A4-pins.csv").open(encoding="utf8") as f:
            nets = {p["net"] for p in csv.DictReader(f)} - {"-"}
        self.assertCountEqual([r["net"] for r in audit], nets)
        board = list(records(A4))
        self.assertEqual(drc["lines"], sum(k == "LINE" for k, _, v in board))
        self.assertEqual(drc["arcs"], sum(k == "ARC" for k, _, v in board))
        self.assertEqual(drc["components"], sum(k == "COMPONENT" for k, _, v in board))
        # getAll() includes package vias. PCB1 stores those in PAD_NET.
        embedded = [v["padNet"] for k, uid, v in board if k == "PAD_NET"
                    and re.fullmatch(r"e\d+", json.loads(uid)[2])]
        self.assertEqual(embedded, [])
        self.assertEqual(drc["vias"], len(embedded) + sum(k == "VIA" for k, _, v in board))
        with (folder / "A4-crossings.csv").open(encoding="utf8") as f:
            crossings = list(csv.DictReader(f))
        segments = {}
        for k, _, v in board:
            if k in ("LINE", "ARC"):
                segments.setdefault((v["layerId"], v["netName"]), []).extend(sections(v))
        # A saved or re-exported board must still have one complete pad-to-pad
        # path, with no branch, orphan loop, layer change or clock via.
        for clock, name, expected in [
                (drc["clock_export"], "CLK_25", (1.26+21.044j, 37.70-5.00j)),
                (drc["clock_mcu"], "HSE_25", (6.25+21.467j, 11+11.125j))]:
            self.assertEqual((clock["net"], clock["layer"], clock["vias"]), (name, "L1", 0))
            self.assertFalse(any(k == "VIA" and v["netName"] == name for k, _, v in board))
            adj = defaultdict(list)
            length = 0
            for k, _, v in board:
                if k not in ("LINE", "ARC") or v["netName"] != name:
                    continue
                self.assertEqual(v["layerId"], 1)
                a, b = endpoints(v)
                h = math.radians(v.get("angle", 0))/2
                length += abs(a-b)*(h/math.sin(h) if h else 1)
                adj[a].append(b)
                adj[b].append(a)
            self.assertAlmostEqual(clock["length_mm"], length, places=4)
            tips = [q for q in adj if len(adj[q]) == 1]
            self.assertEqual(len(tips), 2)
            self.assertTrue(all(len(x) <= 2 for x in adj.values()))
            for q in expected:
                self.assertLess(min(abs(t-q) for t in tips), .00001)
            seen, stack = set(), [tips[0]]
            while stack:
                a = stack.pop()
                seen.add(a)
                stack.extend(b for b in adj[a] if b not in seen)
            self.assertEqual(seen, set(adj))
        self.assertEqual({v["layerId"] for k, _, v in board
                          if k in ("LINE","ARC") and v["netName"]=="SYNC_IO"}, {1,2})
        self.assertEqual(sum(k=="VIA" and v["netName"]=="SYNC_IO" for k,_,v in board), 2)
        for point in crossings:
            x, y = float(point["x_mm"]), float(point["y_mm"])
            for layer, key in [(1, "top_net"), (2, "bottom_net")]:
                self.assertTrue(any(
                    min(a,c)-.001 <= x <= max(a,c)+.001 and min(b,d)-.001 <= y <= max(b,d)+.001
                    and abs((x-a)*(d-b)-(y-b)*(c-a)) <= .001*(abs(d-b)+abs(c-a))
                    for a,b,c,d in segments[layer, point[key]]), point)
        for r in audit:
            n = r["net"]
            self.assertEqual(r["bench"], "UNMEASURED")
            tracks = [v for k, _, v in board if k in ("LINE","ARC") and v["netName"] == n]
            self.assertEqual(sum("angle" in v for v in tracks), int(r["arcs"]), n)
            for layer, key in [(1, "top_segments"), (2, "bottom_segments"), (16, "power_segments"), (15, "l2_segments")]:
                self.assertEqual(sum(t["layerId"] == layer for t in tracks), int(r[key]), n)
            if tracks:
                self.assertAlmostEqual(min(t["width"] for t in tracks)*.0254,
                                       float(r["min_width_mm"]), delta=.000051, msg=n)
            self.assertEqual(embedded.count(n) + sum(
                k == "VIA" and v["netName"] == n for k, _, v in board),
                             int(r["vias"]), n)
            self.assertEqual(sum(i["group"] == "Connection Error" and i["rule"] == n
                                 for i in drc["items"]), int(r["connection_errors"]), n)

    def test_a4_mounts_and_bends(self):
        board = list(records())
        for kind, radius in [("FILL",1.2), ("REGION",2.6)]:
            hits = []
            for k,_,v in board:
                if k != kind or v["layerId"] != 12 or v["path"][0][0] != "CIRCLE":
                    continue
                x,y,r = (round(t*.0254,5) for t in v["path"][0][1:])
                if (x,y) in MOUNTS:
                    self.assertEqual(r,radius)
                    self.assertTrue(v["locked"])
                    if kind == "REGION":
                        self.assertEqual(set(v["prohibitType"]), {"COPPER","PLANE"})
                    hits.append((x,y))
            self.assertCountEqual(hits,MOUNTS)
        terminals = defaultdict(list)
        probe = json.loads((A4.parents[2]/"A4-review/A4-probe.json").read_bytes())
        for row in probe["pins"]["rows"]:
            terminals[1,row[6]].append(complex(row[2],row[3])*.0254)
        joins = defaultdict(list)
        traces = defaultdict(list)
        rf = {"RF_IN","RF_AMP","RF_BPF","RF_MIX","IF_OUT","IF_PORT"}
        straight = []
        for k,_,v in board:
            if k == "VIA":
                for z in ((1,15) if v["ruleName"]=="L1-L2" else (1,2,15,16)):
                    terminals[z,v["netName"]].append(complex(v["centerX"],v["centerY"])*.0254)
            if k not in ("LINE","ARC"):
                continue
            z,n = v["layerId"],v["netName"]
            a,b = endpoints(v)
            self.assertGreater(abs(b-a),.001)
            half = math.radians(v.get("angle",0))/2
            if k == "ARC":
                self.assertTrue(0 < abs(half) < math.pi/2)
                self.assertGreater(abs(b-a)/abs(math.sin(half)),v["width"]*.0254)
            else:
                traces[z,n].append((a,b))
            if n in rf:
                self.assertEqual(k,"LINE")
                self.assertIn(z,(1,15))
                self.assertAlmostEqual(v["width"]*.0254,.168,places=5)
                self.assertAlmostEqual((a.real if n.startswith("RF") else a.imag),
                                       31.25 if n.startswith("RF") else 23.251,places=4)
                self.assertLess(min(abs((b-a).real),abs((b-a).imag)),.00001)
                straight.append(n)
            direction = math.atan2((b-a).imag,(b-a).real)
            for p,t in ((a,direction-half),(b,direction+half+math.pi)):
                joins[z,n,round(p.real,4),round(p.imag,4)].append((k,t))
        self.assertCountEqual(straight,[*rf,"RF_IN","IF_PORT"])
        for (z,n,x,y),ends in joins.items():
            p = complex(x,y)
            if any(k=="ARC" for k,_ in ends):
                self.assertCountEqual([k for k,_ in ends],["LINE","ARC"],(n,p))
            elif len(ends)>2 or (len(ends)==1 and any(abs(p-u)<.078 for u in terminals[z,n])):
                continue
            elif any(0.0001 < ((p-a)/(b-a)).real < .9999 and
                     abs(((p-a)/(b-a)).imag)*abs(b-a)<.00001 for a,b in traces[z,n]
                     if min(abs(p-a),abs(p-b))>.0001):
                continue  # actual T junction on a longer straight trace
            elif len(ends)==1:
                # Ground spokes can end directly in a pour or large exposed pad.
                self.assertEqual(n,"GND",(n,z,p))
                continue
            error = math.remainder(ends[0][1]-ends[1][1]-math.pi,math.tau)
            self.assertLess(abs(math.degrees(error)),.1,(n,p))

    def test_a4_board(self):
        self.check_placement(A4, "A4", 483)
        rows = list(records(A4))
        outlines = [v for k, _, v in rows if k == "POLY" and v["layerId"] == 11]
        self.assertEqual(len(outlines), 1)
        self.assertTrue(outlines[0]["locked"])
        self.assertEqual([round(z*.0254, 3) for z in outlines[0]["path"] if z != "L"],
                         [-15, -10, -15, 45, 50, 45, 50, -10, -15, -10])
        self.assertEqual({v["layerId"] for k, _, v in rows if k == "LINE"}, {1, 2, 15, 16})
        self.assertEqual({v["layerId"] for k, _, v in rows if k == "COMPONENT"}, {1})
        labels = [v for k, _, v in rows if k == "ATTR" and v["key"] == "Designator"]
        self.assertEqual(len(labels), 126)
        self.assertTrue(all(v["valueVisible"] and v["layerId"] == 3 for v in labels))
        self.assertEqual({v["fontSize"] for v in labels}, {40})
        # Screening envelopes in mm for the current 40 mil stroke font.
        # The independent exported Gerber inspection remains necessary.
        boxes = []
        for label in labels:
            name = label["value"]
            x, y = label["x"]*.0254, label["y"]*.0254
            w, h = len(name)*.34, .405
            if label["angle"] == 90:
                w, h = h, w
            for other, u, v, dx, dy in boxes:
                self.assertTrue(abs(x-u) >= w+dx+.05 or abs(y-v) >= h+dy+.05,
                                (name, other))
            boxes.append((name, x, y, w, h))
        self.assertTrue(all(v["origin"] == "CENTER_MIDDLE" and v["angle"] in (0, 90)
                            for v in labels))
        for v in labels + [v for k, _, v in rows if k == "STRING"]:
            self.assertGreaterEqual(v["fontSize"], 40)
            self.assertGreaterEqual(v["strokeWidth"]*.0254, .14999)
        self.assertCountEqual([v["layerId"] for k, _, v in rows
                               if k == "FILL" and len(v["path"]) == 19], [3, 4])
        for k, _, v in rows:
            if k != "FILL" or v["layerId"] not in (3,4):
                continue
            coords = [x*.0254 for path in v["path"] for x in path if x != "L"]
            x,y = coords[::2],coords[1::2]
            self.assertAlmostEqual((max(x)-min(x))/(max(y)-min(y)),6.086,delta=.005)
            if v["layerId"] == 3:
                # Move the title and logo together by +6.40 mm for the upper left mount.
                self.assertAlmostEqual(max(x)-min(x), 14.6655, delta=.001)
                self.assertAlmostEqual((min(x)+max(x))/2, 12.20, delta=.001)
                self.assertAlmostEqual((min(y)+max(y))/2, 42.90, delta=.001)
            else:
                self.assertAlmostEqual(max(x),43,delta=.001)
                self.assertAlmostEqual(max(x)-min(x),16.5,delta=.001)
                self.assertAlmostEqual((max(y)+min(y))/2,35.75,delta=.001)
        back = " ".join(v["text"] for k, _, v in rows if k == "STRING" and v["layerId"] == 4)
        for s in ("65x55", "10700-12700", "1850-2100", "1975", "8850-10600", "25 MHz", "5V"):
            self.assertIn(s, back)
        self.assertIn("240 MHz", back)
        self.assertIn("NO 3V3", back)
        grid = [v for k, _, v in rows if k == "POLY" and v["layerId"] == 4]
        self.assertEqual(len(grid), 29)
        self.assertTrue(all(v["width"] * .0254 >= .14999 for v in grid))
        # The 53 mm table ends at x=40.3, within the rear artwork area.
        cells = {(round(v["x"]*.0254, 3), round(v["y"]*.0254, 3)): v["text"]
                 for k, _, v in rows if k == "STRING" and v["layerId"] == 4}
        with (A4.parents[2] / "A4-pins.csv").open(encoding="utf8") as f:
            pinout = {int(p["pin"]): p["net"] for p in csv.DictReader(f) if p["ref"] == "J4"}
        names = {"-": "NC", "EXT_CS": "CS", "EXT_SCK": "SCK", "EXT_SDI": "SDI", "SDO_EXT": "SDO",
                 "EXT_ON": "ON", "EXT_MUTE": "MUTE", "EXT_SEL": "EXT SEL",
                 "GPIO1_EXT": "GPIO1", "GPIO2_EXT": "GPIO2", "GPIO3_EXT": "GPIO3",
                 "CLK_25": "25 MHz"}
        for pin in range(1, 25):
            col, row = divmod(pin - 1, 6)
            y = round(8.625 - row * 1.95, 3)
            self.assertEqual(cells[round(40.3 - 1.75*53/55 - col*13.25, 3), y], f"{pin:02}")
            name = pinout[pin]
            self.assertEqual(cells[round(40.3 - 8.625*53/55 - col*13.25, 3), y], names.get(name, name.replace("_", " ")))
        self.assertNotIn("50x45", back)

    def test_a4_ldo_taps(self):
        # Coordinates in mm from the reviewed JLC Pro layout, before any panel transforms.
        board = list(records(A4))
        lines = [v for k, _, v in board if k == "LINE"]

        # Recover the pre-fillet intersection of the two tangents for each SENSE path.
        corners = {}
        for k,_,v in board:
            if k=="ARC":
                a,b=endpoints(v)
                q=(a+b)/2 - .5j*(b-a)*math.tan(math.radians(v["angle"])/2)
                for p in (a,b):
                    corners[v["netName"],v["layerId"],round(p.real,4),round(p.imag,4)]=q

        def point(v, end):
            p=endpoints(v)[end=="end"]
            q=corners.get((v["netName"],v["layerId"],round(p.real,4),round(p.imag,4)),p)
            return round(q.real,3),round(q.imag,3)

        def path(net, layer, width, points):
            copper = {(point(v, "start"), point(v, "end")) for v in lines
                      if v["netName"] == net and v["layerId"] == layer
                      and round(v["width"]*.0254, 3) == width}
            for a, b in zip(points, points[1:]):
                self.assertIn((a, b), copper, net)

        # UG-1644 Fig 10 fixed SENSE connections, copper in place of 0 ohm links.
        path("V3_VCO", 1, .26, [(20.7,39.3),(20.9,39.1),(20.9,36.8),(20.4,36.8)])
        path("V3_VCO", 1, .26, [(20.9,36.8),(21.4,36.8)])
        path("V3_RX", 1, .26, [(41,16.4),(40.9,16.3),(40.9,12.7),(41.4,12.7),(41.9,12.7)])
        path("V3_CP", 1, .26, [(18,17.6),(16.2,17.6),(15.8,18),(15.8,18.5),(15.8,19)])
        path("V3_VCO", 16, .30, [(25.8, 26.1), (24.88, 25.18), (24.88, 22.48),
                                  (23.2, 20.8), (23.2, 19.8), (24.1, 18.9), (25.1, 18.9),
                                  (25.8, 18.2), (25.8, 16.45), (26.5, 15.75),
                                  (34.95, 15.75), (35.4, 16.2)])

    def test_a4_rf_reference(self):
        rows = list(records(A4))
        critical = {"RF_IN", "RF_AMP", "RF_BPF", "RF_MIX", "IF_OUT", "IF_PORT", "REF_IN",
                    "DECL_REF", "DECL_SDM", "VTUNE", "VG_VCO", "CP_OUT", "XO_OUT"}
        lines = [v for k, _, v in rows if k in ("LINE","ARC")]
        top = [v for v in lines if v["netName"] in critical]
        self.assertEqual({v["netName"] for v in top}, critical)
        self.assertTrue(all(v["layerId"] == 1 or
                            (v["netName"] in {"RF_IN","IF_PORT"} and v["layerId"]==15) for v in top))
        self.assertCountEqual([(v["netName"],v["ruleName"]) for k,_,v in rows
                               if k=="VIA" and v["netName"] in critical],
                              [("RF_IN","L1-L2"),("IF_PORT","L1-L2")]*2)
        # Centreline audit only. Copper edge, return loss and fields require separate review.
        def parts(tracks):
            for t in tracks:
                for a,b,c,d in sections(t):
                    yield (a,b),(c,d),t["netName"]

        def side(a, b, c):
            return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

        lower = list(parts(v for v in lines if v["layerId"]==2 and v["netName"]!="GND"))
        for v in top:
            spans = list(parts([v]))
            xs = [p[0] for a,b,_ in spans for p in [a,b]]
            ys = [p[1] for a,b,_ in spans for p in [a,b]]
            x0,x1,y0,y1 = min(xs),max(xs),min(ys),max(ys)
            near = [(c,d,n) for c,d,n in lower if min(c[0],d[0])<=x1 and max(c[0],d[0])>=x0
                    and min(c[1],d[1])<=y1 and max(c[1],d[1])>=y0]
            for a,b,upper in spans:
                for c,d,net in near:
                    if any(max(a[i], b[i]) < min(c[i], d[i]) or
                           max(c[i], d[i]) < min(a[i], b[i]) for i in (0, 1)):
                        continue
                    self.assertTrue(side(a, b, c)*side(a, b, d) > 0 or
                                    side(c, d, a)*side(c, d, b) > 0,
                                    (upper, net))

    def test_a4_interfaces(self):
        folder = A4.parents[2]
        with (folder / "A4-pins.csv").open(encoding="utf8") as f:
            nets = {(r["ref"], r["pin"]): r["net"] for r in csv.DictReader(f)}
        with (folder / "A4-bom.csv").open(encoding="utf8") as f:
            bom = list(csv.DictReader(f))
        self.assertEqual(len(bom), 126)
        parts = {r["ref"]: r for r in bom}
        self.assertEqual(parts["U5"]["mpn"], "74LVC2G125DP,125")
        self.assertEqual(parts["U5"]["lcsc"], "C513290")
        self.assertFalse({"U6", "C43"} & parts.keys())
        self.assertIn({"ref": "U1", "mpn": "ADL8107ACPZN-R7", "lcsc": "C3190100",
                       "part_name_en": "IC - Ku-band low-noise amplifier"}, bom)
        classes = {"Q":"MOSFET", "C":"Capacitor", "R":"Resistor", "L":"Inductor", "D":"ESD protection array",
                   "FL":"Bandpass filter", "S":"Pushbutton", "G":"Oscillator",
                   "Y":"Quartz crystal", "U":"IC"}
        jacks = {"J1":"MHF 7S receptacle","J2":"MHF 7S receptacle","J3":"USB Type-C receptacle","J4":"FPC receptacle"}
        self.assertEqual(len({r["ref"] for r in bom}),126)
        library = {}
        for line in A4.read_text("utf-8-sig").splitlines():
            if "||" not in line:
                continue
            header, body = line.split("||",1)
            if json.loads(header)["type"] == "META" and body.removesuffix("|"):
                props = json.loads(body.removesuffix("|")).get("attributes",{})
                if props.get("Order code") == "C3172691":
                    self.assertFalse(props.get("Supplier Part"))
                    self.assertIn("Top SMT I-PEX MHF 7S", props["Assembly"])
                    self.assertEqual(props["Manufacturer Part"], "20981-001E-02")
                    library[props["Order code"]] = props
                elif props.get("Supplier Part"):
                    library[props["Supplier Part"]] = props
        for ref in ("J1", "J2"):
            self.assertEqual((parts[ref]["mpn"], parts[ref]["lcsc"]), ("20981-001E-02", "C3172691"))
        for r in bom:
            ref = r["ref"]
            self.assertRegex(ref, r"^(FL|[CRLDJSGYUQ])[1-9][0-9]*$")
            kind = ref.rstrip("0123456789")
            category, detail = r["part_name_en"].split(" - ",1)
            self.assertEqual(category, jacks[ref] if kind == "J" else classes[kind],ref)
            self.assertTrue(detail and detail.isascii(),ref)
            props = library[r["lcsc"]]
            self.assertEqual(props["Manufacturer Part"],r["mpn"],ref)
            if kind in ("C","R","L","G","Y"):
                if ref in {"C32","C33","C35","C36","C52","C94","C95"}:
                    # JLC C2980800 lacks Value. Samsung CL21A106KAYNNN, see A4-review.
                    self.assertEqual((r["lcsc"], r["mpn"], detail),
                                     ("C2980800", "CL21A106KAYNNNE", "10 uF"))
                    self.assertIn(props.get("Value"), (None, "", "10uF", "10.0uF"))
                    continue
                value = props["Value"].replace("Ω","Ohm")
                self.assertIn(value,detail.replace(" ",""),ref)
        for ref, mpn in {"G1":"ASTX-H11-25.000MHZ-T", "U7":"STM32U585CIU6",
                         "S1":"TS-1088-TZ25HBM", "S2":"TS-1088-TZ25HBM"}.items():
            self.assertEqual(next(r["mpn"] for r in bom if r["ref"] == ref),mpn)
        self.assertEqual((nets["S1","1"],nets["S2","1"]),("BOOT","RUN"))
        self.assertEqual({r["ref"] for r in bom}, {d for d, _ in nets})
        for r in bom:
            self.assertTrue(r["mpn"])
            self.assertRegex(r["lcsc"], r"^C\d+$")
        source = (folder.parents[2] / "firmware/src/a4.rs").read_text("utf8")
        gpio = re.findall(r'"([A-Z0-9_]+)"', source.split("pub const GPIO")[1].split("];")[0])
        pins = [int(i) for i in re.findall(r"\d+", source.split("pub const PACKAGE_PINS")[1]
                                           .split("= [")[1].split("];")[0])]
        self.assertEqual(gpio, [nets["U7", str(i)] for i in pins])
        self.assertEqual(parts["U7"]["lcsc"], "C5271026")
        self.assertFalse(set("U8 Y2 R22 R23 R24 R25 R41 C50 C51 C61 C62 C63 C64".split()) & parts.keys())
        for ref, order in {
            "U7": "D3V3 CLK_OE_N - - HSE_25 - RUN GND D3V3 - - - CC_OUT2 MUXOUT SYNC_IO - - - - - - VCAP GND D3V3 MCU_IO1 MCU_IO3 CC_OUT1 - MCU_IO2 - - USB_N USB_P SWDIO GND D3V3 SWCLK MCU_CS MCU_SCK MCU_SDO MCU_SDI MCU_MUTE MCU_ON BOOT EXT_SEL RF_REQ GND D3V3 GND",
            "C52": "D3V3 GND", "C53": "VCAP GND", "C54": "D3V3 GND",
            "C55": "D3V3 GND", "C60": "RUN GND", "S1": "BOOT D3V3",
            "R26": "BOOT GND", "R27": "RUN D3V3", "S2": "RUN GND",
        }.items():
            self.assertEqual([nets[ref, str(i)] for i in range(1, len(order.split())+1)], order.split())
        for ref, expected in {
            "U1": "LNA_BIAS GND RF_IN GND GND RF_AMP GND V5_LNA GND",
            "R1": "V5_LNA LNA_BIAS",
            "R2": "V5 V5_LNA",
            "FL1": "RF_AMP RF_BPF GND",
            "U15": "CC_OK RF_REQ RXON GND ON_REQ RF_EN RF_EN D3V3",
            "U5": "GND XO_OUT CLK_BUF GND XO_OUT CLK_DRV CLK_OE_N V3_CLK",
            "U19": "- CLK_DRV GND FPC_DRV D3V3", "C99": "D3V3 GND", "R21": "FPC_DRV CLK_25", "R63": "CLK_DRV HSE_25",
            "C44": "V3_CLK GND",
            "U14": "CC1 CC2 GND VB_DET - - CC_OUT1 CC_OUT2 - GND GND D3V3",
            "U12": "VBUS GND RF_EN RAMP V5 V5",
            "U9": "VBUS GND VBUS - D3V3",
            "J4": "GND EXT_CS SWCLK EXT_SCK GND EXT_SDI SDO_EXT SWDIO EXT_ON EXT_MUTE "
                  "MUXOUT EXT_SEL GPIO1_EXT GPIO2_EXT GPIO3_EXT AGPIO GND CLK_25 GND "
                  "SYNC_IO - - - GND - -",
        }.items():
            for i, name in enumerate(expected.split(), 1):
                self.assertEqual(nets[ref, str(i)], name, (ref, i))

    def check_sheet(self, board, revision, nc_count):
        project = board.parents[1]
        profile = json.loads((project / (project.name + ".eprj3")).read_text("utf8"))["profile"]
        pages = list((project / "sch").rglob("*.esch2"))
        self.assertEqual([p.name for p in pages], ["P1.esch2"])
        self.assertEqual(len(profile["sheets"]), 1)
        symbols, components, labels, pins, refs, nc, lines = {}, {}, {}, {}, {}, set(), []
        doc = None
        current = {}
        for line in pages[0].read_text("utf-8-sig").splitlines():
            if not line:
                continue
            header, body = line.split("||", 1)
            body = body.removesuffix("|")
            h = json.loads(header)
            kind, uid = h["type"], h.get("id")
            if kind == "DOCHEAD":
                doc = json.loads(body)["docType"]
                document = json.loads(body)["uuid"]
                if doc == "SCH_PAGE":
                    self.assertIn(json.loads(body)["uuid"], profile["sheets"])
                continue
            if doc not in ("SYMBOL", "SCH_PAGE"):
                continue
            if body:
                current[document, doc, kind, uid] = json.loads(body)
            else:
                current.pop((document, doc, kind, uid), None)
        for (_, doc, kind, uid), v in current.items():
            if doc == "SYMBOL":
                if kind == "PIN":
                    pins[v["partId"], uid] = v
                if kind == "ATTR" and v["key"] == "Pin Number":
                    symbols[v["partId"], v["parentId"]] = str(v["value"])
            elif kind == "COMPONENT":
                components[uid] = v
            elif kind == "ATTR":
                if v["key"] == "Designator":
                    refs[v["parentId"]] = v["value"]
                elif v["key"] == "NET":
                    labels[v["parentId"]] = v["value"]
                elif v["key"] == "NO_CONNECT" and v["value"] == "yes":
                    nc.add(v["parentId"])
            elif kind == "LINE":
                lines.append(v)
        titles = [v["value"] for (_, doc, kind, _), v in current.items()
                  if doc == "SCH_PAGE" and kind == "TEXT"]
        self.assertTrue(any("FOUR COPPER LAYERS" in title for title in titles))
        self.assertIn("02  G1  25 MHz TCXO / U5 CLOCK BUFFER", titles)
        self.assertFalse(any("双层" in title for title in titles))
        endpoints, adjacent, locations = {}, {}, {}
        for segment in lines:
            a = segment["startX"], segment["startY"]
            b = segment["endX"], segment["endY"]
            self.assertTrue((a[0] == b[0]) ^ (a[1] == b[1]), segment)
            adjacent.setdefault(a, set()).add(b)
            adjacent.setdefault(b, set()).add(a)
            for end in ("start", "end"):
                point = segment[end + "X"], segment[end + "Y"]
                endpoints.setdefault(point, set()).add(labels[segment["lineGroup"]])
        with (project.parent / f"{revision}-pins.csv").open(encoding="utf8") as f:
            expected = {(r["ref"], r["pin"]): r["net"] for r in csv.DictReader(f)}
        seen = set()
        for uid, ref in refs.items():
            c = components[uid]
            self.assertFalse(c["isMirror"], ref)
            horizontal = ref in {"C32","C33","C35","C36","C94","C95"}
            self.assertEqual(c["rotation"], 270 if horizontal else 0, ref)
            for (part, pin_id), number in symbols.items():
                if part != c["partId"]:
                    continue
                pin = pins[part, pin_id]
                key = ref, number
                dx, dy = pin["x"], pin["y"]
                if horizontal:
                    dx, dy = dy, -dx
                point = (c["x"] + dx, c["y"] + dy)
                locations[f"{ref}.{number}"] = point
                name = expected[key]
                self.assertEqual(endpoints.get(point, set()), set() if name == "-" else {name}, key)
                self.assertEqual(uid + "-" + pin_id in nc, name == "-", key)
                seen.add(key)
        self.assertEqual(seen, set(expected))
        self.assertEqual(len(nc), nc_count)
        # Require drawn paths even when identical labels would pass ERC.
        for pair in ("J1.1 U1.3", "U1.6 FL1.1", "FL1.2 C1.1", "C1.2 U2.33",
                     "U2.25 C2.1", "C2.2 J2.1", "G1.3 U5.2", "U5.3 R11.1",
                     "U5.2 U5.5", "U5.6 U19.2", "U5.6 R63.1", "U19.4 R21.1", "U5.7 R39.1",
                     "R11.2 C3.1", "C3.2 U2.6", "R7.1 U2.8", "R9.1 U2.1",
                     "U15.7 U15.6", "U9.1 U12.1", "U12.4 C48.1",
                     "U3.3 C33.1", "U4.3 C36.1", "U27.3 C95.1",
                     "U3.4 C34.1", "U4.4 C37.1", "U27.4 C98.1"):
            a, b = (locations[p] for p in pair.split())
            reached, pending = {a}, [a]
            while pending:
                for other in adjacent[pending.pop()] - reached:
                    reached.add(other)
                    pending.append(other)
            self.assertIn(b, reached, pair)

    def check_placement(self, board, revision, count):
        rows = list(records(board))
        refs = {v["parentId"]: v["value"] for k, _, v in rows
                if k == "ATTR" and v["key"] == "Designator"}
        actual = {}
        for k, uid, v in rows:
            if k == "PAD_NET":
                _, part, pin, _ = json.loads(uid)
                actual[refs[part], pin] = v["padNet"] or "-"
        with (board.parents[2] / f"{revision}-pins.csv").open(encoding="utf8") as f:
            pins = list(csv.DictReader(f))
        self.assertEqual(len(pins), count)
        self.assertEqual(actual, {(r["ref"], r["pin"]): r["net"] for r in pins})
        with (board.parents[2] / f"{revision}-bom.csv").open(encoding="utf8") as f:
            purchase = {r["ref"]: r for r in csv.DictReader(f)}
        with (board.parents[2] / f"{revision}-placement.csv").open(encoding="utf8") as f:
            placement = {r["ref"]: r for r in csv.DictReader(f)}
        self.assertEqual(set(placement), set(refs.values()))
        for k, uid, v in rows:
            if k == "COMPONENT":
                p = placement[refs[uid]]
                for key, column in (("Manufacturer Part", "mpn"), ("Supplier Part", "lcsc")):
                    if key in v["attrs"]:
                        self.assertEqual(v["attrs"][key], purchase[refs[uid]][column], refs[uid])
                self.assertEqual(p["library_part"], json.loads(v["attrs"]["DeviceName"])["name"])
                self.assertEqual(int(p["rotation_deg"]), v["angle"])
                for axis in ("x", "y"):
                    self.assertAlmostEqual(float(p[axis + "_mm"]), v[axis] * .0254, delta=.00051)

    def test_a4_only_project(self):
        folder = A4.parents[2]
        self.assertEqual(list(folder.rglob("*.eprj3")), [A4.parents[1] / "SpaceLibre-LNB-RF-A4.eprj3"])
        self.assertEqual(list(folder.rglob("*.epcb2")), [A4])

    def test_a4_inner_layers(self):
        rows = list(records())
        self.assertEqual({v["layerId"] for k, _, v in rows if k == "LAYER"
                          and v["layerType"] in {"TOP", "BOTTOM", "SIGNAL"}
                          and v["use"]}, {1, 2, 15, 16})
        self.assertEqual([v["netName"] for k, _, v in rows
                          if k == "POUR" and v["layerId"] == 15], ["GND"])
        inner=[(k,v["netName"],*(round(x,4) for p in endpoints(v) for x in (p.real,p.imag)))
               for k,_,v in rows if k in ("LINE","ARC") and v["layerId"]==15]
        self.assertCountEqual(inner,[("LINE","RF_IN",31.25,40.64,31.25,39.49),
                                     ("LINE","IF_PORT",44.05,23.251,42.9,23.251)])
        rule,=[v for k,i,v in rows if k=="RULE" and "BLIND" in i]
        self.assertEqual(rule["ruleContext"]["blinds"]["content"],
                         [dict(name="L1-L2",staLayerId=1,endLayerId=15,viaSizeRule="HDI100")])
        power = {"V3_VCO", "V3_CP", "V3_CLK", "V3_RX", "V5",
                 "V5_LNA", "VBUS", "D3V3"}
        self.assertEqual({v["netName"] for k, _, v in rows
                          if k in ("LINE","ARC") and v["layerId"] == 16}, power)
        for net in ("VCAP", "USB_N", "USB_P"):
            self.assertEqual({v["layerId"] for k, _, v in rows
                              if k in ("LINE","ARC") and v["netName"] == net}, {1})
            self.assertFalse(any(k == "VIA" and v["netName"] == net for k, _, v in rows))
        self.assertFalse(any(k in ("LINE","ARC") and v["layerId"] == 2 and v["netName"] in power
                             for k, _, v in rows))

    def test_a4_drills_clear_component_pads(self):
        # Conservative pad envelopes, including the five custom polygon lands.
        library = {}
        pads = None
        for line in A4.read_text("utf-8-sig").splitlines():
            if "||" not in line:
                continue
            header, body = line.split("||", 1)
            h = json.loads(header)
            if h["type"] == "DOCHEAD":
                doc = json.loads(body.removesuffix("|"))
                pads = library.setdefault(doc["uuid"], {}) if doc["docType"] == "FOOTPRINT" else None
            elif h["type"] == "PAD" and pads is not None:
                if body.removesuffix("|"):
                    pads[h["id"]] = json.loads(body.removesuffix("|"))
                else:
                    pads.pop(h["id"], None)
        rows = list(records())
        attrs = {(v["parentId"], v["key"]): v["value"] for k, _, v in rows if k == "ATTR"}
        vias = [v for k, _, v in rows if k == "VIA"]
        checked = thermal = 0
        filled = []
        for k, uid, part in rows:
            if k != "COMPONENT":
                continue
            ref = attrs[uid, "Designator"]
            for pad in library[attrs[uid, "Footprint"]].values():
                checked += 1
                x, y = pad["centerX"], pad["centerY"]
                shape = pad["defaultPad"]
                if shape["padType"] == "POLYGON":
                    xy = [p for p in shape["path"] if p != "L"]
                    # Polygon pad origins can be offset for pick-and-place.
                    x=(max(xy[::2])+min(xy[::2]))/2
                    y=(max(xy[1::2])+min(xy[1::2]))/2
                    w = max(abs(u-x) for u in xy[::2])
                    h = max(abs(v-y) for v in xy[1::2])
                else:
                    w, h = shape["width"]/2, shape["height"]/2
                    self.assertEqual(pad["padAngle"] % 90, 0)
                    if pad["padAngle"] % 180:
                        w, h = h, w
                self.assertEqual(part["angle"] % 90, 0)
                for _ in range(int(part["angle"] % 360 / 90)):
                    x, y, w, h = -y, x, h, w
                for via in vias:
                    dx = max(0, abs(part["x"] + x - via["centerX"]) - w)
                    dy = max(0, abs(part["y"] + y - via["centerY"]) - h)
                    if dx*dx + dy*dy <= (via["holeDiameter"]/2)**2:
                        if ref in ("J1","J2") and via["ruleName"]=="L1-L2":
                            # Ground quadrant bounding boxes include the void. The CAM
                            # test compares actual ring / signal contours independently.
                            if pad["num"]=="1":
                                for axis,half in (("X",w),("Y",h)):
                                    center = part[axis.lower()] + (x if axis=="X" else y)
                                    self.assertLess(abs(center-via["center"+axis])+via["holeDiameter"]/2,half)
                                filled.append(ref)
                            continue
                        self.assertEqual((ref, pad["num"], via["netName"]), ("U2", "41", "GND"))
                        thermal += 1
        self.assertCountEqual(filled,["J1","J2"])
        self.assertEqual(checked, 483)
        self.assertIn(thermal, range(9, 17))

    def test_a4_rf_lands(self):
        thermal = 0
        blind, ground = [], []
        for k, _, v in records():
            if k != "VIA":
                continue
            x, y = v["centerX"]*.0254, v["centerY"]*.0254
            if abs(x-30) < 2.3 and abs(y-23.5) < 2.3:
                self.assertEqual(v["netName"], "GND")
                thermal += 1
            if v["ruleName"]=="L1-L2":
                blind.append((round(x,4),round(y,4),v["netName"]))
                self.assertAlmostEqual(v["holeDiameter"]*.0254,.10,places=5)
                self.assertAlmostEqual(v["viaDiameter"]*.0254,.26,places=5)
                continue
            if v["netName"]=="GND":
                ground.append(complex(x,y))
            for cx, cy, w,h in ((31.25,41.04,1.1,1.05),(44.45,23.251,1.05,1.1)):
                self.assertGreater(math.hypot(max(0,abs(x-cx)-w),max(0,abs(y-cy)-h)),
                                   v["viaDiameter"]*.0127+.05)
        self.assertCountEqual(blind,[(31.25,40.64,"RF_IN"),(31.25,39.49,"RF_IN"),
                                     (44.05,23.251,"IF_PORT"),(42.9,23.251,"IF_PORT")])
        for x,y in [(31.25,39.49),(42.9,23.251)]:
            self.assertGreaterEqual(sum(abs(complex(x,y)-p)<.85 for p in ground),2)
        self.assertIn(thermal, range(9, 17))

    def test_a4_reference_and_launch(self):
        with (A4.parents[2] / "A4-bom.csv").open(encoding="utf8") as f:
            parts = {r["ref"]: r["mpn"] for r in csv.DictReader(f)}
        self.assertEqual(parts["C48"], "0402B472K500NT")
        self.assertEqual(parts["U19"], "74LVC1G34GW,125")
        self.assertFalse(set("L1 C81 U10 U11 U13 U20 U21 U22 U23 U24 U25 U26 Q1 Q2".split()) & parts.keys())
        rows = list(records(A4))
        phys = {json.loads(i)[1]: v for k,i,v in rows if k == "LAYER_PHYS"}
        for layer, mm in [(361,.0994), (362,1.265), (363,.0994), (15,.0152), (16,.0152)]:
            self.assertAlmostEqual(phys[layer]["thickness"]*.0254, mm, places=5)
        for layer in (361,363):
            self.assertEqual(phys[layer]["material"], "3313")
        self.assertFalse(any(k=="FILL" and v["netName"] in {"RF_IN","IF_PORT"} for k,_,v in rows))
        probe = json.loads((A4.parents[2]/'A4-review/A4-probe.json').read_text('utf8'))
        pins = {row[1]:row for row in probe['pins']['rows']}
        for jack, cx, cy, net in [('J1',31.25,41.04,'RF_IN'), ('J2',44.45,23.251,'IF_PORT')]:
            sectors=set()
            for i in range(1,6):
                row = pins[f'{jack}_{i}']
                self.assertEqual(row[4:7],['T','SMD',net if i==1 else 'GND'])
                x,y=round(row[2]*.0254-cx,3),round(row[3]*.0254-cy,3)
                w,h=round(row[9]*.0254,3),round(row[10]*.0254,3)
                self.assertEqual(row[8],'P')
                if jack=='J2':
                    x,y,w,h=-y,x,h,w
                if i==1:
                    self.assertEqual((x,y,w,h),(0,-.41,.26,.42))
                else:
                    sectors.add((x,y))
            self.assertEqual(sectors,{(x,y) for x in (-.925,.925) for y in (-.45,.45)})
        self.assertEqual(sum(k=="POLY" and v["layerId"]==5 for k,_,v in rows),4)

    def test_adi_power(self):
        folder = A4.parents[2]
        with (folder / "A4-pins.csv").open(encoding="utf8") as f:
            pins = {(r["ref"], r["pin"]): r["net"] for r in csv.DictReader(f)}
        with (folder / "A4-bom.csv").open(encoding="utf8") as f:
            parts = {r["ref"]: r["mpn"] for r in csv.DictReader(f)}
        for ref, rail, first in [("U3","VCO",32), ("U4","RX",35), ("U27","CP",94)]:
            self.assertEqual(parts[ref], "ADM7170ACPZ-3.3-R7")
            out, ss = "V3_"+rail, "SS_"+rail
            self.assertEqual([pins[ref,str(i)] for i in range(9)],
                             ["GND",out,out,out,ss,"V5","GND","V5","V5"])
            for number, net in [(first,"V5"),(first+1,out),(98 if first==94 else first+2,ss)]:
                cap = f"C{number}"
                self.assertEqual(parts[cap], "0402CG101J500NT" if net==ss else "CL21A106KAYNNNE")
                self.assertEqual((pins[cap,"1"],pins[cap,"2"]),(net,"GND"))
        self.assertEqual([pins["J4",str(i)] for i in range(20,24)], ["SYNC_IO","-","-","-"])
        self.assertFalse(any(n.startswith(("PG_", "OV_", "ADC_", "MON_", "DUMP_", "TRIP_"))
                             for n in pins.values()))

    def test_a4_reference_clock(self):
        pcb = A4.parents[2]
        factory = pcb.parent / "fabrication/A4"

        def rows(path):
            with path.open(encoding="utf8", newline="") as f:
                return list(csv.DictReader(f))

        clock = [r for r in rows(factory / "A4-BOM.csv")
                 if r["Comment"] == "ASTX-H11-25.000MHZ-T" or "G1" in r["Designator"].split(",")]
        self.assertEqual(len(clock), 1)
        self.assertEqual([clock[0][k] for k in ("Designator", "Comment", "LCSC Part #", "Quantity")],
                         ["G1", "ASTX-H11-25.000MHZ-T", "C7217716", "1"])
        location = [r for r in rows(factory / "A4-CPL.csv") if r["Designator"] == "G1"]
        self.assertEqual(len(location), 1)
        pos = location[0]
        self.assertEqual((pos["Layer"], int(pos["Rotation"])), ("T", 0))
        self.assertEqual([float(pos["Mid "+a].removesuffix("mm")) for a in "XY"], [6.5, 26.5])

        pins = {(r["ref"], r["pin"]): r["net"] for r in rows(pcb / "A4-pins.csv")}
        # U5 pin 7 controls output 3 (internal), pin 1 controls output 6 (FPC).
        for ref, order in {
            "R40": "D3V3 V3_CLK", "C41": "V3_CLK GND",
            "G1": "V3_CLK GND XO_OUT V3_CLK",
            "U5": "GND XO_OUT CLK_BUF GND XO_OUT CLK_DRV CLK_OE_N V3_CLK",
            "R11": "CLK_BUF REF_AC", "R12": "REF_AC GND", "C3": "REF_AC REF_IN",
            "R39": "CLK_OE_N V3_CLK", "U19": "- CLK_DRV GND FPC_DRV D3V3", "C99": "D3V3 GND", "R21": "FPC_DRV CLK_25", "R63": "CLK_DRV HSE_25",
        }.items():
            for pin, name in enumerate(order.split(), 1):
                self.assertEqual(pins[ref, str(pin)], name, (ref, pin))
        for key, name in {("U4", "1"): "V3_RX", ("U2", "6"): "REF_IN",
                          ("U7", "2"): "CLK_OE_N", ("U7", "5"): "HSE_25",
                          ("U7", "6"): "-", ("U7", "15"): "SYNC_IO", ("J4", "18"): "CLK_25"}.items():
            self.assertEqual(pins[key], name, key)

    def test_a4_legend_alignment(self):
        pcb = A4.parents[2]
        board = list(records())
        labels = {v["value"]: v for k, _, v in board
                  if k == "ATTR" and v["key"] == "Designator"}
        with (pcb / "A4-placement.csv").open(encoding="utf8") as f:
            parts = {r["ref"]: r for r in csv.DictReader(f)}
        self.assertEqual(labels.keys(), parts.keys())
        strings = [v for k, _, v in board if k == "STRING"]
        captions = {"G1": "25 MHz", "J1": "RF IN", "J2": "IF OUT", "J3": "USB-C 5V",
                    "J4": "FPC 1-24", "S1": "BOOT", "S2": "RUN"}
        for ref, title in captions.items():
            with self.subTest(ref=ref):
                lines = [v for v in strings if v["layerId"] == 3 and v["text"] == title]
                self.assertEqual(len(lines), 1)
                line, tag = lines[0], labels[ref]
                self.assertEqual((line["angle"], tag["angle"]), (0, 0))
                self.assertAlmostEqual(line["y"], tag["y"], places=3)
                self.assertLess(abs(line["x"]-tag["x"])*.0254, 4.3)
        g1 = labels["G1"]
        self.assertAlmostEqual(g1["y"]*.0254, float(parts["G1"]["y_mm"]), places=4)
        self.assertAlmostEqual(float(parts["G1"]["x_mm"])-g1["x"]*.0254, 3.15, places=4)
        freq = next(v for v in strings if v["layerId"] == 3 and v["text"] == "25 MHz")
        self.assertAlmostEqual((g1["x"]-freq["x"])*.0254, 3.07, places=4)
        # The lower J4 pin table repeats AGPIO. Inspect the upper parameter table here.
        back = {" ".join(v["text"].split()): v for v in strings
                if v["layerId"] == 4 and 12.47 < v["y"]*.0254 < 32.58}
        for title, value in {"G1 REF": "25 MHz TCXO", "IF CENTER": "1975 MHz",
                             "J1 RF 50R": "10700-12700 MHz", "J2 IF 50R": "1850-2100 MHz",
                             "J3 USB-C": "5V ONLY", "J4 FPC": "24P 0.5 mm",
                             "LO LOW": "8850-10600 MHz", "TEST BW": "240 MHz",
                             "CHANNELS": "8 x 250 MHz", "ATT": "0-31 dB",
                             "PIN 18": "CLK OUT HI-Z", "AGPIO": "NO 3V3"}.items():
            self.assertEqual(back[title]["y"], back[value]["y"])
            self.assertGreater(back[title]["x"], back[value]["x"])
        review = json.loads((pcb / "A4-review/A4-drc.json").read_text("utf8"))
        for path, digest in review["drawing_sha256"].items():
            self.assertEqual(hashlib.sha256((pcb / path).read_bytes()).hexdigest(), digest, path)

    def test_a4_pcba(self):
        from zipfile import ZipFile
        pcb = A4.parents[2]
        folder = pcb.parent / "fabrication/A4"

        def rows(file):
            with file.open(encoding="utf8") as f:
                return list(csv.DictReader(f))

        required = {r["ref"]: (r["mpn"], r["lcsc"]) for r in rows(pcb / "A4-bom.csv")}
        order = {}
        for r in rows(folder / "A4-BOM.csv"):
            parts = r["Designator"].split(",")
            self.assertEqual(len(parts), int(r["Quantity"]))
            self.assertRegex(r["LCSC Part #"], "^C[0-9]+$")
            for d in parts:
                self.assertNotIn(d, order)
                order[d] = r["Comment"], r["LCSC Part #"]
        self.assertEqual(required, order)
        cpl = rows(folder / "A4-CPL.csv")
        self.assertEqual(len(cpl), len(order))
        self.assertEqual(set(order), {r["Designator"] for r in cpl})
        placement = {r["ref"]: r for r in rows(pcb / "A4-placement.csv")}
        for r in cpl:
            name = r["Designator"]
            p = placement[name]
            self.assertEqual(r["Layer"], "T")
            self.assertEqual(int(r["Rotation"]), int(p["rotation_deg"]) % 360, name)
            # JLCEDA Mid is halfway between extreme pad centres, not the footprint origin.
            for axis in "XY":
                self.assertAlmostEqual(float(r["Mid "+axis].removesuffix("mm")),
                                       float(p[axis.lower()+"_mm"]), delta=.00051, msg=name)
        with ZipFile(folder / "A4-Gerber.zip") as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 13)
            self.assertEqual({Path(file).suffix for file in z.namelist()},
                             {".GTL",".G1",".G2",".GBL",".GTO",".GBO",".GTS",".GBS",".GKO",".GTP",".DRL"})
            blind=z.read("Drill_PTH_Top_to_Inner1.DRL").decode().splitlines()
            self.assertEqual([l for l in blind if l.startswith("T")],["T01C0.10000","T01"])
            self.assertCountEqual([tuple(map(float,l[1:].split("Y"))) for l in blind if l.startswith("X")],
                                  [(31.25,40.64),(31.25,39.49),(44.05,23.251),(42.9,23.251)])
            for kind, count in [("PTH",474),("NPTH",6)]:
                drill = z.read("Drill_"+kind+"_Through.DRL").decode().splitlines()
                self.assertEqual(sum(line.startswith("X") for line in drill), count)
                if kind=="NPTH":
                    sizes, holes = {}, []
                    for line in drill:
                        if m := re.fullmatch(r'(T\d+)C([\d.]+)',line):
                            sizes[m[1]]=float(m[2])
                        elif line in sizes:
                            diameter=sizes[line]
                        elif line.startswith("X"):
                            x,y=map(float,line[1:].split("Y"))
                            holes.append((x,y,diameter))
                    self.assertCountEqual(holes,[(x,y,2.4) for x,y in MOUNTS]+
                                          [(7.40008,-4.79439,.6),(13.19992,-4.79439,.6)])
                if kind=="PTH":
                    diameters, holes = {}, {}
                    for line in drill:
                        if m := re.fullmatch(r'(T\d+)C([\d.]+)',line):
                            diameters[m[1]]=float(m[2])
                        elif line in diameters:
                            diameter=diameters[line]
                        elif line.startswith("X") and "G85" not in line and diameter>=1:
                            x,y=map(float,line[1:].split("Y"))
                            holes[x,y]=diameter
                    self.assertFalse(holes)
                    self.assertEqual(set(diameters.values()),{.3,.302,.8})
                self.assertEqual(sum("G85" in line for line in drill), 4 if kind=="PTH" else 0)
        checked = json.loads((pcb / "A4-review/A4-drc.json").read_text("utf8"))
        for name, sha in checked["factory_files"].items():
            self.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), sha, name)
        package = {key: folder / key for key in ("A4-BOM.csv","A4-CPL.csv","A4-Gerber.zip","README.md")}
        package.update({"A4-front.png": pcb / "A4-review/front.png",
                        "A4-back.png": pcb / "A4-review/back.png",
                        "A4-pins.csv": pcb / "A4-pins.csv", "A4-schematic.pdf": pcb / "A4.pdf"})
        with ZipFile(folder.parent / "A4-PCBA.zip") as z:
            self.assertCountEqual(z.namelist(), package.keys())
            for file, source in package.items():
                self.assertEqual(hashlib.sha256(z.read(file)).digest(),
                                 hashlib.sha256(source.read_bytes()).digest(), file)
