"""A4 control-path regression with synthetic signal observations, never bench data."""
from pathlib import Path
import json
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
VALID = 8192 | 4 | 16 | 32 | 64 | 128 | 1024 | 2048
# Synthetic readbacks, DS13086 + ST CMSIS U585 bit positions.
NORMAL = [31 << 16, 2 | 2 << 2, 0, 0, 1, 1, 0, 0, 2**32-1, 0]
LIMITS = [10, 10, 10, 5]
COLD = [[0,153],[0,24],[259,0],[555,11],[559,39],[776,2],[777,51],
        [778,72],[781,9],[782,9],[768,31],[768,11]]


def event(t, op=3, slot=0, reserved=0, flags=VALID, status=1, sync=None, inject=None):
    return [t, op, slot, reserved, flags, status, sync, inject]


def startup(slot=4, flags=VALID):
    return [event(0, 1, slot, 0, flags)] + [
        event(i, flags=flags, sync=1 if i == 8 else None) for i in range(1, 9)]


class ReceiverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = subprocess.check_output(["cargo","build","--locked","--features","mcp",
                    "--bin","lnb-mcp","--message-format=json"],cwd=ROOT,text=True)
        cls.exe = next(x["executable"] for x in map(json.loads, build.splitlines())
                       if x.get("executable") and x["target"]["name"]=="lnb-mcp")

    def simulate(self, steps, limits=LIMITS, invalid=False, **extra):
        if not extra.pop("omit_clocks", False):
            extra.setdefault("clocks", [NORMAL] * len(steps))
        if not extra.pop("omit_timer", False):
            ticks = [(step[0]*25) % 2**64 for step in steps]
            extra.setdefault("tim2", [[t >> 32,t % 2**32,t >> 32,0] for t in ticks])
        req = [
            dict(id=1,method="initialize",params=dict(protocolVersion="2025-06-18",
                capabilities={},clientInfo=dict(name="a4",version="test"))),
            dict(method="notifications/initialized"),
            dict(id=2,method="tools/call",params=dict(name="lnb_receiver",
                 arguments=dict(steps=steps,limits_us=limits,**extra)))]
        lines = "".join(json.dumps(dict(jsonrpc="2.0",**v))+"\n" for v in req)
        r = subprocess.run([self.exe],input=lines,text=True,cwd=ROOT,
                           capture_output=True,check=True,timeout=10)
        self.assertEqual(r.stderr, "")
        reply = json.loads(r.stdout.splitlines()[-1])
        if invalid:
            self.assertEqual(reply["error"]["code"],-32602)
            return
        result = json.loads(reply["result"]["content"][0]["text"])["result"]
        self.assertIs(result["hardware_run"], False)
        self.assertEqual(len(steps), len(result["trace"]))
        phases = "Off Power Enable Lock Settle Arm Stream External Fault Feed".split()
        reasons = ("None Command Permission Ownership Supply Reference Clock Bus Timeout "
                   "LockLost Sampling Interruption Inhibit Overflow").split()
        slot = 0
        for step, row in zip(steps, result["trace"]):
            state = row["phase"]
            if state=="Off" or (step[1] in (1,2) and state in ("Power","Enable")):
                slot = step[2]
            flags = (int(state not in ("Off","Fault")) |
                     (int(state in ("Enable","Lock","Settle","Arm","Stream"))<<1) |
                     (int(state not in ("Settle","Arm","Stream"))<<2) |
                     (int(state not in ("Fault","Off","Power"))<<3) |
                     (int(state=="Stream")<<4) | (int(bool(step[4]&32))<<5))
            self.assertEqual(row["status"],[1,phases.index(state),reasons.index(row["reason"]),
                             slot,flags,*row["epoch"].to_bytes(8,"little")])
            for i, name in enumerate(["rf_req","on","mute","reference_feed","accept","j4_valid"]):
                self.assertEqual(row[name],bool(flags & (1<<i)))
            if state in ("Fault","Off"):
                self.assertEqual(row["actions"],[["allow",False],["mute",True],["rx",False],
                                   ["pull_low",False],["power",False]])
        return result["trace"]

    def test_all_channels_and_supply_codes(self):
        for slot in range(1,9):
            for out2 in (0,1):
                rows = self.simulate(startup(slot,VALID | 2*out2))
                self.assertEqual([x["phase"] for x in rows],
                    "Power Feed Enable Lock Lock Settle Arm Arm Stream".split())
                self.assertTrue(all(x["j4_valid"] for x in rows))
                self.assertEqual(rows[2]["writes"],COLD)
                n = (10825 + (slot-1)*250 - 1975)//50
                tune = [[259,1],[590,1],[524,1],[526,4],[513,n//256],[512,n%256]]
                self.assertEqual(rows[3]["writes"],tune)
                self.assertEqual(rows[3]["reads"][-6:],tune)
                self.assertEqual(rows[6]["actions"][-1],["arm",1])
                self.assertFalse(any(["arm",1] in x["actions"] for x in rows[7:]))
                self.assertEqual(rows[-1]["actions"][-1],["allow",True])

    def test_faults_latch_until_stop(self):
        for mask,why in [(1,"Permission"),(4,"Permission"),(8,"Ownership"),(16,"Supply"),
                (32,"Reference"),(8192,"Reference"),(64,"Clock"),(128,"LockLost"),(256,"LockLost"),
                (512,"Interruption"),(1024,"Sampling"),(2048,"Sampling"),(4096,"Inhibit")]:
            r = self.simulate(startup()+[event(9,flags=VALID^mask),event(10,1,4),
                              event(11,0),event(12,1,6)])
            self.assertEqual([x["reason"] for x in r[-4:]],[why,why,"None","None"])
            self.assertEqual(r[-1]["epoch"],2)
        for status,why in [(None,"Bus"),(254,"LockLost"),(0,"LockLost"),(255,"None")]:
            r = self.simulate(startup()+[event(9,status=status)])
            self.assertEqual(r[-1]["reason"],why)

    def test_clock_sequence(self):
        result = subprocess.run(["cargo","test","--locked","--lib",
                                 "clock::tests::startup_stops_on_first_failure","--","--exact"],
                                cwd=ROOT, text=True, capture_output=True, check=True)
        self.assertIn("1 passed",result.stdout)

    def test_clock_loss_and_switchback(self):
        for step in (event(0,1,4), event(0,2,flags=VALID|8)):
            r = self.simulate([step],omit_clocks=True)[0]
            self.assertEqual((r["reason"],r["mcu_clock_valid"],r["rf_req"]),("Clock",None,False))
        # Flip each constrained bit individually during streaming. Invalid
        # evidence must revoke samples while J4 can independently stay valid.
        cases = [None]
        for column, bits in enumerate([range(16,21),range(4),range(7),[10],[0],
                                       [0,1,3,4,5,6],[0,1,2,14,16],range(16),range(32),[0]]):
            for bit in bits:
                bad = NORMAL.copy()
                bad[column] ^= 1 << bit
                cases.append(bad)
        for bad in cases:
            rows = startup()+[event(9),event(10)]
            a,b = self.simulate(rows,clocks=[NORMAL]*len(startup())+[bad,NORMAL])[-2:]
            self.assertEqual((a["reason"],b["reason"]),("Clock","Clock"),bad)
            self.assertFalse(a["accept"] or a["writes"] or a["rf_req"])
            self.assertIs(a["mcu_clock_valid"],None if bad is None else False)
            self.assertTrue(a["j4_valid"] and b["mcu_clock_valid"])
        ok = NORMAL.copy()
        ok[0] |= 1
        ok[1] |= 1 << 16
        self.assertTrue(self.simulate(startup(),clocks=[ok]*len(startup()))[-1]["accept"])
        for invalid in ([],[NORMAL[:-1]],[NORMAL[:-1]+[2]],[[1<<32]+NORMAL[1:]]):
            self.simulate([event(0)],clocks=invalid,invalid=True)
        self.assertEqual(3*25_000_000,750*100_000)
        self.assertNotEqual(25_000_000,750*33_333)

    def test_register_faults(self):
        for i, regs in [(2,[4,5,256,257,258,259,523,532,558,*[q[0] for q in COLD[3:]]]),
                        (3,[259,590,524,526,513,512]),(7,[259,590])]:
            for address in regs:
                rows = startup()[:i+1]
                rows[-1][-1]=address
                self.assertEqual(self.simulate(rows)[-1]["reason"],"Bus")
        for i,address in [(2,0),(2,0x22b),(3,0x103),(3,0x201),(3,0x200)]:
            rows = startup()[:i+1]
            rows[-1][-1]=2048+address
            r = self.simulate(rows)[-1]
            self.assertEqual((r["reason"],r["writes"][-1][0]),("Bus",address))

    def test_reference_sequencing_and_ownership(self):
        # A warm tune never resets G1. Stop turns off only the RF and the U2 feed.
        steps = startup()+[event(9,1,6)]+[event(t) for t in range(10,14)]
        r = self.simulate(steps+[event(14,sync=1),event(15,sync=2),event(16,0),
                            event(17,flags=32),event(18,1,6),event(19),event(20)])
        self.assertEqual([x["phase"] for x in r[9:]],
                         "Enable Lock Lock Settle Arm Arm Stream Off Off Power Feed Enable".split())
        self.assertTrue(all(x["j4_valid"] for x in r))
        self.assertEqual(r[10]["writes"][-1],[512,202])
        self.assertFalse(r[9]["writes"])
        self.assertEqual(r[-1]["writes"],COLD)
        self.assertEqual(r[-1]["epoch"],3)
        r = self.simulate(startup()+[event(9,1,5,flags=VALID|256)])
        self.assertEqual(r[-1]["reason"],"LockLost")
        ext = self.simulate([event(0,2,flags=VALID|8),event(1,flags=VALID|8),
                             event(2,flags=VALID|8),event(3)])
        self.assertEqual(ext[2]["phase"],"External")
        self.assertFalse(any(x["writes"] or x["reads"] or x["accept"] for x in ext))
        self.assertEqual(ext[-1]["reason"],"Ownership")
        waiting=self.simulate(startup()[:2]+[event(2,flags=VALID^8192),event(3)])
        self.assertEqual(waiting[2]["phase"],"Feed")
        self.assertFalse(waiting[2]["writes"])
        self.assertEqual(waiting[-1]["writes"],COLD)

    def test_freshness(self):
        for t in (7,8,14):
            self.assertEqual(self.simulate(startup()+[event(t)])[-1]["reason"],"Interruption")
        for n in (1,2,3,4,6,7):
            rows = startup()[:n]+[event(n+4,flags=VALID^16 if n==1 else VALID^8192 if n==2 else VALID^64 if n==3 else
                      VALID^128 if n==4 else VALID^1024 if n==6 else VALID)]
            rows.append(event(n+9))
            self.assertEqual(self.simulate(rows)[-1]["reason"],"Timeout")
        for i in (0,1,2,3,4,5,6):
            rows = startup()[:i+1]
            rows[-1][6]=1
            self.assertEqual(self.simulate(rows)[-1]["reason"],"Sampling")
        rows=startup()[:5]+[event(5,status=0),event(6),event(7)]
        self.assertEqual([r["phase"] for r in self.simulate(rows)[-3:]],["Lock","Lock","Settle"])

    def test_control_reset_never_restores_lock(self):
        rows = self.simulate(startup()+[event(9,sync=43)],last_epoch=42)
        self.assertEqual(rows[2]["writes"],COLD)
        self.assertEqual([r["phase"] for r in rows[-2:]],["Arm","Stream"])
        self.assertEqual(rows[-1]["epoch"],43)
        row = self.simulate(startup()[:1],last_epoch=2**64-1)[0]
        self.assertEqual(row["reason"],"Overflow")
        self.assertFalse(row["rf_req"])

    def test_capture_chain(self):
        def block(i, epoch=1, offset=0, delayed=0, valid=1):
            return [i*100,100,900+i*100+delayed,epoch,i*250000+offset,250000,20000,valid]
        blocks = [None]*7 + [block(0),block(1),block(2),block(3,offset=-1000000),
                             block(4),block(5,delayed=1),block(6,epoch=0),
                             block(7,valid=0),block(8),block(9)]
        steps = startup()+[event(t) for t in range(9,16)]+[event(16,status=0)]
        r = self.simulate(steps,blocks=blocks)
        states = "Invalid Acquire Track Slip Acquire Gap Invalid Invalid Acquire Invalid".split()
        for row, state in zip(r[7:],states,strict=True):
            self.assertEqual(row["block"],dict(state=state,join_previous=state=="Track",
                             candidate_cycles=-1 if state=="Slip" else None))
        self.simulate(steps,blocks=blocks[:-1],invalid=True)

    def test_tim2_wrap_and_stale_evidence(self):
        steps = startup()
        for step in steps:
            step[0] += (2**32 // 25) - 3
        ticks = [step[0]*25 for step in steps]
        rows = self.simulate(steps)
        self.assertEqual(rows[-1]["phase"], "Stream")
        self.assertEqual([r["tim2_ticks"] for r in rows], ticks)
        self.assertLess(ticks[3], 2**32)
        self.assertGreater(ticks[4], 2**32)
        self.assertEqual(self.simulate(startup(),omit_timer=True)[0]["reason"],"Clock")
        for last in (None,[0,225,1,0],[0,225,0,1],[0,224,0,0],[0,250,0,0]):
            seq = [[0,i*25+24,0,0] for i in range(9)] + [last]
            rows = self.simulate(startup()+[event(9)],tim2=seq)
            self.assertEqual(rows[-2]["phase"],"Stream")
            self.assertEqual(rows[-1]["reason"],"Clock")
            self.assertFalse(rows[-1]["accept"])
        for invalid in ([], [[0,0,0,2]], [[0,0,0,False]], [[0,2**32,0,0]], [[0,0,0]]):
            self.simulate(startup()[:1],tim2=invalid,invalid=True)

    def test_invalid_inputs(self):
        for rows in ([],[event(0)]*129,[[1]], [event(1,1,9)], [event(0,4)], [event(0,1,4,1)],
                     [event(0,status=256)],[event(-1)],[event(0,flags=16384)],
                     [event(0,inject=6144)],[event(0,sync=True)]):
            self.simulate(rows,invalid=True)
        self.simulate(startup(),limits=[0,1,1,1],invalid=True)
        self.simulate(startup(),invalid=True,unknown=1)
