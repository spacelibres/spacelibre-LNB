"""Compare ADI production nets, reviewed pin mapping and the A4 electrical BOM."""
import csv
import hashlib
import unittest
from pathlib import Path

PCB = Path(__file__).resolve().parents[1] / "hardware/lnb-v1/pcb"
IPC = PCB.parent / "reference/adi/EVAL-ADMV4640Z/fab/08_047866c-ipc356.ipc"


def rows(name):
    with (PCB / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class Reference(unittest.TestCase):
    def setUp(self):
        self.table = rows("A4-review/ADMV4640-pins.csv")
        self.assertEqual([int(r["pin"]) for r in self.table], list(range(1, 42)))

    def test_a4_assembly(self):
        pins = {(r["ref"], r["pin"]): r["net"] for r in rows("A4-pins.csv")}
        bom = {r["ref"]: r["mpn"] for r in rows("A4-bom.csv")}
        self.assertEqual(bom["U2"], "ADMV4640BCPZN")
        for r in self.table:
            self.assertEqual(pins["U2", r["pin"]], r["a4_U2"], r)
            for ref in r["a4_parts"].split():
                self.assertIn(ref, bom)
            if r["review"] in {"RAIL", "REV_B", "BYPASS"}:
                for ref in r["a4_parts"].split():
                    self.assertEqual((pins[ref, "1"], pins[ref, "2"]), (r["a4_U2"], "GND"), ref)
        for ref, a, b in [
                ("R5", "CP_OUT", "CP_RC"), ("R6", "CP_OUT", "VTUNE"),
                ("C4", "CP_OUT", "GND"), ("C5", "CP_RC", "GND"), ("C6", "VTUNE", "GND"),
                ("C95", "V3_CP", "GND"), ("C33", "V3_VCO", "GND"),
                ("C1", "RF_BPF", "RF_MIX"), ("C2", "IF_OUT", "IF_PORT"), ("C3", "REF_AC", "REF_IN")]:
            self.assertEqual((pins[ref, "1"], pins[ref, "2"]), (a, b), ref)
        for ref, net in [("U3", "V3_VCO"), ("U4", "V3_RX"), ("U27", "V3_CP")]:
            self.assertEqual(bom[ref], "ADM7170ACPZ-3.3-R7")
            self.assertEqual({pins[ref, str(i)] for i in (1, 2, 3)}, {net})
        self.assertEqual((bom["R5"], bom["R6"]), ("0402WGF5100TCE", "0402WGF4020TCE"))
        pf10, pf100, nf1, nf470 = "0402CG100J500NT", "0402CG101J500NT", "0402B102K500NT", "0402B474K100NT"
        expected = [pf10, pf100, "0402B103K500NT", "0402CG331J500NT", "0402B153K500NT",
                    "GRM1555C1H391JA01D"] + [pf100, nf1]*3 + [pf10, nf1]*7 + [
                        pf100, nf470, nf470, nf1, "0402B104K160NT"]
        self.assertEqual([bom[f"C{i}"] for i in range(1, 32)], expected)

    @unittest.skipUnless(IPC.is_file(), "ADI IPC absent, see reference/adi/EVAL-ADMV4640Z")
    def test_adi_ipc(self):
        raw = IPC.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "4324190ccc07ccd09384e52e0bdce68e457ad82fb844cb3929c3c83cf162695c")
        nets = {(line[20:26].strip(), line[27:31].strip()): line[3:20].strip()
                for line in raw.decode("ascii").splitlines() if line[:3] in ("327", "317", "367")}
        for row in self.table:
            pin = "PAD" if row["pin"] == "41" else row["pin"]
            self.assertEqual(nets["U1", pin], row["adi_U1_ipc"], row)

        def link(ref, a, b):
            self.assertEqual({nets[ref, "1"], nets[ref, "2"]}, {a, b}, ref)

        # UG-1644 Fig. 10. IPC preserves the 0-ohm sense links as separate nets.
        a4 = {(r["ref"], r["pin"]): r["net"] for r in rows("A4-pins.csv")}
        for src, dst, cin, jumper, first, ss, output in [
                ("U3", "U3", 41, 28, 32, 34, "V3_VCO"),
                ("U4", "U4", 46, 30, 35, 37, "V3_RX"),
                ("U5", "U27", 49, 33, 94, 98, "V3_CP")]:
            out, soft = nets[src, "2"], nets[src, "4"]
            self.assertEqual(nets[src, "1"], out)
            link(f"R{jumper}", nets[src, "3"], out)
            for pin in ("5", "7", "8"):
                self.assertEqual((nets[src, pin], a4[dst, pin]), ("VCC_5V", "V5"))
            for pin, pad in [("6", "6"), ("PAD", "0")]:
                self.assertEqual((nets[src, pin], a4[dst, pad]), ("AGND", "GND"))
            for pin in ("1", "2", "3"):
                self.assertEqual(a4[dst, pin], output)
            for offset, original, cap, rail in [
                    (0, "VCC_5V", first, "V5"), (1, soft, ss, a4[dst, "4"]),
                    (2, out, first + 1, output)]:
                link(f"C{cin+offset}", original, "AGND")
                self.assertEqual((a4[f"C{cap}", "1"], a4[f"C{cap}", "2"]), (rail, "GND"))

        for pin, local, feed in [(3, 11, 19), (4, 12, 18), (5, 13, 17), (27, 2, 15),
                                 (28, 4, 20), (29, 3, 21), (35, 16, 24), (37, 14, 23),
                                 (16, 9, None), (12, 8, 32)]:
            rail = self.table[pin-1]["function"]
            link(f"R{local}", nets["U1", str(pin)], rail)
            chip_cap, rail_cap = self.table[pin-1]["adi_parts"].split()
            link(chip_cap, nets["U1", str(pin)], "AGND")
            link(rail_cap, rail, "AGND")
            if feed:
                link(f"R{feed}", rail, nets["U5", "2"] if pin == 12 else "VCC_3P3V")
        self.assertEqual(nets["U3", "2"], "VCC_VCO")
        link("R22", nets["U4", "2"], "VCC_3P3V")
        for ref in ("C13", "C24"):
            link(ref, "DECL_SDM", "AGND")
        for ref in ("C18", "C44"):
            link(ref, "DECL_REF", "AGND")
        for ref, a, b in [("R7", "CPOUT", "m0026"), ("R6", "CPOUT", "m0000"),
                          ("R5", "m0000", "VTUNE"), ("C14", "m0000", "AGND"),
                          ("C23", "CPOUT", "AGND"), ("C19", "m0026", "AGND"),
                          ("C45", "m0004", "AGND")]:
            link(ref, a, b)
