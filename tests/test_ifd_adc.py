"""AD9699 Rev. B field and timing regression. Every transaction below is synthetic."""
from copy import deepcopy
from fractions import Fraction
import csv
import json
import unittest

from test_ifd_clock import expected as u5_plan, synthetic as u5_fixture
from test_ifd_multiband import CARD, FS, TOOL, config
from test_ifd_session import batch, binary


# Configuration data stripped of /R/, /Q/ and delimiters, in physical lane order.
def lanes(n):
    f = 2*n
    result = []
    for lid in (0,1):
        fields = [0,0,lid,1,2-1,f-1,32-1,f-1,1,15-1,1,16-1,1,1-1,0,0]
        result.append([0,0,lid,129,f-1,31,f-1,78,47,32,0,0,0,sum(fields) % 256])
    return result


def transactions(centers):
    """Independent, single-byte bus listing. Full writes and separate reads."""
    n = len(centers)
    mode, chip, filt, guard = {1:(1,3,1,1),2:(2,4,2,2),4:(3,11,6,3)}[n]
    steps = []

    def r(a,v,m=255,t=0):
        steps.append(["r",a,m,v,t])

    def w(a,v,t=0):
        steps.append(["w",a,255,v,t])

    def pair(a,v,m=255):
        w(a,v)
        r(a,v,m)

    r(3,3,t=5000)
    for a,v in [(12,86),(13,4),(4,223),(5,0)]:
        r(a,v)
    w(0,129)
    r(0,0,129,5000)
    pair(0x571,21)
    pair(0x5b0,sum(1<<bit for bit in range(2,8)))
    for a,v,m in [(8,1,1),(2,0,3),(63,0,128),(64,63,255),(65,0,255),(66,255,255),
                  (0x18a6,0,1),(0x18e3,0,64),(0x18e6,0,255),(264,0,7),
                  (284,3,3),(286,3,3),(283,1,1),(288,0,94),(511,0,1),(1360,0,15)]:
        r(a,v,m)
    pair(768,16,147)
    pair(512,mode,47)
    pair(513,chip,15)
    for base, hz in zip((784,816,848,880),centers):
        pair(base,filt,127)
        pair(base+4,0)
        pair(base+5,0,15)
        ftw = round(Fraction((hz if hz<FS//2 else hz-FS)*2**48,FS))
        for i,b in enumerate(ftw.to_bytes(6,"little",signed=True)):
            pair(base+6+i,b)
        for a in range(base+13,base+19):
            r(a,0)
        r(base+23,0,1)
    for a,v,m in [(0x55a,1,15),(0x561,1,7),(0x56e,0,240),(0x570,255,255),
                  (0x572,0,246),(0x573,64,255),(0x578,0,31),(0x580,0,255),
                  (0x581,0,15),(0x583,0,31),(0x584,1,31)]:
        pair(a,v,m)
    for i,(v,m) in enumerate(zip([129,2*n-1,31,2*n-1,78,47],[159,255,31,255,223,255])):
        pair(0x58b+i,v,m)
    pair(0x5b2,16,119)
    pair(0x5bf,0)
    r(0x591,0,31)
    r(0x592,0,159)
    r(0x5b0,252)
    # Table 31. No read or write is inserted into the seven writes.
    w(0x571,20)
    for a,v in zip([0x1228]*2+[0x1222]*3+[0x1262]*2,[79,15,0,4,0,8,0]):
        w(a,v)
    r(0x56f,128,136,1000)
    for a,v in [(0x571,20),(0x1228,15),(0x1222,0),(0x1262,0),(0x5b0,252)]:
        r(a,v)
    r(0x5b2,16,119)
    for lid,row in enumerate(lanes(n)):
        r(0x5a0+lid,row[-1])
    pair(289,0,15)
    pair(290,0,15)
    w(288,64)
    pair(288,0,94)
    r(298,0)
    pair(768,3,147)
    w(288,4)
    w(288,0,guard)
    r(288,0,94)
    r(298,1)
    r(768,2,147)
    r(296,"table35",None)
    r(283,1,1)
    r(1391,128,136)
    return steps


def fixture(cfg):
    n = len(cfg["centers_hz"])
    prior = u5_fixture(u5_plan(n))
    t = prior[-1][1]
    data = []
    for op,a,m,v,delay in transactions(cfg["centers_hz"]):
        t += delay
        if a==296:
            v = 0x8b
        elif a==0x591:
            v = 32
        data.append([t,t+24,op,a,v])
        t += 24
    return dict(cfg,clock_trace=prior,adc_trace=data,ilas=lanes(n))


class AdcLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = binary("lnb-mcp","mcp")

    def check_rows(self,cases):
        for i in range(0,len(cases),40):
            for result in batch(self.exe,cases[i:i+40],TOOL):
                self.assertFalse(result["hardware_run"] or result["stream_authorized"]
                                 or result["manufacturing_released"])
                row = result["adc"]
                self.assertFalse(row["physical_sync_verified"] or row["hardware_run"]
                                 or row["identity_confirmed"] or row["reset_values_confirmed"])
                yield row

    def test_modes_and_two_legacy_ifs(self):
        configs = [config(hz,source="J1") for hz in [1975000000,2000000000]]
        configs += [config(*[175000000,675000000,1975000000,2575000000][:n]) for n in (1,2,4)]
        for cfg, plan in zip(configs,self.check_rows(configs),strict=True):
            self.assertEqual(plan["steps"],transactions(cfg["centers_hz"]))
            self.assertEqual(plan["expected_ilas"],lanes(len(cfg["centers_hz"])))
            self.assertEqual(plan["power_down_mask"],252)
            self.assertEqual((plan["deadline_us"],plan["min_frame_us"]),(100000,24))
            for key in ["trace_ok","ilas_ok","clock_adc_ilas_match","first_failed_index"]:
                self.assertIsNone(plan[key])
        for row in self.check_rows([fixture(c) for c in configs]):
            self.assertTrue(row["trace_ok"] and row["ilas_ok"] and row["clock_adc_ilas_match"])
            self.assertIsNone(row["first_bad_lane_octet"])

    def test_step_faults(self):
        cfg = config(1,675000000,1975000000,2575000000)
        base = fixture(cfg)
        sample = base["adc_trace"]
        faults = []
        for i,(op,a,m,v,delay) in enumerate(transactions(cfg["centers_hz"])):
            # Independent read vs write direction even when values are identical.
            faults.append((i,2,"r" if op=="w" else "w"))
            if m is not None:
                for bit in range(8):
                    if m & (1<<bit):
                        faults.append((i,4,v^(1<<bit)))
            if delay:
                faults.append((i,0,sample[i][0]-1))
        faults += [(0,0,0),(0,3,4),(3,4,0xe2),(8,0,0),(15,1,sample[15][0]+23),
                   (-1,1,100001),(-1,4,0x88)]
        for i,(_,_,op,a,v) in enumerate(sample):
            if a==0x1262 and v==8:
                faults.append((i,4,128))
        for offset in range(0,len(faults),40):
            chunk = faults[offset:offset+40]
            cases = []
            for i,j,val in chunk:
                trace = [s[:] for s in sample]
                trace[i][j] = val
                cases.append(dict(base,adc_trace=trace))
            for (i,_,_),row in zip(chunk,self.check_rows(cases),strict=True):
                self.assertFalse(row["trace_ok"])
                self.assertEqual(row["first_failed_index"],i%len(sample))
                self.assertFalse(row["clock_adc_ilas_match"])

    def test_power_clock_adc_chain(self):
        ramp = [[0,127,0,0,0,0],[5000,255,0,2900000,0,3350000],
                [95000,255,2900000,3230000,3200000,3350000],
                [105000,255,3190000,3300000,3200000,3350000]]
        for source,hz in (("J1",1975000000),("J1",2000000000),("J4",800000000)):
            raw = fixture(config(hz,source=source))
            full = dict(raw,ramp_trace=ramp)
            bad = deepcopy(full)
            bad["clock_trace"][1][1]=33
            incomplete = dict(full)
            del incomplete["ilas"]
            cases = [raw,full,bad,incomplete,dict(full,ramp_trace=ramp[:-1])]
            for row,want in zip(batch(self.exe,cases,TOOL),[None,True,False,None,False],strict=True):
                self.assertIs(row["startup_match"],want)
                self.assertFalse(row["stream_authorized"] or row["hardware_run"])

    def test_single_sysref_and_ilas(self):
        base = fixture(config(1975000000,source="J1"))
        cases = []
        for status in range(256):
            case = deepcopy(base)
            next(x for x in case["adc_trace"] if x[3]==0x128)[4]=status
            cases.append(case)
        good = set(range(8,137,16))|{128}|set(range(137,144))
        for code,row in enumerate(self.check_rows(cases)):
            self.assertEqual(row["clock_adc_ilas_match"],code in good,code)
        cases = []
        for bit in range(224):
            case = deepcopy(base)
            case["ilas"][bit//112][bit//8%14] ^= 1<<(bit%8)
            cases.append(case)
        for bit,row in enumerate(self.check_rows(cases)):
            self.assertEqual(row["first_bad_lane_octet"],[bit//112,bit//8%14])
            self.assertFalse(row["ilas_ok"] or row["clock_adc_ilas_match"])

    def test_evidence_boundaries_and_order(self):
        base = fixture(config(2000000000,source="J1"))
        t = base["adc_trace"]
        n = next(i for i,s in enumerate(t) if s[3]==0x1228)
        cases = [dict(base,adc_trace=data) for data in (
            t[:-1],t+[t[-1]],t[:n]+t[n+1:],t[:n]+[t[n+1],t[n]]+t[n+2:])]
        cases.append(dict(base,ilas=base["ilas"][::-1]))
        cases.append(dict(base,centers_hz=[1975000000]))
        bad_clock = deepcopy(base)
        bad_clock["clock_trace"][-1][4]=0
        cases.append(bad_clock)
        for row in self.check_rows(cases):
            self.assertFalse(row["clock_adc_ilas_match"])
        partial = dict(base)
        del partial["ilas"]
        row, = self.check_rows([partial])
        self.assertTrue(row["trace_ok"])
        self.assertIsNone(row["clock_adc_ilas_match"])
        missing_clock = dict(base)
        del missing_clock["clock_trace"]
        invalid = [missing_clock,dict(base,adc_trace=[]),dict(base,adc_trace=t*2),
                   dict(base,ilas=[[0]*14]),dict(base,ilas=[[0]*14,[256]*14])]
        for j,x in enumerate([-1,1.1,"cmd",8192,256]):
            err = deepcopy(base)
            err["adc_trace"][0][j]=x
            invalid.append(err)
        batch(self.exe,invalid,TOOL,invalid=True)

    def test_adc_pin_and_register_contract(self):
        for view in ("board","native"):
            parts = json.loads((CARD/"review"/(view+".json")).read_bytes())["components"]
            device = {v["props"]["Designator"]:v["pinInfoMap"] for v in parts.values()}
            for lane in range(8):
                for side,pol in (("N","P"),("P","N")):
                    pin = device["U2"][side+str(11-lane)]
                    self.assertEqual(pin["net"],f"TX{lane}_{pol}" if lane<2 else "")
            for pin,net in (("L8","ADC_PDWN"),("L5","ADC_CS_N"),("L6","ADC_SCLK"),("L7","ADC_SDIO")):
                self.assertEqual(device["U2"][pin]["net"],net)
            self.assertEqual(device["U16"]["8"]["net"],"F_ADC_WRITE")
        with (CARD/"registers.csv").open(encoding="utf8") as f:
            rows = [r for r in csv.DictReader(f) if r["device"]=="AD9699"]
        for key in ("V1_hex","V2_hex"):
            fields = {r["field"]:r[key] for r in rows}
            self.assertEqual([int(fields[k],16) for k in ("05B0","05B2","0573")],[252,16,64])
            self.assertEqual([int(x,16) for x in fields["1262 pulse"].split()],[8,0])
