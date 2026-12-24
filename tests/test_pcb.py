"""Read the saved JLC Pro PCB section, excluding embedded library drawings."""
import csv
import json
import re
from pathlib import Path
import unittest

BOARD = (Path(__file__).resolve().parents[1] /
         "hardware/lnb-v1/pcb/SpaceLibre-LNB-RF-A0/pcb/PCB1.epcb2")


A1L = Path(str(BOARD).replace("RF-A0", "RF-A1L"))


A2 = Path(str(BOARD).replace("RF-A0", "RF-A2"))
A3 = Path(str(BOARD).replace("RF-A0", "RF-A3"))
A4 = Path(str(BOARD).replace("RF-A0", "RF-A4"))


def records(board=BOARD):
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
    def test_a4_schematic(self):
        self.check_sheet(A4, "A4", 23)

    def test_a4_audit_matches_saved_copper(self):
        folder = A4.parents[2] / "A4-review"
        with (folder / "A4-net-audit.csv").open(encoding="utf8") as f:
            audit = list(csv.DictReader(f))
        drc = json.loads((folder / "A4-drc.json").read_text("utf8"))
        if drc["items"]:
            self.assertEqual(drc["status"], "BLOCKED")
        with (folder.parent / "A4-pins.csv").open(encoding="utf8") as f:
            nets = {p["net"] for p in csv.DictReader(f)} - {"-"}
        self.assertCountEqual([r["net"] for r in audit], nets)
        board = list(records(A4))
        # getAll() includes package vias. PCB1 stores those in PAD_NET.
        embedded = [v["padNet"] for k, uid, v in board if k == "PAD_NET"
                    and re.fullmatch(r"e\d+", json.loads(uid)[2])]
        self.assertEqual(embedded, ["GND"] * 9)
        with (folder / "A4-crossings.csv").open(encoding="utf8") as f:
            crossings = list(csv.DictReader(f))
        segments = {}
        for k, _, v in board:
            if k == "LINE":
                segments.setdefault((v["layerId"], v["netName"]), []).append(
                    tuple(v[p]*.0254 for p in ("startX", "startY", "endX", "endY")))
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
            tracks = [v for k, _, v in board if k == "LINE" and v["netName"] == n]
            for layer, key in [(1, "top_segments"), (2, "bottom_segments")]:
                self.assertEqual(sum(t["layerId"] == layer for t in tracks), int(r[key]), n)
            if tracks:
                self.assertAlmostEqual(min(t["width"] for t in tracks)*.0254,
                                       float(r["min_width_mm"]), delta=.000051, msg=n)
            self.assertEqual(embedded.count(n) + sum(
                k == "VIA" and v["netName"] == n for k, _, v in board),
                             int(r["vias"]), n)
            self.assertEqual(sum(i["group"] == "Connection Error" and i["rule"] == n
                                 for i in drc["items"]), int(r["connection_errors"]), n)

    def test_a4_board(self):
        self.check_placement(A4, "A4", 605)
        rows = list(records(A4))
        outlines = [v for k, _, v in rows if k == "POLY" and v["layerId"] == 11]
        self.assertEqual(len(outlines), 1)
        self.assertTrue(outlines[0]["locked"])
        self.assertEqual([round(z*.0254, 3) for z in outlines[0]["path"] if z != "L"],
                         [-15, -10, -15, 45, 50, 45, 50, -10, -15, -10])
        self.assertEqual({v["layerId"] for k, _, v in rows if k == "LINE"}, {1, 2})
        self.assertEqual({v["layerId"] for k, _, v in rows if k == "COMPONENT"}, {1})
        labels = [v for k, _, v in rows if k == "ATTR" and v["key"] == "Designator"]
        self.assertEqual(len(labels), 172)
        self.assertTrue(all(v["valueVisible"] and v["layerId"] == 3 for v in labels))
        for v in labels + [v for k, _, v in rows if k == "STRING"]:
            self.assertGreaterEqual(v["fontSize"], 40)
            self.assertGreaterEqual(v["strokeWidth"]*.0254, .14999)
        self.assertCountEqual([v["layerId"] for k, _, v in rows
                               if k == "FILL" and len(v["path"]) == 19], [3, 4])
        back = " ".join(v["text"] for k, _, v in rows if k == "STRING" and v["layerId"] == 4)
        for s in ("65x55", "10700-12700", "1850-2100", "1975", "8850-10600", "25 MHz", "5V"):
            self.assertIn(s, back)
        self.assertNotIn("50x45", back)

    def test_a4_rf_reference(self):
        rows = list(records(A4))
        critical = {"RF_IN", "RF_AMP", "RF_BPF", "RF_MIX", "IF_OUT", "IF_PORT", "REF_IN"}
        lines = [v for k, _, v in rows if k == "LINE"]
        top = [v for v in lines if v["netName"] in critical]
        self.assertEqual({v["netName"] for v in top}, critical)
        self.assertTrue(all(v["layerId"] == 1 for v in top))
        self.assertFalse(any(v["netName"] in critical for k, _, v in rows if k == "VIA"))
        # Centreline audit only. Copper edge, return loss and fields require separate review.
        def xy(v, end):
            return (v[end + "X"], v[end + "Y"])

        def side(a, b, c):
            return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

        for upper in top:
            a, b = xy(upper, "start"), xy(upper, "end")
            for lower in lines:
                if lower["layerId"] != 2 or lower["netName"] == "GND":
                    continue
                c, d = xy(lower, "start"), xy(lower, "end")
                if any(max(a[i], b[i]) < min(c[i], d[i]) or
                       max(c[i], d[i]) < min(a[i], b[i]) for i in (0, 1)):
                    continue
                self.assertTrue(side(a, b, c)*side(a, b, d) > 0 or
                                side(c, d, a)*side(c, d, b) > 0,
                                (upper["netName"], lower["netName"]))

    def test_a4_interfaces(self):
        folder = A4.parents[2]
        with (folder / "A4-pins.csv").open(encoding="utf8") as f:
            nets = {(r["ref"], r["pin"]): r["net"] for r in csv.DictReader(f)}
        with (folder / "A4-bom.csv").open(encoding="utf8") as f:
            bom = list(csv.DictReader(f))
        self.assertEqual(len(bom), 172)
        self.assertIn({"ref": "U1", "mpn": "ADL8107ACPZN-R7", "lcsc": "C3190100"}, bom)
        self.assertEqual({r["ref"] for r in bom}, {d for d, _ in nets})
        for r in bom:
            self.assertTrue(r["mpn"])
            self.assertRegex(r["lcsc"], r"^C\d+$")
        source = (folder.parents[2] / "firmware/src/a4.rs").read_text("utf8")
        gpio = re.findall(r'"([A-Z0-9_]+)"', source.split("pub const GPIO")[1].split("];")[0])
        self.assertEqual(gpio, [nets["U7", str(i)] for i in (*range(2, 10), *range(11, 19), 27, 28, 29)])
        for ref, expected in {
            "U1": "LNA_BIAS GND RF_IN GND GND RF_AMP GND V5_LNA GND",
            "R1": "V5_LNA LNA_BIAS",
            "R2": "V5 V5_LNA",
            "FL1": "RF_AMP RF_BPF GND",
            "U15": "CC_OK RF_REQ RXON GND ON_REQ WIN_OK RF_EN D3V3",
            "U14": "CC1 CC2 GND VB_DET - - CC_OUT1 CC_OUT2 - GND GND D3V3",
            "U19": "SYS5 GND RF_EN OC_N ILIM LIM5",
            "U12": "LIM5 GND RF_EN RAMP V5 V5",
            "U10": "WIN_OK GND UV_PLL OV_PLL D3V3 WIN_OK",
            "U11": "WIN_OK GND UV_RX OV_RX D3V3 WIN_OK",
            "J4": "GND EXT_CS SWCLK EXT_SCK GND EXT_SDI SDO_EXT SWDIO EXT_ON EXT_MUTE "
                  "MUXOUT EXT_SEL GPIO1_EXT GPIO2_EXT GPIO3_EXT AGPIO GND CLK_25 GND "
                  "PG_PLL PG_RX MON_PLL MON_RX GND - -",
        }.items():
            for i, name in enumerate(expected.split(), 1):
                self.assertEqual(nets[ref, str(i)], name, (ref, i))

    def test_a4_review_source(self):
        folder = A3.parents[2] / "A4-review"
        rows = list(records(A3))
        lines = [v for k, _, v in rows if k == "LINE"]
        vias = [v for k, _, v in rows if k == "VIA"]
        with (folder / "A3-net-audit.csv").open(encoding="utf8") as f:
            nets = list(csv.DictReader(f))
        self.assertEqual((len(nets), len(lines), len(vias)), (44, 739, 112))
        self.assertEqual({r["net"] for r in nets}, {v["netName"] for v in lines})
        with (folder / "A3-crossings.csv").open(encoding="utf8") as f:
            points = list(csv.DictReader(f))
        self.assertEqual(len(points), 82)
        for row in nets:
            net = row["net"]
            wires = [v for v in lines if v["netName"] == net]
            self.assertEqual(row["bench"], "UNMEASURED")
            for layer, key in [(1, "top_segments"), (2, "bottom_segments")]:
                self.assertEqual(sum(v["layerId"] == layer for v in wires), int(row[key]), net)
            self.assertEqual(sum(v["netName"] == net for v in vias), int(row["vias"]), net)
            self.assertAlmostEqual(min(v["width"] for v in wires)*.0254,
                                   float(row["min_width_mm"]), delta=.000051)
            self.assertEqual(sum(net in (p["top_net"], p["bottom_net"]) for p in points),
                             int(row["crossings"]), net)
        for p in points:
            x, y = float(p["x_mm"]), float(p["y_mm"])
            for layer, key in [(1, "top_net"), (2, "bottom_net")]:
                def on_segment(v):
                    a, b, c, d = (v[k]*.0254 for k in ("startX", "startY", "endX", "endY"))
                    return (min(a,c)-.001 <= x <= max(a,c)+.001 and
                            min(b,d)-.001 <= y <= max(b,d)+.001 and
                            abs((x-a)*(d-b)-(y-b)*(c-a)) <= .001*(abs(d-b)+abs(c-a)))
                self.assertTrue(any(on_segment(v) for v in lines
                                    if v["layerId"] == layer and v["netName"] == p[key]), p)

    def test_design_and_placement(self):
        pcb = BOARD.parents[2]
        design = (pcb.parent / "design.md").read_text("utf8")
        readme = (pcb / "README.md").read_text("utf8")
        for text in (design, readme):
            self.assertEqual(text.count("主板 PCB1 | 100.00 × 100.00 mm | 六层铜 | 板框已锁定"), 1)
            self.assertNotRegex(text, r"60\s*[xX×*]\s*45|C_RF|3V3_(RX|PLL)")
        rows = list(records())
        refs = {v["parentId"]: v["value"] for k, _, v in rows
                if k == "ATTR" and v["key"] == "Designator"}
        parts = {refs[i]: v for k, i, v in rows if k == "COMPONENT"}
        documented = re.findall(r"^\|([JUC]\d+|FL1)\|([\d.]+)\|([\d.]+)\|(\d+)\|([^|]+)\|([^|]+)\|$", design, re.M)
        self.assertCountEqual([r[0] for r in documented],
                              "J1 U1 FL1 C1 U2 C2 J2 J3 C3 U3 U4 J4 J5".split())
        nets = {}
        for kind, uid, obj in rows:
            if kind == "PAD_NET":
                _, part, pin, _ = json.loads(uid)
                nets[f"{refs[part]}.{pin}"] = obj["padNet"]
        for ref, x, y, angle, model, note in documented:
            part = parts[ref]
            self.assertEqual(part["layerId"], 1, ref)
            self.assertEqual(part["angle"], int(angle), ref)
            self.assertEqual(json.loads(part["attrs"]["DeviceName"])["name"], model, ref)
            for axis, expected in zip("xy", (x, y)):
                self.assertAlmostEqual(part[axis] * .0254, float(expected), delta=.0001, msg=ref)
            if ref in ("J4", "J5"):
                pins = [nets[f"{ref}.{n}"] for n in range(1, 3 if ref == "J4" else 9)]
                self.assertEqual(note.split("依次为 ")[-1], "、".join(pins))

        # Only A0 top-side, orthogonal components. Measure pad centres, never copper length.
        by_ref = {refs[v["parentId"]]: v["value"] for k, _, v in rows
                  if k == "ATTR" and v["key"] == "Footprint"}
        footprints = set(by_ref.values())
        pads = {}
        doc = None
        for line in BOARD.read_text(encoding="utf-8-sig").splitlines():
            if not line:
                continue
            header, body = line.removesuffix("|").split("||", 1)
            kind = json.loads(header)["type"]
            if kind == "DOCHEAD":
                doc = json.loads(body)["uuid"]
            elif kind == "PAD" and doc in footprints:
                pad = json.loads(body)
                pads[doc, pad["num"]] = pad

        def centre(endpoint):
            ref, pin = endpoint.split(".")
            part = parts[ref]
            pad = pads[by_ref[ref], pin]
            x, y = pad["centerX"], pad["centerY"]
            self.assertEqual(part["angle"] % 90, 0)
            for _ in range(part["angle"] // 90):
                x, y = -y, x
            return {"X": (x + part["x"]) * .0254, "Y": (y + part["y"]) * .0254}

        spans = re.findall(r"^\|([A-Z]+\d+\.\d+)\|([A-Z]+\d+\.\d+)\|([XY])\|([\d.]+)\|(\w+)\|$", design, re.M)
        self.assertCountEqual([s[-1] for s in spans],
                              "RF_IN RF_AMP RF_BPF RF_MIX IF_OUT IF_PORT REF_IN".split())
        for start, end, axis, distance, net in spans:
            self.assertEqual((nets[start], nets[end]), (net, net))
            a, b = centre(start), centre(end)
            self.assertEqual(f"{abs(a[axis] - b[axis]):.2f}", distance, net)
            other = "Y" if axis == "X" else "X"
            self.assertAlmostEqual(a[other], b[other], delta=.002, msg=net)

    def test_compact_study_pad_envelopes(self):
        # Paper study only. No board modification, copper routing or courtyard DRC.
        rows = list(records())
        refs = {v["parentId"]: v["value"] for k, _, v in rows
                if k == "ATTR" and v["key"] == "Designator"}
        fps = {v["parentId"]: v["value"] for k, _, v in rows
               if k == "ATTR" and v["key"] == "Footprint"}
        pads = {}
        doc = None
        for line in BOARD.read_text(encoding="utf-8-sig").splitlines():
            if not line:
                continue
            h, b = line.removesuffix("|").split("||", 1)
            kind = json.loads(h)["type"]
            if kind == "DOCHEAD":
                doc = json.loads(b)["uuid"]
            elif kind == "PAD":
                pads.setdefault(doc, []).append(json.loads(b))
        fixed = {"J3": (10, 41.5), "J4": (6, 4), "J5": (25, 4), "R8": (36, 14)}
        pll = {"U3", "R3", "C32", "C33", "C34"}
        rx = {"U4", "R4", "C35", "C36", "C37"}
        boxes = []
        for kind, uid, v in rows:
            if kind != "COMPONENT":
                continue
            ref = refs[uid]
            dx, dy = (-50, -39) if ref in pll else (-45, -41) if ref in rx else (-50, -55)
            x, y = fixed.get(ref, (v["x"] * .0254 + dx, v["y"] * .0254 + dy))
            for pad in pads[fps[uid]]:
                shape = pad["defaultPad"]
                px, py = pad["centerX"], pad["centerY"]
                if shape["padType"] == "POLYGON":
                    self.assertEqual((ref, pad["num"]), ("FL1", "3"))
                    # Conservative square around the entire local polygon, in mil.
                    self.assertEqual(shape["path"][2], "L")
                    radius = max(abs(z) for z in shape["path"] if z != "L")
                    shape = {"width": 2 * radius, "height": 2 * radius}
                    px, py = 0, 0
                for _ in range(v["angle"] // 90):
                    px, py = -py, px
                cx, cy = x + px * .0254, y + py * .0254
                w, h = shape["width"] * .0127, shape["height"] * .0127
                if (v["angle"] + pad["padAngle"]) % 180:
                    w, h = h, w
                self.assertGreaterEqual(min(cx-w, cy-h, 50-cx-w, 45-cy-h), .4, ref)
                for other, ox, oy, ow, oh in boxes:
                    if other != ref:
                        self.assertGreaterEqual(max(abs(cx-ox)-w-ow, abs(cy-oy)-h-oh), .15,
                                                (ref, other))
                boxes.append((ref, cx, cy, w, h))
        self.assertEqual(len(boxes), 204)

    def test_a1l_connectors(self):
        rows = list(records(A1L))
        outlines = [v for k, _, v in rows if k == "POLY" and v["layerId"] == 11]
        self.assertEqual(len(outlines), 1)
        self.assertTrue(outlines[0]["locked"])
        self.assertEqual([round(z * .0254, 4) for z in outlines[0]["path"] if z != "L"],
                         [0, 0, 0, 45, 50, 45, 50, 0, 0, 0])
        self.assertEqual({v["layerId"] for k, _, v in rows if k == "LAYER"
                          and v["use"] and v["layerType"] in ("TOP", "BOTTOM", "SIGNAL", "PLANE")},
                         {1, 2, 15, 16})
        attrs = {(v["parentId"], v["key"]): v["value"] for k, _, v in rows if k == "ATTR"}
        parts = {attrs[i, "Designator"]: (i, v) for k, i, v in rows if k == "COMPONENT"}
        self.assertEqual(len(parts), 68)
        self.assertNotIn("J3", parts)
        marks = [v for k, _, v in rows if k == "FILL" and v["layerId"] == 3]
        self.assertEqual(len(marks), 1)
        self.assertEqual(len(marks[0]["path"]), 19)
        for contour in marks[0]["path"]:
            coords = [n * .0254 for n in contour if n != "L"]
            self.assertTrue(all(1 < x < 24 for x in coords[0::2]))
            self.assertTrue(all(34 < y < 43 for y in coords[1::2]))
        for ref, model in {"J1": "142-0701-801", "J2": "142-0701-801",
                           "Y1": "ASTX-H11-25.000MHZ-T", "U5": "SN74LVC1G17DCKR"}.items():
            self.assertEqual(json.loads(parts[ref][1]["attrs"]["DeviceName"])["name"], model)
        pads = {}
        doc = None
        for line in A1L.read_text(encoding="utf-8-sig").splitlines():
            h, b = line.removesuffix("|").split("||", 1)
            kind = json.loads(h)["type"]
            if kind == "DOCHEAD":
                doc = json.loads(b)["uuid"]
            elif kind == "PAD" and b:
                pad = json.loads(b)
                pads.setdefault(doc, []).append(pad)
        for ref, n, x in (("J4", 2, 6), ("J5", 8, 24)):
            uid, part = parts[ref]
            self.assertEqual(json.loads(part["attrs"]["DeviceName"])["name"],
                             f"SM0{n}B-GHS-TB(LF)(SN)")
            self.assertEqual((part["layerId"], part["angle"]), (1, 0))
            self.assertAlmostEqual(part["x"] * .0254, x, places=3)
            self.assertAlmostEqual(part["y"] * .0254, 3.8, places=3)
            contacts = pads[attrs[uid, "Footprint"]]
            self.assertCountEqual([int(p["num"]) for p in contacts], range(1, n + 3))
            for pad in contacts:
                pin = int(pad["num"])
                if pad["hole"] is not None:
                    self.assertEqual((pad["hole"]["width"], pad["hole"]["height"]), (0, 0))
                self.assertEqual(pad["layerId"], 1)
                if pin <= n:
                    self.assertAlmostEqual(pad["centerX"] * .0254, (2 * pin - n - 1) * .625, delta=.002)
                    self.assertGreater(pad["centerY"], 0)
                else:
                    self.assertLess(pad["centerY"], 0)

    def test_locked_100_mm_square(self):
        shapes = [v for k, _, v in records() if v.get("layerId") == 11
                  and k in ("POLY", "LINE", "ARC", "CIRCLE", "RECT")]
        self.assertEqual(len(shapes), 1)
        self.assertTrue(shapes[0]["locked"])
        path = shapes[0]["path"]
        self.assertEqual(path[2], "L")
        mm = [round(x * .0254, 4) for x in path if x != "L"]
        self.assertEqual(mm, [0, 0, 0, 100, 100, 100, 100, 0, 0, 0])
        copper = {v["layerId"] for k, _, v in records() if k == "LAYER"
                  and v["use"] and v["layerType"] in ("TOP", "BOTTOM", "SIGNAL", "PLANE")}
        self.assertEqual(copper, {1, 2, 15, 16, 17, 18})

    def test_a0_pad_assignments(self):
        self.check_nets(BOARD, 100, 100)

    def test_a2_two_layer_and_legend(self):
        rows = list(records(A2))
        self.assertEqual({v["layerId"] for k, _, v in rows if k == "LAYER"
                          and v["use"] and v["layerType"] in ("TOP", "BOTTOM", "SIGNAL", "PLANE")},
                         {1, 2})
        outlines = [v for k, _, v in rows if k == "POLY" and v["layerId"] == 11]
        self.assertEqual(len(outlines), 1)
        self.assertTrue(outlines[0]["locked"])
        self.assertEqual([round(t * .0254, 4) for t in outlines[0]["path"] if t != "L"],
                         [0, 0, 0, 45, 50, 45, 50, 0, 0, 0])
        self.assertIn((2, "GND"), [(v["layerId"], v["netName"]) for k, _, v in rows if k == "POUR"])
        self.assertFalse(any(k == "LINE" and v["layerId"] == 2 and v["netName"] != "GND"
                             for k, _, v in rows))
        marks = [v for k, _, v in rows if k == "FILL" and v["layerId"] == 3]
        self.assertEqual(len(marks), 1)
        self.assertEqual(len(marks[0]["path"]), 19)
        for contour in marks[0]["path"]:
            coords = [n * .0254 for n in contour if n != "L"]
            self.assertTrue(all(2 < x < 18 for x in coords[0::2]))
            self.assertTrue(all(36 < y < 43 for y in coords[1::2]))
        legends = {v["text"] for k, _, v in rows if k == "STRING" and v["layerId"] == 3}
        self.assertTrue({"RF IN", "IF OUT", "+5V  G", "1   CTRL    8"} <= legends)

    def test_a2_single_sheet_pin_endpoints(self):
        self.check_sheet(A2, "A2", 11)

    def test_a3_single_sheet_pin_endpoints(self):
        self.check_sheet(A3, "A3", 8)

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
        endpoints = {}
        for segment in lines:
            for end in ("start", "end"):
                point = segment[end + "X"], segment[end + "Y"]
                endpoints.setdefault(point, set()).add(labels[segment["lineGroup"]])
        with (project.parent / f"{revision}-pins.csv").open(encoding="utf8") as f:
            expected = {(r["ref"], r["pin"]): r["net"] for r in csv.DictReader(f)}
        seen = set()
        for uid, ref in refs.items():
            c = components[uid]
            self.assertFalse(c["isMirror"] or c["rotation"], ref)
            for (part, pin_id), number in symbols.items():
                if part != c["partId"]:
                    continue
                pin = pins[part, pin_id]
                key = ref, number
                point = (c["x"] + pin["x"], c["y"] + pin["y"])
                name = expected[key]
                self.assertEqual(endpoints.get(point, set()), set() if name == "-" else {name}, key)
                self.assertEqual(uid + "-" + pin_id in nc, name == "-", key)
                seen.add(key)
        self.assertEqual(seen, set(expected))
        self.assertEqual(len(nc), nc_count)

    def test_a2_netlist_and_placement(self):
        self.check_nets(A2, 50, 45)
        self.check_placement(A2, "A2", 222)

    def test_a3_netlist_and_placement(self):
        self.check_placement(A3, "A3", 260)

    def test_a3_silkscreen(self):
        rows = list(records(A3))
        labels = [v for k, _, v in rows if k == "ATTR" and v["key"] == "Designator"]
        self.assertEqual(len(labels), 78)
        self.assertTrue(all(v["valueVisible"] and v["layerId"] == 3 for v in labels))
        logos = [v for k, _, v in rows if k == "FILL" and len(v["path"]) == 19]
        self.assertCountEqual([v["layerId"] for v in logos], [3, 4])
        back = " ".join(v["text"] for k, _, v in rows if k == "STRING" and v["layerId"] == 4)
        self.assertNotRegex(back, r"\b(?:C|R|U|FL|Y)\d+\b")
        for token in ("10700-12700", "1850-2100", "1975", "8850-10600", "25 MHz", "+5V"):
            self.assertIn(token, back)

    def check_placement(self, board, revision, count):
        rows = list(records(board))
        refs = {v["parentId"]: v["value"] for k, _, v in rows
                if k == "ATTR" and v["key"] == "Designator"}
        actual = {}
        for k, uid, v in rows:
            if k == "PAD_NET":
                _, part, pin, _ = json.loads(uid)
                actual[refs[part], pin] = v["padNet"] or "-"
        if board == A4:
            # Nine package vias in the exposed pad, separate from U7.57.
            for i in range(184, 193):
                self.assertEqual(actual.pop(("U7", f"e{i}")), "GND")
        with (board.parents[2] / f"{revision}-pins.csv").open(encoding="utf8") as f:
            pins = list(csv.DictReader(f))
        self.assertEqual(len(pins), count)
        self.assertEqual(actual, {(r["ref"], r["pin"]): r["net"] for r in pins})
        with (board.parents[2] / f"{revision}-placement.csv").open(encoding="utf8") as f:
            placement = {r["ref"]: r for r in csv.DictReader(f)}
        self.assertEqual(set(placement), set(refs.values()))
        for k, uid, v in rows:
            if k == "COMPONENT":
                p = placement[refs[uid]]
                self.assertEqual(p["library_part"], json.loads(v["attrs"]["DeviceName"])["name"])
                self.assertEqual(int(p["rotation_deg"]), v["angle"])
                for axis in ("x", "y"):
                    self.assertAlmostEqual(float(p[axis + "_mm"]), v[axis] * .0254, delta=.00051)

    def test_a1l_pad_assignments(self):
        self.check_nets(A1L, 50, 45)

    def check_nets(self, board, width, height):
        expected = {
            "U1": "LNA_BIAS GND RF_IN GND GND RF_AMP GND V5_LNA GND",
            "FL1": "RF_AMP RF_BPF GND",
            "U2": "RX_MUTE DECL_SDM V3_RX V3_PLL V3_PLL REF_IN DECL_REF CS_N SDO SDI SCLK V3_PLL CP_OUT GND MUXOUT V3_PLL VG_VCO VTUNE - - - RXON GND GND IF_OUT GND V3_RX V3_RX V3_RX GND GND GND RF_MIX GND V3_RX GND V3_RX GND GND - GND",
            "U3": "V5 V5 V5 V5 - GND V5 SET_PLL GND V3_PLL V3_PLL V3_PLL GND",
            "U4": "V5 V5 V5 V5 - GND V5 SET_RX GND V3_RX V3_RX V3_RX GND",
            "J1": "RF_IN GND GND GND GND",
            "J2": "IF_PORT GND GND GND GND",
            "J3": "REF_PORT GND GND GND GND",
            "J4": "V5 GND",
            "J5": "GND CS_N SCLK SDI SDO_EXT RXON RX_MUTE MUXOUT",
            "C1": "RF_BPF RF_MIX",
            "C2": "IF_OUT IF_PORT",
            "C3": "REF_PORT REF_IN",
            "R1": "V5_LNA LNA_BIAS",
            "R2": "V5 V5_LNA",
            "R3": "SET_PLL GND",
            "R4": "SET_RX GND",
            "R5": "CP_OUT CP_RC",
            "R6": "CP_OUT VTUNE",
            "C4": "CP_OUT GND",
            "C5": "CP_RC GND",
            "C6": "VTUNE GND",
            "R7": "CS_N V3_RX",
            "R8": "RXON GND",
            "R9": "RX_MUTE V3_RX",
            "R10": "SDO SDO_EXT",
            "C7": "V3_RX GND",
            "C8": "V3_RX GND",
            "C9": "V3_PLL GND",
            "C10": "V3_PLL GND",
            "C11": "V3_PLL GND",
            "C12": "V3_PLL GND",
            "C13": "V3_PLL GND",
            "C14": "V3_PLL GND",
            "C15": "V3_PLL GND",
            "C16": "V3_PLL GND",
            "C17": "V3_RX GND",
            "C18": "V3_RX GND",
            "C19": "V3_RX GND",
            "C20": "V3_RX GND",
            "C21": "V3_RX GND",
            "C22": "V3_RX GND",
            "C23": "V3_RX GND",
            "C24": "V3_RX GND",
            "C25": "V3_RX GND",
            "C26": "V3_RX GND",
            "C27": "DECL_SDM GND",
            "C28": "DECL_SDM GND",
            "C29": "DECL_REF GND",
            "C30": "DECL_REF GND",
            "C31": "VG_VCO GND",
            "C32": "V5 GND",
            "C33": "V3_PLL GND",
            "C34": "SET_PLL GND",
            "C35": "V5 GND",
            "C36": "V3_RX GND",
            "C37": "SET_RX GND",
            "C38": "V5_LNA GND",
            "C39": "V5_LNA GND",
            "C40": "V5_LNA GND",
        }
        if board in (A1L, A2):
            del expected["J3"]
            expected.update({
                "C3": "REF_AC REF_IN",
                "Y1": "XO_EN GND XO_OUT V3_CLK",
                "U5": "- XO_OUT GND CLK_BUF V3_CLK",
                "R11": "CLK_BUF REF_AC",
                "R12": "REF_AC GND",
                "R13": "V3_RX V3_CLK",
                "C41": "V3_CLK GND",
                "C42": "V3_CLK GND",
                "C43": "V3_CLK GND",
                "R14": "V3_CLK XO_EN",
            })
        if board == A2:
            del expected["R13"], expected["R14"]
            expected.update({"Y1": "V3_RX GND XO_OUT V3_RX", "U5": "- XO_OUT GND CLK_BUF V3_RX",
                             **{f"C{i}": "V3_RX GND" for i in (41, 42, 43)}})
        rows = list(records(board))
        refs = {v["parentId"]: v["value"] for k, _, v in rows
                if k == "ATTR" and v["key"] == "Designator"}
        self.assertEqual(set(refs.values()), set(expected))
        self.assertEqual(len(refs), len(expected))
        actual = {}
        for kind, uid, obj in rows:
            if kind == "COMPONENT":
                self.assertIn(uid, refs)
                for axis, limit in (("x", width), ("y", height)):
                    self.assertTrue(0 < obj[axis] * .0254 < limit)
            if kind == "PAD_NET" and obj["padNet"]:
                _, part, pin, _ = json.loads(uid)
                actual[refs[part], int(pin)] = obj["padNet"]
        self.assertEqual(actual, {(ref, i): net for ref, pins in expected.items()
                                  for i, net in enumerate(pins.split(), 1) if net != "-"})
