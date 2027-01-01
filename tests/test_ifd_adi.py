"""Independent checks of the ADI schematic and PCB. Never claim a powered card."""
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / "hardware/ifd/adi"
PROJ = ROOT / "SpaceLibre-IFD-ADI"
REVIEW = ROOT / "review"


def rows(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read(path):
    return json.loads(path.read_bytes())


class AdiCapture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = list(read(REVIEW / "native.json")["components"].values())
        cls.parts = {c["props"]["Designator"]: c for c in raw}
        cls.nets = {(ref, n): p["net"] or "-" for ref, c in cls.parts.items()
                    for n, p in c["pinInfoMap"].items()}

    def test_export(self):
        diagram = " ".join(ET.parse(ROOT / "system.svg").getroot().itertext())
        for label in ("HMC7044B", "AD9699", "XCAU15P", "2950 MS/s", "2 × 7.375 Gb/s"):
            self.assertIn(label, diagram)
        hashes = read(REVIEW / "sha256.json")
        expected = {p.relative_to(ROOT).as_posix() for p in PROJ.rglob("*") if p.is_file()}
        expected.update("review/" + n for n in ("IFD-ADI.pdf", "native.json", "erc.json",
                                                "signal-map.csv", "bom.csv", "board.json",
                                                "contacts.csv", "pcb-drc.json", "PCB.svg", "junctions.csv"))
        self.assertEqual(set(hashes), expected)
        for name, digest in hashes.items():
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest, name)
        self.assertEqual(len(self.parts), 308)
        self.assertEqual(len(self.nets), 2093)
        refs, pads, pages = [], defaultdict(set), []
        for line in (PROJ / "sch/Schematic1/P1.esch2").read_text("utf8").splitlines():
            h, v = map(json.loads, line.removesuffix("|").split("||", 1))
            if h["type"] == "DOCHEAD":
                doc, uid = v["docType"], v["uuid"]
                if doc == "SCH_PAGE":
                    pages.append(uid)
            if doc == "FOOTPRINT" and h["type"] == "PAD":
                pads[uid].add(v["num"])
            if doc == "SCH_PAGE" and v.get("key") == "Designator":
                refs.append(v["value"])
        profile = read(PROJ / "SpaceLibre-IFD-ADI.eprj3")["profile"]
        self.assertEqual(list(profile["sheets"]), pages)
        self.assertEqual(len(pages), 1)
        self.assertEqual(len(profile["pcbs"]), 1)
        self.assertCountEqual(refs, list(self.parts))
        bom = rows("review/bom.csv")
        self.assertEqual(self.parts["J3"]["props"]["Add into BOM"], "no")
        self.assertEqual(self.parts["TP1"]["props"]["Add into BOM"], "no")
        self.assertCountEqual([r["ref"] for r in bom], [r for r in refs if r not in {"J3", "TP1"}])
        for r in bom:
            part = self.parts[r["ref"]]
            props = part["props"]
            self.assertEqual(r["mpn"], props.get("Manufacturer Part") or "")
            self.assertEqual(r["value"], props.get("Value") or "")
            self.assertTrue(r["mpn"] and r["mpn"] != r["value"], r["ref"])
            self.assertEqual(r["status"], "review")
            self.assertEqual(r["lcsc"], props.get("Supplier Part") or "")
            self.assertEqual(r["footprint_uuid"], props["Footprint"])
            self.assertEqual(pads[props["Footprint"]], set(part["pinInfoMap"]), r["ref"])
        for ref, mpn in dict(U1="HMC625BLP5E", U2="AD9699BBPZ-3000", U5="HMC7044BLP10BE",
                             U6="XCAU15P-2FFVB676I", T1="BAL-0006SMG").items():
            self.assertEqual(self.parts[ref]["props"]["Manufacturer Part"], mpn)

    def test_pin_table_and_boundaries(self):
        signals = rows("review/signal-map.csv")
        part_sizes = {"T1": 4, "U1": 33, "U2": 196, "U3": 5, "U4": 5,
                      "U20": 5, "U21": 16, "U22": 5, "U23": 8, "U24": 5, "U25": 21, "C1": 2,
                      "J1": 5, "J2": 26, "J3": 64, "J4": 5, "J5": 26, "J6": 26, "J7": 26,
                      "U5": 69, "U6": 676, "U7": 77, "U8": 77,
                      "U9": 8, "U15": 5, "TP1": 12, "U16": 16, "U17": 16, "U18": 16,
                      **{f"U{i}": 15 for i in (10,11,12,13,14,19)}}
        self.assertEqual(Counter(r["ref"] for r in signals), part_sizes)
        self.assertCountEqual([(r["ref"], r["pin"], r["net"]) for r in signals],
                              [(r, p, n) for (r, p), n in self.nets.items() if r in part_sizes])
        for r in rows("../review/pins.csv"):
            if r["ref"] in self.parts and (r["ref"] not in part_sizes or r["ref"] in ("J1","J2","J3")):
                self.assertEqual(self.nets[r["ref"], r["pin"]], r["net"])
        for ref in ("J1","J2","J3"):
            pins = self.parts[ref]["pinInfoMap"]
            self.assertEqual({r["pin"]:r["function"] for r in signals if r["ref"]==ref},
                             {p:v["name"] for p,v in pins.items()})
        self.assertCountEqual([(r["ifd_ref"],r["ifd_pin"],r["ifd_net"]) for r in rows("../lnb-interface.csv")],
                              [(r,p,n) for (r,p),n in self.nets.items() if r in ("J1","J2")])
        self.assertCountEqual([(r["pin"],r["assigned"],r["net"]) for r in rows("review/contacts.csv")],
                              [(r["pin"],r["function"],r["net"]) for r in signals if r["ref"]=="J3"])
        self.assertEqual(self.nets["J2", "18"], "REF25_IN")
        self.assertEqual(self.nets["J2", "11"], "LO_LOCK_SENSE")
        self.assertEqual(self.nets["J2", "20"], "-")
        errors = read(REVIEW / "erc.json")
        self.assertEqual(Counter((e["type"], e["rule"]) for e in errors),
                         {("warn", "ATTRMATCHCODE"): 1})
        unmatched = [p["name"].split("(")[0] for e in errors if e["rule"] == "ATTRMATCHCODE"
                     for p in e["primitives"]]
        self.assertEqual(unmatched, ["U6"])
        self.assertEqual(self.parts["U6"]["props"]["Supplier Part"], "C6755022")
        floats = [(p["designator"], p["name"]) for e in errors if e["rule"] == "CHECKFLOATPIN"
                  for p in e["primitives"]]
        self.assertFalse(floats)
        # Every open pin needs a reviewed per-instance marker, including
        # conditional omissions tied to boot mode and transceiver use.
        nc = {(r, "1") for r in ("U3","U4","U15","U20","U22","U24")}
        nc.update((r, "4") for r in ("U10","U11","U12","U13","U14","U19"))
        nc.update(("U2", p) for p in ("E1","F1","H10"))
        nc.update((r,p) for r in ("U7","U8") for p in ("H7","L7","F3","J3"))
        nc.update({("U8","B7"), ("U8","E7")})
        nc.update(("U6", r["pin"]) for r in rows("fpga/U6.csv") if r["function"]=="NC")
        nc.update(("U6", p) for p in ("W18","V18","J18"))
        # Routed N/P pairs 11 and 10 are physical SERDOUT 0 and 1.
        # Pins N9/P9 through N4/P4 are intentionally unconnected.
        for lane in range(8):
            for row, sign in (("N","+"),("P","-")):
                pin = row + str(11-lane)
                self.assertEqual(self.parts["U2"]["pinInfoMap"][pin]["name"],f"SERDOUT{lane}{sign}")
                if lane < 2:
                    self.assertEqual(self.nets["U2",pin],f"TX{lane}_"+("P" if sign=="+" else "N"))
                else:
                    nc.add(("U2",pin))
        nc.update(("U6",r["pin"]) for r in rows("fpga/U6.csv")
                  if r["disposition"] in ("unused-io","unused-gt"))
        nc.add(("U5","32"))
        self.assertEqual(self.parts["U5"]["pinInfoMap"]["32"]["name"],"CPOUT1")
        nc.update(("J2",str(n)) for n in (2,3,4,6,7,8,9,10,12,13,14,15,16,20,21,22,23,25,26))
        nc.update(("J3",p) for p in "B5 B6 B9 B10 B11 B12 B17 B30 A5 A6 A7 A8 A19 A32".split())
        nc.update((r,p) for r in ("J5","J6","J7") for p in ("25","26"))
        nc.update(("U25",str(i)) for i in (9,16,17,18,19,20))
        self.assertEqual(len(nc),363)
        self.assertCountEqual(nc,[k for k,n in self.nets.items() if n=="-"])
        # Resolve actual pin ids through the symbol library, independent of
        # EDA's grouping and naming of warnings. No flag may cover a wired pin.
        ids, numbers, marked = {}, {}, []
        symbols, devices = {}, {}
        for line in (PROJ / "sch/Schematic1/P1.esch2").read_text("utf8").splitlines():
            h, v = map(json.loads, line.removesuffix("|").split("||", 1))
            if h["type"] == "DOCHEAD":
                doc, uid = v["docType"], v["uuid"]
            if doc == "SYMBOL" and h["type"] == "PIN":
                symbols[uid,h["id"]] = v
            if doc == "SCH_PAGE" and h["type"] == "COMPONENT":
                devices[h["id"]] = v
            if h["type"] != "ATTR":
                continue
            if doc == "SYMBOL" and v["key"] == "Pin Number":
                numbers[uid,v["parentId"]] = v["value"]
            if doc == "SCH_PAGE":
                if v["key"] == "Designator":
                    ids[v["parentId"]] = v["value"]
                if v["key"] == "NO_CONNECT":
                    self.assertEqual((v["value"],v["valueVisible"]), ("yes", True))
                    marked.append((*v["parentId"].split("-",1),v))
        actual = []
        for comp,pid,flag in marked:
            ref = ids[comp]
            symbol = self.parts[ref]["props"]["Symbol"]
            obj,pt = devices[comp],symbols[symbol,pid]
            self.assertEqual((obj["rotation"],obj["isMirror"]),(0,False))
            for axis in ("x","y"):
                self.assertEqual(flag[axis],obj[axis]+pt[axis],(ref,pid))
            actual.append((ref,numbers[symbol,pid]))
        self.assertCountEqual(actual,nc)
        counts = Counter(self.nets.values())
        self.assertEqual(counts["-"], 363)
        for ball,diode in [("T13","DXN"), ("T14","DXP")]:
            self.assertEqual(self.parts["U6"]["pinInfoMap"][ball]["name"],diode)
            self.assertEqual(self.nets["U6",ball],"GND")
        self.assertEqual(len(counts) - 1, 272)
        self.assertEqual({n for n, count in counts.items() if count == 1}, set())

    def component(self, ref, value, a, b):
        self.assertEqual(self.parts[ref]["props"]["Value"], value)
        self.assertCountEqual([self.nets[ref, "1"], self.nets[ref, "2"]], [a, b], ref)

    def test_signal_and_clock(self):
        for i, s in enumerate("PN"):
            self.component(f"R{21+i}", "25R", "BAL_"+s, "MATCH_"+s)
            self.component(f"R{23+i}", "25R", "BAL_CT", "MATCH_"+s)
            self.component(f"C{64+i}", "100nF", "MATCH_"+s, "FIL_"+s)
            self.component(f"C{67+i}", "0.4pF", "FIL_"+s, "GND")
            self.component(f"R{25+i}", "10Ω", "FIL_"+s, "AIN_"+s)
            self.assertEqual(self.nets["U2", ("F14", "E14")[i]], "AIN_"+s)
            for j, gt in enumerate([("Y2", "Y1"), ("V2", "V1")]):
                self.component(f"C{70+2*j+i}", "100nF", self.nets["U2", "NP"[i]+str(11-j)],
                               self.nets["U6", gt[i]])
            self.component(f"C{74+i}", "100pF", self.nets["U5", str(1+i)], self.nets["U2", f"A{7+i}"])
            self.component(f"C{76+i}", "100nF", self.nets["U5", str(15+i)], self.nets["U6", f"V{7-i}"])
            self.assertEqual(self.nets["U5", str(3+i)], self.nets["U2", f"F{7+i}"])
            self.assertEqual(self.nets["U5", str(13+i)], self.nets["U6", ("AC19", "AD19")[i]])
            self.assertEqual(self.nets["U2", ("N13", "P13")[i]], self.nets["U6", ("Y17", "AA17")[i]])
            for j in range(4):
                self.component(f"C{107+2*j+i}", "220nF", f"PCIE_TX{j}_{s}", f"EDGE_TX{j}_{s}")
        self.component("C66", "100nF", "BAL_CT", "GND")
        self.component("C69", "0.4pF", "FIL_P", "FIL_N")
        self.component("C84", "100nF", self.nets["U5", "11"], self.nets["U5", "12"])
        self.component("R9", "270Ω", "REF25_BUF_DRV", "REF25_BUF")
        self.component("R27", "270Ω", "REF25_BUF", "GND")
        self.component("C105", "680p", self.nets["U5", "50"], "GND")
        self.component("R28", "560Ω", self.nets["U5", "50"], "PLL2_RC")
        self.component("C106", "22nF", "PLL2_RC", "GND")

    def test_set_resistor_chain(self):
        for j in range(3):
            main, trim = f"R{66 + 3*j}", f"R{99+j}"
            mid = f"TRIM{10+j}"
            self.component(main, "9760R", self.nets[f"U{10+j}", "9"], mid)
            self.component(trim, "62R", mid, "GND")
            self.assertEqual(list(self.nets.values()).count(mid), 2)
            self.assertEqual(self.parts[main]["props"]["Manufacturer Part"], "RQ73C1J9K76BTD")
            self.assertEqual(self.parts[trim]["props"]["Manufacturer Part"], "RC0603FR-0762RL")
        # Integer microohms with tolerance and a 100 degree excursion.
        rmin = 9760*999**2 + 62*990**2
        rmax = 9760*1001**2 + 62*1010**2
        self.assertGreater(99*rmin, (950625+2000+15552)*10**6)
        self.assertLess(101*rmax, (999375-2000)*10**6)

    def test_rail_and_ddc_contract(self):
        rails = rows("power.csv")
        domains = Counter(n for r in rails for n in r["net"].split())
        self.assertEqual(set(domains) - set(self.nets.values()), set())
        currents = defaultdict(Decimal)
        adc = set()
        for r in rails:
            if r["load"].startswith("U2 "):
                adc.update(r["net"].split())
                currents[r["V_nom"]] += Decimal(r["table_max_mA"])
                self.assertLess(Decimal(r["design_min_V"]), Decimal(r["V_nom"]))
                self.assertGreater(Decimal(r["design_max_V"]), Decimal(r["V_nom"]))
        self.assertEqual(currents, {"0.975": Decimal("1452.5"), "1.9": Decimal("518.396"),
                                    "2.5": Decimal("62.57")})
        self.assertEqual({self.nets[f"C{n}", "1"] for n in range(87, 96)}, adc)
        for n in range(96, 105):
            self.component(f"C{n}", "100nF", "V3V3_VCO" if n == 96 else "V3V3_CLK", "GND")
        self.assertEqual({k for k,v in self.nets.items() if v == "V3V3_VCO"},
                         {("U5","10"), ("C96","1"), ("U19","12"), ("U19","13"),
                          ("U19","14"), ("C200","1"), ("C201","1"), ("R82","1")})
        for ref, pins in (("U5","17 21 26 38 41 51 57 68"), ("U8","F1 G1 G2"),
                          ("U13","1 2 3 5"), ("U14","1 2 3 5")):
            for pin in pins.split():
                self.assertEqual(self.nets[ref,pin], "V3V3_CLK")
        self.component("R38", "13200R", "U8_FB3", "GND")
        clk = {r["load"]:r for r in rails if r["net"] in {"V3V3_VCO","V3V3_CLK"}}
        self.assertEqual((clk["U5 VCC1_VCO"]["proposed_source"],
                          clk["U5 VCC1_VCO"]["table_max_mA"]), ("U19 LT3041","225"))
        self.assertEqual(clk["U5 VCC2 to VCC9"]["table_max_mA"],"2072")
        for name,item in clk.items():
            if item["net"] == "V3V3_CLK":
                self.assertEqual(item["proposed_source"], "U8 CH3", name)
                self.assertEqual(Decimal(item["V_nom"]),
                                 (Decimal("0.6")*(1+Decimal(60400)/13200)).quantize(Decimal("0.000001")))
        # Separately exercise the conditional voltage bound at both extremes.
        nominal = Decimal(600)*(1+Decimal(60400)/13200)
        self.assertGreaterEqual(nominal*Decimal(".97")-109,3135)
        self.assertLessEqual(nominal*Decimal("1.03"),3465)
        self.assertEqual(4000000-2072000-int(1000*(currents["1.9"]+currents["2.5"])),1347034)
        regs = {r["field"]: r for r in rows("registers.csv")}
        for rev, f in (("V1", 1975), ("V2", 2000)):
            k = rev + "_hex"
            self.assertEqual(regs["0003[0] sleep"][k],"00")
            self.assertEqual(regs["0003[5:0]"][k],"2E")
            v = bytes.fromhex(regs["0316..031B"][k])
            self.assertEqual(int.from_bytes(v, "little", signed=True), round((f-2950)*2**48/2950))
            self.assertEqual(int(regs["N2"][k], 16)*25, 2950)
            self.assertEqual([int(regs[r][k], 16) for r in ["058B", "058C", "058D[4:0]", "058E",
                                                            "058F", "0590"]], [129, 1, 31, 1, 78, 47])
