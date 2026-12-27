"""Compare the actual JLCEDA export with pin, BOM and schematic records. No hardware."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import unittest

IFD = Path(__file__).resolve().parents[1] / "hardware/ifd"
REVIEW = IFD / "review"
PROJECT = IFD / "SpaceLibre-IFD"
SHEET = PROJECT / "sch/Schematic1/P1.esch2"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def report(name):
    return json.loads((REVIEW / name).read_bytes())


class IfdSchematic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = list(report("native.json")["components"].values())
        cls.by_ref = {c["props"]["Designator"]: c for c in cls.parts}
        cls.pins = {(r, int(n)): p["net"] or "-" for r, c in cls.by_ref.items()
                    for n, p in c["pinInfoMap"].items()}
        cls.bom = {r["ref"]: r for r in rows(REVIEW / "bom.csv")}
        cls.pads = defaultdict(set)
        cls.labels = {}
        cls.attrs = defaultdict(dict)
        for line in SHEET.read_text("utf8").splitlines():
            h, v = map(json.loads, line.removesuffix("|").split("||", 1))
            if h["type"] == "DOCHEAD":
                doc, uid = v["docType"], v["uuid"]
                if doc == "SCH_PAGE":
                    cls.page = uid
            elif doc == "FOOTPRINT" and h["type"] == "PAD":
                cls.pads[uid].add(v["num"])
            elif doc == "SCH_PAGE" and h["type"] == "ATTR":
                cls.attrs[v["parentId"]][v["key"]] = v["value"]
                if v["key"] == "NET":
                    cls.labels[v["parentId"]] = v["value"]

    def connected(self, ref, *nets):
        self.assertEqual([self.pins[ref, i] for i in range(1, len(nets)+1)], list(nets), ref)

    def test_capture_and_export_together(self):
        # Never substitute a stale successful report after a CAD edit.
        hashes = report("sha256.json")
        files = {p.relative_to(IFD).as_posix() for p in PROJECT.rglob("*")
                 if p.suffix in {".eprj3", ".ecfg", ".esch2", ".epcb2"}}
        files.update("review/"+n for n in ("IFD.pdf", "pins.csv", "bom.csv",
                                           "native.json", "erc.json", "overlap.json"))
        self.assertEqual(set(hashes), files)
        for name in files:
            self.assertEqual(hashlib.sha256((IFD / name).read_bytes()).hexdigest(),
                             hashes[name], name)
        project = json.loads((PROJECT / "SpaceLibre-IFD.eprj3").read_bytes())
        self.assertEqual(list(project["profile"]["sheets"]), [self.page])
        self.assertEqual(project["profile"]["pcbs"], {})
        designators = [a["Designator"] for a in self.attrs.values() if a.get("Designator")]
        self.assertCountEqual(designators, list(self.by_ref))
        self.assertEqual(len(self.by_ref), len(self.parts))
        self.assertCountEqual([r["ref"] for r in rows(REVIEW / "bom.csv")], list(self.by_ref))
        self.assertEqual((len(self.bom), len(self.pins)), (92, 321))
        self.assertEqual((len(set(self.pins.values()) - {"-"}), Counter(self.pins.values())["-"]),
                         (69, 32))
        self.assertCountEqual([(row["ref"], int(row["pin"]), row["net"])
                               for row in rows(REVIEW / "pins.csv")],
                              [(ref, n, net) for (ref, n), net in self.pins.items()])
        for ref, part in self.by_ref.items():
            props = part["props"]
            self.assertEqual(self.pads[props["Footprint"]], set(part["pinInfoMap"]), ref)
            self.assertEqual(self.bom[ref]["mpn"], props["Manufacturer Part"], ref)
            self.assertEqual(self.bom[ref]["lcsc"], props.get("Supplier Part", ""), ref)
            self.assertNotIn(self.bom[ref]["mpn"], {"", "TBD", "ADL5240ACPZ-R7"})

    def test_boundary_warnings_identified(self):
        self.assertEqual(report("overlap.json"), dict(pageUuid=self.page,
            checkedCount=len(self.parts), overlaps=[], uncheckedComponents=[]))
        warnings = []
        for e in report("erc.json"):
            self.assertEqual((e["type"], e["rule"]), ("warn", "SHOWDANDLING"))
            p, = e["primitives"]
            self.assertEqual(p["sheet"], self.page)
            warnings.append(self.labels[p["primitiveId"]])
        ports = {"REF25_BUF", "LO_LOCK_1V8", "ADC_SDO", "CLK1475_P", "CLK1475_N",
                 "SYSREF_P", "SYSREF_N"} | {f"GT_RX{i}_{s}" for i in range(4) for s in "PN"}
        self.assertCountEqual(warnings, list(ports))
        self.assertEqual(ports, {n for n, count in Counter(self.pins.values()).items()
                                 if count == 1})
        self.assertTrue(ports <= {v.get("Name") for v in self.attrs.values()})

    def test_v1_and_analog(self):
        for row in rows(IFD / "lnb-interface.csv"):
            self.assertEqual(self.pins[row["ifd_ref"], int(row["ifd_pin"])], row["ifd_net"])
        for k, src, out in [(3, "REF25_IN", "REF25_BUF"), (4, "LO_LOCK_SENSE", "LO_LOCK_1V8")]:
            self.connected(f"U{k}", "-", src, "GND", out+"_DRV", "V1V8_IO")
            self.connected(f"R{k+6}", out+"_DRV", out)
            self.connected(f"R{k+8}", src, "GND")
        self.connected("FL1", "IF_IN", "GND", "IF_PRE", "GND")
        self.assertEqual(self.bom["U1"]["mpn"], "HMC625BLP5E")
        self.connected("U1", "AMP_IN", "GND", "GND", "DSA_IN", *["ACG123"]*3,
                       "ACG4", "ACG5", "ACG6", "GND", "DSA_OUT", "GND", "-", "GND",
                       "GND", "V5_IF", *["GND"]*6, "V5_IF", "DSA_CLK", "DSA_DATA",
                       "DSA_LE", "GND", "AMP_BIAS", *["GND"]*4)
        self.connected("R20", "VCC_AMP", "V5_IF")
        self.connected("L1", "VCC_AMP", "AMP_BIAS")
        self.assertEqual([self.bom[r]["value"] for r in ("R20", "L1")], ["1R8", "24n"])
        for n, net in enumerate(("DSA_CLK", "DSA_DATA", "DSA_LE"), 17):
            self.connected(f"R{n}", net, "GND")
        for start, nets, values in [
                (19, ["VCC_AMP"]*3+["V5_IF"]*2, ["2u2", "1n", "100p", "100p", "1n"]),
                (60, ["ACG123", "ACG4", "ACG5", "ACG6"], ["100p"]*4)]:
            for n, (net, value) in enumerate(zip(nets, values, strict=True), start):
                self.connected(f"C{n}", net, "GND")
                self.assertEqual(self.bom[f"C{n}"]["value"], value)
        self.connected("T1", "GND", "GND", "IF_BAL", "SEC_N", "-", "SEC_P")
        for n, ends in enumerate([("IF_PRE","DSA_IN"), ("DSA_OUT","AMP_IN"),
                ("AMP_BIAS","IF_BAL"), ("SEC_P","AIN_P"), ("SEC_N","AIN_N")], 1):
            self.connected(f"C{n}", *ends)
            self.assertEqual(self.bom[f"C{n}"]["value"], "100p")

    def test_adc_domains_and_lanes(self):
        self.assertEqual(self.bom["U2"]["mpn"], "ADC12J1600NKER")
        for rail, first, pins in [("VA12", 26, [6,11,14,17,18,21,65]),
                                  ("VA19", 36, [4,7,10,13,24,27,60,62]),
                                  ("VD12", 47, list(range(28,56,3)))]:
            self.assertEqual(sorted(n for (r,n),v in self.pins.items() if r=="U2" and v==rail), pins)
            for n, val in enumerate(["10u","1u","1u"]+["100n"]*len(pins), first):
                self.connected(f"C{n}", rail, "GND")
                self.assertEqual(self.bom[f"C{n}"]["value"], val)
        for n, net in {5:"VNEG",12:"VNEG",29:"VNEG",61:"GND",66:"GND",67:"-",69:"GND",
                       30:"ADC_SYNC_N",56:"ADC_SDO",57:"ADC_SDI",58:"ADC_SCLK",59:"ADC_CS_N"}.items():
            self.assertEqual(self.pins["U2", n], net)
        for j, s in enumerate("PN"):
            self.assertEqual(self.pins["U2", 8+j], "AIN_"+s)
            self.assertEqual(self.pins["U2", 15+j], "DCLK_"+s)
            self.assertEqual(self.pins["U2", 19+j], "SYSREF_"+s)
            self.connected(f"C{6+j}", "CLK1475_"+s, "DCLK_"+s)
            for lane in range(8):
                net = ("TX" if lane < 4 else "DS")+f"{lane}_{s}"
                self.assertEqual(self.pins["U2", 33+3*lane-j], net)
                if lane < 4:
                    self.connected(f"C{8+2*lane+j}", net, f"GT_RX{lane}_{s}")
                else:
                    self.assertEqual(self.pins[f"R{lane-2}", 1+j], net)
                    self.assertEqual(self.bom[f"R{lane-2}"]["value"], "100R")
