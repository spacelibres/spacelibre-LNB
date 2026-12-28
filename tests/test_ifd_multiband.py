"""AD9699 profile and two-input RF routing checks. No samples from hardware."""
from fractions import Fraction
from pathlib import Path
import cmath
import csv
import json
import math
import unittest

from test_ifd_session import binary, batch

CARD = Path(__file__).resolve().parents[1] / "hardware/ifd/adi"
TOOL = "lnb_ifd_multiband"
FS = 2_950_000_000


def config(*centers, source="J4"):
    return dict(source=source, centers_hz=list(centers))


class Multiband(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = binary("lnb-mcp", "mcp")

    def test_frequencies_and_jesd(self):
        cases = [config(i) for i in [1,FS//2-1,FS//2+1,FS-1,*range(1,FS,18210981)]]
        for source in ["J1","J4"]:
            for n in [1,2,4]:
                cases.append(config(*[1_875_000_000+i*65_000_000 for i in range(n)],source=source))
        answers = batch(self.exe,cases,TOOL)
        for cfg, ans in zip(cases,answers,strict=True):
            centers = cfg["centers_hz"]
            n = len(centers)
            mode,chip,fil,d = {1:(1,3,1,8),2:(2,4,2,16),4:(3,11,6,24)}[n]
            self.assertEqual(ans["sel_lnb"],cfg["source"]=="J1")
            self.assertEqual(ans["external_preselector"],cfg["source"]=="J4")
            self.assertEqual((ans["chip_mode_low6"],ans["chip_decimation_low4"]),(mode,chip))
            self.assertEqual(ans["ticks_per_sample"],d)
            self.assertTrue(ans["requires_new_epoch"])
            self.assertFalse(any(ans[k] for k in ("hardware_run","stream_authorized","manufacturing_released")))
            rate = Fraction(FS,d)
            link = ans["jesd"]
            self.assertEqual([link[k] for k in ("L","M","F","S","K","HD","NP")],[2,2*n,2*n,1,32,0,16])
            self.assertEqual(Fraction(*ans["iq_hz"]),rate)
            self.assertEqual(Fraction(*ans["payload_bytes_per_second"]),4*n*rate)
            lane = Fraction(*link["lane_bits_per_second"])
            self.assertEqual(lane, rate*link["F"]*10)
            self.assertEqual(lane/40,Fraction(FS,ans["gt_ref_divider"]))
            self.assertEqual(rate/128,Fraction(FS,ans["sysref_divider"]))
            for j,(r,f) in enumerate(zip(ans["ddcs"],centers,strict=True)):
                actual = int.from_bytes(r["ftw_le"],"little")
                self.assertLessEqual(abs(Fraction(actual*FS,2**48)-f),Fraction(FS,2**49))
                self.assertEqual(r["control_low7"],fil)
                self.assertEqual(r["control_address"],[0x310,0x330,0x350,0x370][j])
                self.assertEqual(r["ftw_address"],[0x316,0x336,0x356,0x376][j])

    def test_existing_lnb_codes(self):
        cases = [config(hz,source="J1") for hz in [1975000000,2000000000]]
        self.assertEqual([bytes(r["ddcs"][0]["ftw_le"]).hex() for r in batch(self.exe,cases,TOOL)],
                         ["e2a4eecb63ab","8793ba2f8fad"])

    def test_one_real_input_four_signed_offsets(self):
        # Synthetic coherent tones, no ADC or filter model. Check the sign on
        # both sides of Fs/2 and the association between each FTW and its I/Q.
        centers = [175_000_000, 675_000_000, 1_975_000_000, 2_575_000_000]
        shifts = [5_000_000, -10_000_000, 15_000_000, -20_000_000]
        cfg, = batch(self.exe, [config(*centers)], TOOL)
        periods = range(590)  # one 5 MHz bin
        tones = [math.tau * (f + df) / FS for f, df in zip(centers, shifts, strict=True)]
        samples = [sum(a * math.cos(w*i) for a, w in enumerate(tones, 1)) / 16
                   for i in periods]
        for index, (ddc, df) in enumerate(zip(cfg["ddcs"], shifts, strict=True), 1):
            phase = math.tau * int.from_bytes(ddc["ftw_le"], "little") / 2**48
            mixed = [x * cmath.exp(-1j * phase * i) for i, x in enumerate(samples)]
            for sign in (1, -1):
                kernel = -1j * math.tau * sign * df / FS
                bin_value = sum(x * cmath.exp(kernel*i) for i, x in enumerate(mixed))
                self.assertAlmostEqual(abs(bin_value) / len(samples),
                                       index / 32 if sign == 1 else 0, places=10)

    def test_rejected_requests(self):
        bad = [config(), config(1,2,3), config(1,2,3,4,5), config(10,10),
               config(1,2,3,FS-2),config(0),config(FS),config(FS//2),config(-1),
               config(1,source="J1"),config(2125000001,source="J1"),config(1,source="J2"),
               config(True),config(1.5),dict(config(2),write=True)]
        batch(self.exe,bad,TOOL,invalid=True)

    def test_expansion_wiring(self):
        with (CARD / "expansion.csv").open(encoding="utf8", newline="") as stream:
            mapping = list(csv.DictReader(stream))
        self.assertEqual([(m["connector"], int(m["pin"])) for m in mapping],
                         [(j, i) for j in ("J5", "J6", "J7") for i in range(1, 25)])
        for file in ["native","board"]:
            data = json.loads((CARD/f"review/{file}.json").read_bytes())
            chips = {p["props"]["Designator"]:p for p in data["components"].values()}
            def net(ref,pin):
                return chips[ref]["pinInfoMap"][str(pin)]["net"]
            def row(ref,n):
                return [net(ref,i) for i in range(1,n+1)]
            for m in mapping:
                name = net(m["connector"], m["pin"])
                self.assertEqual(name, m["net"])
                if name == "GND":
                    self.assertEqual((m["direction"], m["endpoint"]), ("return", ""))
                    continue
                self.assertEqual(net(*m["endpoint"].split(".")), name)
                self.assertEqual(m["direction"], "bidirectional" if m["connector"] == "J7"
                                 else "input" if name.startswith("XREF") else "output")
            self.assertEqual(chips["U23"]["props"]["Manufacturer Part"],"ADG918BRMZ")
            self.assertEqual(row("U23",8),"V1V8_IO SEL_LNB GND IF_MUX RF_AC GND GND IF_PRE".split())
            self.assertEqual(net("U6","K10"),"SEL_LNB")
            self.assertEqual(row("R98",2),["SEL_LNB","V1V8_IO"])
            self.assertEqual(row("C216",2),["V1V8_IO","GND"])
            self.assertEqual(row("J4",5),["RF_EXT"]+["GND"]*4)
            self.assertEqual(row("J1",5),["IF_IN"]+["GND"]*4)
            self.assertEqual(row("FL1",4),["IF_IN","GND","IF_PRE","GND"])
            self.assertEqual(row("C1",2),["IF_MUX","DSA_IN"])
            self.assertEqual(row("C215",2),["RF_EXT","RF_AC"])
            for num in (5,6,7):
                self.assertEqual(chips[f"J{num}"]["props"]["Manufacturer Part"],"FPC-05F-24PH15")
            for port, groups in [(5,[(22,"XCLK5"),(24,"XCLK4"),(27,"XCLK6"),(29,"XCLK7"),
                                     (33,"XREF3"),(36,"XREF1"),(39,"XREF0")]),
                                 (6,[(42,"XREF2"),(44,"XOSC1"),(53,"XCLK9"),(55,"XCLK8"),
                                     (58,"XCLK10"),(60,"XCLK11"),(64,"XCLK13"),(66,"XCLK12")])]:
                signals = []
                for pin,label in groups:
                    pair = [label+"_P",label+"_N"]
                    self.assertEqual([net("U5",pin),net("U5",pin+1)],pair)
                    signals.extend(pair+["GND"])
                expected = ["GND"]+signals+["GND"]*2 if port==5 else signals[::-1]
                self.assertEqual(row(f"J{port}",24),expected)
            balls = "J26 J25 L25 G26 G25 G24 F25 F24 E25 E23 J24 F22".split()
            for i,k in enumerate(balls):
                self.assertEqual(net("J7",2*i+1),f"XIO{i}")
                self.assertEqual(net("U6",k),f"XIO{i}")
                self.assertEqual(net("J7",2*i+2),"GND")
            self.assertEqual(net("U5",35),"GND")
            self.assertFalse(net("U5",32))
