"""Independent board-to-constraint checks, including all 4096 Rust ROM words."""
from pathlib import Path
import csv
import json
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "hardware/ifd/adi"
FPGA = CARD / "fpga"


def rows(path):
    with path.open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


class Boot(unittest.TestCase):
    def test_tcl_input(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("Tcl interpreter unavailable")
        t = tkinter.Tcl()
        for path in ("project.tcl","board.xdc"):
            self.assertEqual(t.call("info","complete",(FPGA/path).read_text("utf8")),1)
        # Exercise the real front end, stop before any vendor command.
        t.eval("set argv {}")
        with self.assertRaisesRegex(tkinter.TclError,"fresh output"):
            t.call("source",str(FPGA/"project.tcl"))
        config = {}
        for row in t.splitlist(t.getvar("ip_plan")):
            _, instance, args = t.splitlist(row)
            fields = t.splitlist(args)
            self.assertEqual(len(fields)%2,0)
            config[instance] = dict(zip(fields[::2],fields[1::2]))
        self.assertEqual(config["jesd_rx"]["C_ENCODING"],"0")
        self.assertEqual(config["jesd_gt"]["RX_GT_Line_Rate"],"7.375")
        self.assertEqual(config["endpoint"]["pl_link_cap_max_link_width"],"X4")

    def test_rom(self):
        data = subprocess.check_output(["cargo", "run", "--quiet", "--locked", "--bin", "ifd-boot"],
                                       cwd=ROOT, text=True)
        a, b, *words = data.splitlines()
        self.assertEqual((a,b), ("memory_initialization_radix=16;", "memory_initialization_vector="))
        self.assertEqual(len(words),4096)
        for address, line in enumerate(words):
            # Independent transition table, one row per phase.
            state,w = divmod(address,512)
            required = [1,3,7,15,31,63,255,511][state]
            advance = [3,7,15,31,63,255,255,511][state]
            if w >= 256:
                dest = 7
            elif not w % 2:
                dest = 0
            elif w & required != required:
                dest = 7
            elif w & advance == advance:
                dest = min(6,state+1)
            else:
                dest = state
            action = [16,25,26,43,76,141,270,535][dest]
            self.assertEqual(line, f"{action:03X}"+(";" if address==4095 else ","), address)

    def test_pinout(self):
        u6 = rows(FPGA/"U6.csv")
        source = rows(CARD/"review/signal-map.csv")
        self.assertEqual([(x["pin"],x["function"],x["net"]) for x in u6],
                         [(x["pin"],x["function"],x["net"]) for x in source if x["ref"]=="U6"])
        design = (FPGA/"board.xdc").read_text("utf8")
        def assignments(prop):
            return re.findall(r"set_property "+prop+r" (\w+) \[get_ports \{(\w+)\}\]",design)
        package = assignments("PACKAGE_PIN")
        self.assertEqual(len(package),49)
        self.assertEqual(len(set(p for p,n in package)),49)
        self.assertEqual(len(set(n for p,n in package)),49)
        self.assertCountEqual(package,[(r["pin"], r["net"]) for r in u6
                                     if r["disposition"] in ("gt","LVDS","LVCMOS18")])
        self.assertCountEqual(assignments("IOSTANDARD"),
                              [("LVDS" if n.startswith(("SYNCB_","SR_FPGA_")) else "LVCMOS18",n)
                               for p,n in package if not n.startswith(("GT","PCIE_"))])
        for row in u6:
            d,f,n = (row[key] for key in ("disposition","function","net"))
            if n=="-":
                self.assertTrue(f.startswith(("NC","IO_","MGTHT","MGTHR","MGTREFCLK","VREF_","DX")))
                self.assertTrue(d.startswith("unused-") or d=="no-connect")
            if f.startswith(("GND","RSVDGND")):
                self.assertEqual(n,"GND")
            if f.startswith(("VCCINT","VCCBRAM")):
                self.assertEqual(n,"F_VCCINT")
            if f.startswith(("VCCO","VCCAUX")):
                self.assertEqual(n,"V1V8_IO")
        self.assertIn("5.423728814",design)
        self.assertIn("10.000",design)
        self.assertNotIn("set_false_path",design)

    def test_wiring(self):
        sch = json.loads((CARD/"review/native.json").read_bytes())["components"]
        pins = {c["props"]["Designator"]:{p:x["net"] for p,x in c["pinInfoMap"].items()}
                for c in sch.values()}
        def check(ref, keys, nets):
            self.assertEqual([pins[ref][k] for k in keys.split()], nets.split(),ref)
        check("U6","AF12 AA9 AA10 Y12 W9 W11 Y9","GND GND V1V8_IO GND V1V8_IO GND GND")
        check("U6","AF17 D14 E12 F13 C12","PERST_1V8_N ANALOG_EN DIG_PG ANA_PG ANA_IO_OE_N")
        check("U6","AA12 Y11 AD11 AC12 AC11 AE11","QSPI_CS_N QSPI_CCLK QSPI_D0 QSPI_D1 QSPI_D2 QSPI_D3")
        check("U9","1 6 5 2 3 7 4 8","QSPI_CS_N FLASH_CLK QSPI_D0 QSPI_D1 QSPI_D2 QSPI_D3 GND V1V8_IO")
        check("R43","1 2","QSPI_CCLK FLASH_CLK")
        check("TP1","1 2 3 4 5 6 7 8 9 10 11 12",
              "V1V8_IO GND JTAG_TCK GND JTAG_TMS GND JTAG_TDI JTAG_TDO CFG_PROG_N CFG_DONE CFG_INIT_N GND")
        check("U15","2 3 4 5","PERST_N GND PERST_1V8_N V1V8_IO")
        check("F1","1 2","SLOT12 VIN12_F")
        check("U7","C6 F6 J6 K7 C2 C3 F2 J2","VIN12_F VIN12_F PG_CORE PG_GT PG_CORE PG_CORE PG_GT DIG_PG")
        check("U8","C6 F6 J6 K7 C2 C3 F2 J2","PG_GT ANALOG_EN ANALOG_EN ANALOG_EN ANA_PG DIG_PG ANA_PG ANA_PG")
        check("R40","1 2","ANALOG_EN GND")
        check("R53","1 2","ANA_IO_OE_N V1V8_IO")
        for ref,io,direction in [("U16","IO1V9","F_ADC_WRITE"),("U17","V3V3_CLK","F_CLK_WRITE"),
                                 ("U18","V3V3_CLK","GND")]:
            check(ref,"1 2 7 8 9 10 15 16",f"V1V8_IO V1V8_IO V1V8_IO {direction} ANA_IO_OE_N GND {io} V1V8_IO")
            for j in range(3,7):
                self.assertEqual(pins[ref][str(j)],"F_"+pins[ref][str(17-j)])
        for i,rail in zip([10,11,12,13,14,19],["A0V975","D0V975","TX0V975","A1V9","A2V5","V3V3_CLK"]):
            src = "PRE2V4" if i<=12 else "PRE3V0" if i<=14 else "V5_IF"
            check(f"U{i}","1 2 3 5 6 8 9 12 13 14 15",
                  f"{src} {src} {src} {src} ANA_PG U{i}_DIV U{i}_SET {rail} {rail} {rail} GND")
            self.assertEqual(pins[f"U{i}"]["4"],"")
