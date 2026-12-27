"""Offline constraints on candidate V2 circuits, not a production PCB check."""
from collections import Counter
import csv
from itertools import product
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT / "hardware"
V1 = HW / "lnb-v1"
V2 = HW / "lnb-v2"


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    if not rows or any(None in row or not all(row.values()) for row in rows):
        raise ValueError(path)
    return rows


class RevisionTwo(unittest.TestCase):
    def setUp(self):
        self.pins = read(V2 / "control-pins.csv")
        self.nets = {(r["ref"], int(r["pin"])): r["net"] for r in self.pins}

    def test_migration(self):
        original = read(V1 / "fabrication/V1/V1-BOM.csv")
        fitted = [ref for row in original for ref in row["Designator"].split(",")]
        self.assertEqual(len(fitted), 126)
        self.assertEqual(len(set(fitted)), 126)
        groups = read(V2 / "migration.csv")
        self.assertCountEqual(fitted, [x for row in groups for x in row["v1_refs"].split()])
        merged = {r["block"]: sorted(x for x in r["v1_refs"].split() if x.startswith("U"))
                  for r in groups if r["action"] == "conditional_merge"}
        self.assertEqual(merged, {"fanout": ["U16", "U19", "U5"], "synth_rails": ["U27", "U3"]})
        converter = next(row for row in groups if row["block"] == "converter")
        self.assertEqual(sum(r.startswith("C") for r in converter["v1_refs"].split()), 28)

    def test_interfaces(self):
        ports = read(V2 / "ports.csv")
        nets = {(r["port"], r["contact"]): r["signal"] for r in ports}
        self.assertEqual(len(ports), len(nets))
        self.assertEqual(len(ports), 52)
        original = {(r["ref"], r["pin"]): r["net"] for r in read(V1 / "pcb/V1-pins.csv")
                    if r["ref"].startswith("J")}
        self.assertEqual(nets, original)
        for row in read(HW / "ifd/lnb-interface.csv"):
            self.assertEqual(nets[row["lnb_ref"], row["lnb_pin"]], row["lnb_net"])
        dest = {(r["port"], r["contact"]): r["target"] for r in ports}
        self.assertEqual(dest["J2", "1"], "IF_50R_DC_BLOCK")
        self.assertEqual(dest["J4", "11"], "LOCK_TO_U7.15_AND_IFD")
        self.assertEqual(dest["J4", "18"], "U5.6_SERIES_HIGH_Z_LOAD")
        self.assertEqual(dest["J4", "20"], "U7.14_RESERVED_HIGH_Z")
        self.assertEqual(sum(d == "OWNER" for d in dest.values()), 8)
        for k, target in dest.items():
            if target.startswith("U7."):
                self.assertEqual(self.nets["U7", int(target[3:].split("_")[0])], nets[k])

    def test_pins(self):
        self.assertEqual(len(self.pins), len(self.nets))
        self.assertEqual(set(self.nets), {(u, n) for u, count in
                         [("U7", 64), ("U5", 14), ("U3", 6), ("U15", 8)]
                         for n in range(1, count + 1)})
        roles = {(r["ref"], int(r["pin"])): r["function"] for r in self.pins}
        for pin, name, function in [
                (5, "HSE_25", "PH0"), (6, "-", "PH1"), (14, "SYNC_IO", "PA0"),
                (15, "MUXOUT", "PA1"), (20, "MCU_CS", "PA4"), (21, "MCU_SCK", "PA5"),
                (22, "MCU_SDO", "PA6"), (23, "MCU_SDI", "PA7"), (31, "-", "NC"),
                (42, "VBUS_SENSE", "PA9"), (44, "USB_N", "PA11"), (45, "USB_P", "PA12"),
                (46, "SWDIO", "PA13"), (47, "-", "NC"), (49, "SWCLK", "PA14")]:
            self.assertEqual((self.nets["U7", pin], roles["U7", pin]), (name, function))
        digital = [r["net"] for r in self.pins if r["ref"] == "U7"
                   and r["net"] not in ("GND", "D3V3", "-")]
        self.assertEqual(max(Counter(digital).values()), 1)
        self.assertEqual([self.nets["U3", n] for n in range(1, 7)],
                         ["V3_VCO", "V3_CP", "GND", "V5", "V5", "V5"])
        for oe, inp, out, en, net in [(1, 2, 3, "GND", "CLK_DRV"),
                                      (4, 5, 6, "GND", "FPC_DRV"),
                                      (10, 9, 8, "CLK_OE_N", "CLK_BUF")]:
            self.assertEqual([self.nets["U5", i] for i in [oe, inp, out]], [en, "XO_OUT", net])

    def test_gate(self):
        # The fourth output goes high-Z when disabled. Only an effective pull-down resolves it.
        self.assertEqual([r["duty"] for r in self.pins if r["net"] == "RF_GRANT"],
                         ["pull_down_before_and", "pull_down"])
        for deny, request, healthy, on in product([False, True], repeat=4):
            logic = dict(CC_OK_N=deny, RF_REQ=request, WD_OK=healthy, ON_REQ=on)
            def net(ref, pin):
                return self.nets[ref, pin]
            logic[net("U5", 11)] = False if logic[net("U5", 13)] else logic[net("U5", 12)]
            for a, b, y in [(1, 2, 7), (5, 6, 3)]:
                logic[net("U15", y)] = logic[net("U15", a)] and logic[net("U15", b)]
            self.assertEqual(logic["RF_EN"], (deny, request, healthy) == (False, True, True))
            self.assertEqual(logic["RXON"], logic["RF_EN"] and on)

    def test_frequency_table(self):
        table = (V2 / "README.md").read_text("utf8")
        actual = re.findall(r"^\|(\d+)\|(\d+)–(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)–(\d+)\|$",
                            table, re.M)
        expected = []
        catalog = [8825, 9075, 9325, 9575, 9825, 10075, 10325, 10575]
        for row, lo in zip(read(ROOT / "data/reference/channels.csv"), catalog, strict=True):
            self.assertEqual(int(row["LO"]) - lo, 25)
            self.assertEqual([int(row["RF_" + k]) - lo for k in
                              ("low", "test_low", "mid", "test_high", "high")],
                             [1875, 1880, 2000, 2120, 2125])
            expected.append((row["CH"], row["RF_low"], row["RF_high"], row["RF_mid"],
                             str(lo), str(lo // 25), str(lo-2125), str(lo-1875)))
        self.assertEqual(len(expected), 8)
        self.assertEqual(actual, expected)

    def test_unqualified(self):
        rows = read(V2 / "qualification.csv")
        placed = {(r["ref"], r["mpn"]) for r in self.pins}
        proposed = {(r["ref"], r["model"]) for r in rows if r["status"] in ("candidate", "conditional")}
        self.assertEqual(placed, proposed)
        self.assertNotIn("U2", {r for r, _ in placed})
        inquiry = {(r["ref"], r["model"]) for r in rows if r["status"] == "inquiry"}
        self.assertTrue({("U1", "KTD358"), ("U2", "KTD1025QA")} <= inquiry)
        for row in rows:
            self.assertIn(row["status"], {"candidate", "conditional", "family", "excluded", "open", "inquiry"})
            self.assertEqual([row[k] for k in ("lot", "origin_evidence", "quote_1_3_5")], ["-"] * 3)
            if row["status"] != "open":
                self.assertTrue(row["source"].startswith("https://"))
