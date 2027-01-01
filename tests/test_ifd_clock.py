"""HMC7044B Rev. 0. Synthetic SPI/pin evidence, independent mode and net checks."""
import json
import math
import unittest
from fractions import Fraction

from test_ifd_multiband import CARD, TOOL, config
from test_ifd_session import batch, binary


def expected(n):
    # Tables 23, 29..34, 49..61, 70, 73..76 and 78. All clocks muted
    # through restart, phase acquisition and channel-enable verification.
    div = {1:1024, 2:2048, 4:3072}[n]
    rows = [["sleep",None,3,2,0]]

    def program(a,v,m=255,delay=0):
        rows.append(["program_read",a,m,v,delay])

    def read(a,v,m=255,delay=0):
        rows.append(["read" if a is not None else "pins",a,m,v,delay])

    for a,v in [(4,0),(1,8),(84,1)]:
        rows.append(["cold_write",a,255,v,0])
    read(4,0,127)
    read(1,8,223)
    read(84,1,3)
    read(72,9,31)
    read(82,0,1)
    for base in range(200,340,10):
        program(base, 0, 239)
    for a,v in zip([159,160,165,168,176],[77,223,6,6,4]):
        program(a,v)
    program(3,0,1)
    read(4,0,127)
    rows.extend([["sleep",None,3,2,0],["sleep",None,3,1,0]])
    read(72,9,31,20)
    read(82,0,1)
    read(3,0,1)
    for part in (0x045201,0x045203):
        if part & 2:
            program(7,1,1)
        for a,v in enumerate(part.to_bytes(3,"little"),120):
            read(a,v)
    for a in [70,71,73,80,81,83]:
        program(a,0,1)
    program(5,0)
    for a in range(10,14):
        program(a,0,1)
    program(14,5,31)
    for a in range(57,60):
        program(a,0,1)
    program(3,32+8+4+2,63)
    for a,(v,m) in enumerate([(1,1),(1,255),(0,15),(118,255),(0,255),(15,15)],50):
        program(a,v,m)
    program(90,7,7)
    program(91,2,7)
    program(92,div%256)
    program(93,div//256,15)
    channels = [1,div,12 if n==4 else 16,div]
    for i,base in enumerate(range(200,340,10)):
        # The individual enables are already clear.
        if i<4:
            d = channels[i]
            program(base+1,d%256)
            program(base+2,d//256,15)
            program(base+3,0,31)
            program(base+4,0,31)
            program(base+7,0,3)
            program(base+8,16 if i else 1,251)
            program(base,128+64+1,239)
    for a,b,pins in [(129,127,2),(125,131,1),(41,51,None)]:
        program(80,a)
        program(81,b)
        if pins:
            read(None,pins,3)
    rows.append(["sleep",None,3,1,0])
    program(4,3,127)
    program(1,10,223,10000)
    program(1,8,223)
    read(142,0,128)
    read(125,1,1)
    read(None,1,1)
    read(145,2,31)
    program(1,136,223)
    program(1,8,223)
    read(145,2,31,math.ceil(6*div/2950))
    read(125,5,23)
    read(None,3,3)
    read(4,3,127)
    for base in range(200,340,10):
        read(base,193 if base<240 else 0,239)
    read(72,9,31)
    read(82,0,1)
    read(3,46,63)
    rows.append(["sleep",None,3,1,0])
    program(1,0,223)
    read(125,5,23)
    read(None,3,3)
    return rows


def timing(steps):
    limits = [0,32,64,96,192,192,192]
    return [[24*(0 if op in ("sleep","pins") else (2+(mask!=255) if op=="program_read" else 1)),
             limits[i] if i<len(limits) else 100000]
            for i,(op,_,mask,_,_) in enumerate(steps)]


def synthetic(steps):
    t = 0
    data = []
    for (op,addr,mask,value,delay),(duration,_) in zip(steps,timing(steps),strict=True):
        t += delay
        # Nonzero unrelated bits must survive a masked comparison.
        end = t + duration + (2 if data else 0)
        data.append([t,end,op,addr,value if addr is None else value | (255-mask)])
        t = end
    return data


class Clock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = binary("lnb-mcp","mcp")

    def test_profiles(self):
        for n in [1,2,4]:
            plan = expected(n)
            c = config(*[1900000000+i*50000000 for i in range(n)],source="J1")
            t = synthetic(plan)
            plain,replay = batch(self.exe,[c,dict(c,clock_trace=t)],TOOL)
            self.assertIsNone(plain["clock"]["trace_ok"])
            self.assertEqual(plain["clock"]["steps"],plan)
            self.assertEqual(plain["clock"]["timing_us"],timing(plan))
            self.assertEqual(plain["clock"]["trace_format"],4)
            self.assertIs(plain["clock"]["pll1_requested"],False)
            self.assertTrue(replay["clock"]["trace_ok"])
            self.assertIsNone(replay["clock"]["first_failed_index"])
            self.assertEqual(replay["clock"]["deadline_us"],100000)
            self.assertEqual(replay["clock"]["sysref"],"continuous_lvds")
            self.assertFalse(any(replay["clock"][k] for k in
                                 ("expansion_enabled","power_verified","termination_verified")))
            self.assertFalse(replay["stream_authorized"] or replay["hardware_run"])

    def test_resistive_load_grid(self):
        result, = batch(self.exe,[config(1975000000,source="J1")],TOOL)
        load = result["clock"]["adc_rx"]
        self.assertEqual((load["SR_ADC"],load["SYNCB"],load["side"]),("R102","R103","bottom"))
        self.assertEqual((load["nominal_ohm"],load["typical_input_ohm"]),(100,18000))
        rows = load["resistive_gamma_grid"]
        self.assertEqual([(z,r) for z,r,_,_ in rows],
                         [(z,r) for z in (90,100,110) for r in (99,100,101)])
        for z,r,num,den in rows:
            equivalent = 1/(Fraction(1,18000)+Fraction(1,r))
            self.assertGreater(den,0)
            gamma = Fraction(num,den)
            self.assertEqual(gamma,(equivalent-z)/(equivalent+z))
            self.assertLess(abs(gamma),Fraction(8 if z==100 else 56,1000))
        self.assertFalse(result["clock"]["termination_verified"])

    def test_fresh_pg_and_voltage_intervals(self):
        start = [[0,127,0,0,0,0],[900,127,0,2600000,0,3300000],
                 [1000,255,2600000,2800000,3190000,3330000],
                 [91000,255,2800000,3250000,3200000,3340000],[101000,255,3135000,3465000,3135000,3465000]]
        cfg = config(1975000000,source="J1")
        plain,ok = batch(self.exe,[cfg,dict(cfg,ramp_trace=start)],TOOL)
        self.assertIsNone(plain["clock"]["ramp"]["trace_ok"])
        self.assertIsNone(ok["startup_match"])
        r = ok["clock"]["ramp"]
        self.assertTrue(r["trace_ok"])
        self.assertFalse(r["hardware_reset_released"] or ok["clock"]["power_verified"])
        self.assertEqual((r["proposed_release_us"],r["pg_hold_us"],r["stable_us"],
                          r["deadline_us"]),(101000,100000,10000,200000))
        self.assertEqual(r["u5_all_functions_pin_max_ma"],[225,250,37,500,125,80,80,500,500])
        self.assertEqual((r["u5_sum_of_separate_maxima_ma"],r["u19_rated_ma"]),(2297,1000))
        self.assertIsNone(r["four_output_worst_case_ma"])
        self.assertEqual((r["ramp_format"],r["u19_vco_pin_max_ma"],
                          r["u8_ch3_other_pin_sum_ma"],r["u8_ch3_nameplate_ma"]),(2,225,2072,4000))
        self.assertEqual(r["u8_ch3_subtotal_ua"],sum(r["u5_all_functions_pin_max_ma"][1:])*1000
                         + 483900 + 33500 + 996 + 62570)
        self.assertIsNone(r["u8_ch3_total_max_ma"])
        swapped = [row[:2]+row[4:]+row[2:4] for row in start]
        for good in (start,swapped):
            early = [row[:] for row in good]
            early[3][4 if good is start else 2] = 3134999
            a,b = batch(self.exe,[dict(cfg,ramp_trace=rows) for rows in [good,early]],TOOL)
            self.assertTrue(a["clock"]["ramp"]["trace_ok"])
            self.assertEqual(b["clock"]["ramp"]["first_failed_index"],3)
        # Every status combination at reset entry and the release point.
        for i,want in ((0,127),(4,255)):
            cases = []
            for flags in range(256):
                rows = [r[:] for r in start]
                rows[i][1] = flags
                cases.append(dict(cfg,ramp_trace=rows))
            for j,res in enumerate(batch(self.exe,cases,TOOL)):
                self.assertEqual(res["clock"]["ramp"]["trace_ok"],j==want)
        faults = [(0,0,1),(1,0,1000),(2,1,127),(3,1,127),(3,0,91001),
                  (4,0,100999),(4,0,200001),(4,2,3134999),(4,3,3465001),
                  (4,4,3134999),(4,5,3465001),(3,5,3465001),(3,4,3350000),
                  (3,3,3465001),(3,2,3300000),(4,0,2**64-1)]
        cases = []
        for i,k,v in faults:
            rows = [r[:] for r in start]
            rows[i][k] = v
            cases.append(dict(cfg,ramp_trace=rows))
        for fault in ([102000,255,3134999,3250000,3200000,3350000],
                      [102000,255,3200000,3350000,3134999,3250000],
                      [102000,127,3200000,3250000,3200000,3350000]):
            cases.append(dict(cfg,ramp_trace=start+[fault,[120000,255,3200000,3300000,3200000,3350000]]))
        for res in batch(self.exe,cases,TOOL):
            self.assertFalse(res["startup_match"])
            self.assertIsNone(res["clock"]["ramp"]["proposed_release_us"])
        bad = [[],start*52,[row[:4] for row in start],[[0,127,0]],[[0,127,-1,0,0,0]],
               [[0,256,0,0,0,0]],[[0,127,0,2**32,0,0]],[[0,127,0,0,0,2**32]]]
        batch(self.exe,[dict(cfg,ramp_trace=t) for t in bad],TOOL,invalid=True)

    def test_fault_is_localized(self):
        steps = expected(4)
        t = synthetic(steps)
        faults = []
        for i,(_,addr,mask,v,delay) in enumerate(steps):
            for bit in range(8):
                if mask & (1<<bit):
                    faults.append((i,4,t[i][4] ^ (1<<bit)))
            if delay:
                faults.append((i,0,t[i][0]-1))
        for i,(duration,latest) in enumerate(timing(steps)):
            if duration:
                faults.append((i,1,t[i][0]+duration-1))
                faults.append((i,2,"read" if t[i][2]!="read" else "cold_write"))
            if latest < 100000:
                faults.append((i,1,latest+1))
        faults.extend([(1,3,5),(3,3,5),(2,0,9),(2,1,9),(len(t)-1,1,100001),
                       (len(t)-1,4,7)])
        c = config(10,20,30,40)
        for start in range(0,len(faults),64):
            chunk = faults[start:start+64]
            cases = []
            for i,j,value in chunk:
                data = [row[:] for row in t]
                data[i][j] = value
                cases.append(dict(c,clock_trace=data))
            for (i,_,_),result in zip(chunk,batch(self.exe,cases,TOOL),strict=True):
                self.assertFalse(result["clock"]["trace_ok"])
                self.assertEqual(result["clock"]["first_failed_index"],i)
                self.assertFalse(result["stream_authorized"])

    def test_pll1_interlock(self):
        plan = expected(1)
        cfg = config(1975000000,source="J1")
        self.assertEqual(len(plan),139)
        checks = [i for i,row in enumerate(plan) if row[1]==3]
        self.assertEqual([plan[i][:4] for i in checks],[
            ["program_read",3,1,0],["read",3,1,0],
            ["program_read",3,63,46],["read",3,63,46]])
        wake = plan.index(["sleep",None,3,1,0])
        off,awake,select,last = checks
        self.assertTrue(off<wake<awake<select<last<plan.index(["program_read",1,223,0,0]))
        # Format 3 programmed the five fixes and PLL1 after waking, with
        # neither of the new readbacks. Rejection must include 137-row inputs.
        old = plan[:off-5]+plan[off+1:awake]+plan[off-5:off+1]+plan[awake+1:last]+plan[last+1:]
        self.assertEqual(len(old),137)
        batch(self.exe,[dict(cfg,clock_trace=synthetic(old))],TOOL,invalid=True)
        for i in checks:
            trace = synthetic(plan)
            trace[i][4] |= 1
            res, = batch(self.exe,[dict(cfg,clock_trace=trace)],TOOL)
            self.assertEqual(res["clock"]["first_failed_index"],i)
            self.assertFalse(res["startup_match"] or res["stream_authorized"])

    def test_gpio3(self):
        cfg = config(1975000000,source="J1")
        trace = synthetic(expected(1))
        self.assertLessEqual(len(trace),160)
        for i,(_,_,action,_,level) in enumerate(trace):
            if action!="sleep":
                continue
            for bad in (0,1,2,3,4+level,255):
                if bad==level:
                    continue
                t = [row[:] for row in trace]
                t[i][4]=bad
                res, = batch(self.exe,[dict(cfg,clock_trace=t)],TOOL)
                self.assertFalse(res["startup_match"])
                self.assertEqual(res["clock"]["first_failed_index"],i)
                self.assertFalse(res["clock"]["sleep_feedback_on_fpga"])
        # Design envelope, not a report of measured leakage or pad swing.
        for r in [47000*Fraction(99,100)**2,47000*Fraction(101,100)**2]:
            self.assertGreater(3135-20*r/1000,1220)
            self.assertLess(3465000/r+20,100)
        for bank in (1710,1890):
            for gate in (1710,1890):
                self.assertGreaterEqual(100*(bank-450)-65*gate,3150)
                self.assertGreaterEqual(35*gate-45000,14850)

    def test_trace_input(self):
        t = synthetic(expected(1))
        bad = [None,[],t[:-1],t+t[:1],[[0,0]]+t[1:],
               [[0,24,4,0]]+t[1:],[[0,24,"read",None,0]]+t[1:],
               [[0,24,"read",8192,0]]+t[1:],[[0,24,"pins",4,0]]+t[1:]]
        for v in [True, 1.5, -1, 256, None]:
            bad.append([[0,24,"cold_write",4,v]]+t[1:])
        batch(self.exe,[dict(config(8),clock_trace=x) for x in bad],TOOL,invalid=True)

    def test_receivers(self):
        parts = json.loads((CARD/"review/native.json").read_bytes())["components"]
        def ends(name):
            return sorted((c["props"]["Designator"],str(k)) for c in parts.values()
                          for k,p in c["pinInfoMap"].items() if p.get("net")==name)
        for name,a,b,p,q in [("SR_ADC", "U5","U2",("3","4"),("F7","F8")),
                             ("SR_FPGA","U5","U6",("13","14"),("AC19","AD19")),
                             ("SYNCB","U6","U2",("Y17","AA17"),("N13","P13"))]:
            for s,i,j in zip("PN",p,q):
                required = [(a,i),(b,j)]
                if name!="SR_FPGA":
                    required.append(("R102" if name=="SR_ADC" else "R103",
                                     "2" if s=="P" else "1"))
                self.assertEqual(ends(name+"_"+s),sorted(required))
        xdc = (CARD/"fpga/board.xdc").read_text("utf8")
        self.assertEqual([s for s in xdc.splitlines() if "DIFF_TERM_ADV" in s],
                         ["set_property DIFF_TERM_ADV TERM_100 [get_ports {SR_FPGA_P}]"])
