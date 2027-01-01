"""Independent pin, mux and fault injection tests. All RPC vectors are synthetic."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import unittest

from test_ifd_session import binary, batch

BOARD = Path(__file__).resolve().parents[1] / "hardware/ifd/adi"
TOOL = "lnb_ifd_aux"
# 0x40, 41, 42, FPGA outputs, FPGA inputs. Bit order A0, B0, A1, B1.
MODES = dict(idle=(63,0,255,0,0), monitor=(8,0,255,0,3), hop=(54,0,0,15,0),
             transfer=(54,1,0,15,0), trigger=(54,152,255,2,1),
             trigger_alt=(63,0,152,8,4))


def vector(mode="monitor", loss=0):
    # GPO1 open drain, GPO2 CMOS. Force opposite levels, then lock and phase.
    clock = [[32*4+1,31*4+3,1,2],[31*4+1,32*4+3,1,1],[10*4+1,12*4+3,1,3]]
    return dict(profile=mode, adc=list(MODES[mode][:3]), clock=clock,
                alarm=5, half_db=loss, echo=loss ^ 63)


class Auxiliary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = binary("lnb-mcp","mcp")

    def test_modes_and_gain(self):
        cases = [vector(m,loss) for m in MODES for loss in range(64)]
        for case, result in zip(cases, batch(self.exe,cases,TOOL), strict=True):
            m = case["profile"]
            self.assertEqual((*result["adc_fields"],result["dir_mask"],result["observe_mask"]), MODES[m])
            self.assertFalse(result["dir_mask"] & result["observe_mask"])
            self.assertEqual(result["gpo_sequence"],[r[:2] for r in case["clock"]])
            self.assertEqual(result["sdata_mode"],1)
            self.assertEqual(result["dsa_command"],case["echo"])
            self.assertEqual(result["aux_oe_n_model"],m=="idle")
            for flag in ["hardware_run","stream_authorized","manufacturing_released"]:
                self.assertFalse(result[flag])

    def test_all_echos(self):
        for loss in range(64):
            cases = [dict(vector(loss=loss),echo=i) for i in range(64)]
            result = batch(self.exe,cases,TOOL)
            self.assertEqual([i for i,r in enumerate(result) if not r["aux_oe_n_model"]], [loss ^ 63])

    def test_readback_faults(self):
        faults = []
        for mode in MODES:
            case = vector(mode)
            for j, bits in enumerate([6,8,8]):
                for bit in range(bits):
                    q = deepcopy(case)
                    q["adc"][j] ^= 1 << bit
                    faults.append(q)
        for j in range(3):
            for i, bits in enumerate([8,8,2,2]):
                for bit in range(bits):
                    q = vector()
                    q["clock"][j][i] ^= 1 << bit
                    faults.append(q)
        for stuck in [0,1,2,3]:
            q = vector()
            for row in q["clock"]:
                row[3] = stuck
            faults.append(q)
        for q, r in zip(faults,batch(self.exe,faults,TOOL),strict=True):
            self.assertTrue(r["aux_oe_n_model"],q)
            self.assertFalse(r["clock_ok"] and r["adc_ok"],q)
        alarms = [dict(vector(),alarm=n) for n in range(256)]
        for i, result in enumerate(batch(self.exe,alarms,TOOL)):
            self.assertEqual(result["clock_ok"], bool(i & 4) and bool(i & 1)
                             and not bool(i & 16) and not bool(i & 2))

    def test_bad_inputs(self):
        cases = [dict(vector(), **fields) for fields in [
            dict(half_db=-1),dict(half_db=64),dict(echo=64),dict(adc=[8,0]),
            dict(profile="unknown"),dict(alarm=True),dict(clock=[]),dict(write=True),
            dict(adc=[8,0,256]),dict(clock=[[0,0,0,4]]*3)]]
        batch(self.exe,cases,TOOL,invalid=True)

    def test_hardware_paths(self):
        for name in ["native","board"]:
            data = json.loads((BOARD / f"review/{name}.json").read_bytes())
            chips = {c["props"]["Designator"]:c for c in data["components"].values()}
            def check(ref, pins, expected):
                observed = [chips[ref]["pinInfoMap"][k]["net"] for k in pins.split()]
                self.assertEqual(observed,expected.split(),ref)
            check("U1","14 15 16 24 25 26 27","DSA_ECHO GND GND V5_IF DSA_CLK DSA_DATA DSA_LE")
            check("U2","L9 L4 L11 L2","ADC_A0 ADC_B0 ADC_A1 ADC_B1")
            check("U5","6 20 31 52 62 63","CLK_SYNC CLK_SDIO PLL2_LOCK CLK_STATUS CLK_SLEEP SYSREF_REQ")
            check("U24","2 3 4 5","F_CLK_WAKE GND CLK_SLEEP V1V8_IO")
            check("R104","1 2","CLK_SLEEP V3V3_CLK")
            check("C217","1 2","V1V8_IO GND")
            self.assertEqual(chips["U24"]["props"]["Manufacturer Part"],"74LVC1G06GW,125")
            self.assertEqual(chips["R104"]["props"]["Value"],"47000R")
            check("U20","2 3 4 5","DSA_ECHO GND F_DSA_ECHO V1V8_IO")
            check("U22","2 3 4 5","CLK_STATUS GND F_CLK_STATUS V1V8_IO")
            check("U21","1 2 7 8 9 10 15 16","DIR_A0 DIR_B0 DIR_A1 DIR_B1 AUX_OE_N GND IO1V9 V1V8_IO")
            check("U21","3 4 5 6 14 13 12 11","F_ADC_A0 F_ADC_B0 F_ADC_A1 F_ADC_B1 ADC_A0 ADC_B0 ADC_A1 ADC_B1")
            check("U6","B26 C26 D26 E26 B25 C24 D24 D25 D23 G11 H11 H9 J9",
                  "F_ADC_A0 F_ADC_B0 F_ADC_A1 F_ADC_B1 DIR_A0 DIR_B0 DIR_A1 DIR_B1 AUX_OE_N F_DSA_ECHO F_CLK_STATUS CLK_SYNC F_CLK_WAKE")
            for i, pin in zip([63,88,89,90,91,92,93,94,95,96,97],
                              "PLL2_LOCK CLK_SDIO CLK_SYNC F_CLK_WAKE CLK_STATUS AUX_OE_N DSA_ECHO DIR_A0 DIR_B0 DIR_A1 DIR_B1".split(),strict=True):
                ref = f"R{i}"
                check(ref,"1 2", pin+" "+("V3V3_CLK" if i in (63,88) else "V1V8_IO" if i==92 else "GND"))
                self.assertEqual(chips[ref]["props"]["Value"],"1000R" if i in (63,88) else "10000R")
            for i in (57,58,60,61):
                self.assertEqual(chips[f"R{i}"]["props"]["Value"],"4700R")
            for i in range(211,215):
                check(f"C{i}","1 2","IO1V9 GND" if i==212 else "V1V8_IO GND")

    def test_register_manifest(self):
        with (BOARD/"registers.csv").open(encoding="utf8") as f:
            rows = {r["field"]:r for r in csv.DictReader(f)}
        for col in ("V1_hex","V2_hex"):
            for field, expected in [("0054[1:0]",1),("0050",0x29),("0051",0x33),
                                    ("0040[5:0]",8),("0041",0),("0042",255)]:
                self.assertEqual(int(rows[field][col],16),expected)
