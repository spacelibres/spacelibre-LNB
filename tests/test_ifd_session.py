"""Joint ADI monitor tests. All timings and status inputs here are synthetic."""
import json
from pathlib import Path
import struct
import subprocess
import unittest

from test_receiver import NORMAL, LIMITS, startup, event

ROOT = Path(__file__).resolve().parents[1]
WORDS = [3, 7, 15, 31, 63, 255]
ACTIONS = [16, 25, 26, 43, 76, 141, 270, 535]
FAULT = 535
MAX = 2**64-1


def header(index, slot=4, rev=1, epoch=9, seq=0, first=0, ticks=0):
    return list(struct.pack("<4sHHQQQQIIIBBBBQ", b"SLIF", 2, 64, epoch, seq+index,
                            first+16384*index, ticks+131072*index, 16384, 15,
                            368750000, slot, rev, 2, 0, 0))


def step(tick, word=255, health=255, block=None):
    return dict(tick=tick, word=word, health=health, header=block)


def start():
    return [step(i, word) for i, word in enumerate(WORDS)]


def case(steps, **options):
    args = dict(steps=steps, timeout_ticks=10, lnb_revision="V1", slot=4, epoch=9)
    args.update(options)
    return args


def binary(name, feature):
    lines = subprocess.check_output(["cargo","build","--locked","--features",feature,
                                     "--bin",name,"--message-format=json"],cwd=ROOT,text=True)
    return next(x["executable"] for x in map(json.loads,lines.splitlines())
                if x.get("executable") and x["target"]["name"]==name)


def batch(exe, cases, tool="lnb_ifd_session", invalid=False):
    req = [dict(id=0,method="initialize",params=dict(protocolVersion="2025-06-18",
                capabilities={}, clientInfo=dict(name="ifd-test",version="1"))),
           dict(method="notifications/initialized")]
    req.extend(dict(id=i+1,method="tools/call",params=dict(name=tool,arguments=args))
               for i,args in enumerate(cases))
    lines = "".join(json.dumps(dict(jsonrpc="2.0",**r),separators=(",",":"))+"\n" for r in req)
    out = subprocess.run([exe],cwd=ROOT,input=lines,text=True,capture_output=True,check=True,timeout=45)
    replies = list(map(json.loads,out.stdout.splitlines()))
    if out.stderr or [r["id"] for r in replies] != list(range(len(cases)+1)):
        raise AssertionError("unexpected RPC response order or stderr")
    if invalid:
        if not all(r.get("error",{}).get("code")==-32602 for r in replies[1:]):
            raise AssertionError("invalid input accepted")
        return []
    return [json.loads(r["result"]["content"][0]["text"])["result"] for r in replies[1:]]


class Diagnostic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = binary("lnb-mcp","mcp")

    def replay(self, cases):
        results = batch(self.exe,cases)
        for row,args in zip(results,cases,strict=True):
            for key in ("hardware_run","stream_authorized","manufacturing_released","payload_checked"):
                self.assertIs(row[key],False)
            self.assertEqual(len(row["trace"]),len(args["steps"]))
            if fault := row["first_fault"]:
                i = fault["index"]
                self.assertEqual(args["steps"][i]["tick"],fault["tick"])
                self.assertEqual(row["trace"][i:],[FAULT]*(len(row["trace"])-i))
        return results

    def test_slots_revisions_and_epoch(self):
        runs = []
        for slot in range(1,9):
            for rev in (1,2):
                blocks = [step(6+i,block=header(i,slot,rev,MAX)) for i in range(3)]
                runs.append(case(start()+blocks+[step(9,0)],slot=slot,epoch=MAX,lnb_revision=f"V{rev}"))
        for r in self.replay(runs):
            self.assertIsNone(r["first_fault"])
            self.assertEqual(r["trace"],ACTIONS[1:7]+[270]*3+[16])
            self.assertEqual(r["valid_header_count"],3)

    def test_every_reachable_phase_and_input(self):
        # Independent product table, including premature completions on issue.
        for state in range(8):
            prefix = start()[:state] if state<7 else [step(0,256)]
            runs = [case(prefix+[step(len(prefix),w)]) for w in range(512)]
            for w,r in enumerate(self.replay(runs)):
                essential = (1,3,7,15,31,63,255,511)[state]
                ready = (3,7,15,31,63,255,255,511)[state]
                if state==7 or w>=256:
                    dest = 7
                elif not w%2:
                    dest = 0
                elif w & essential != essential:
                    dest = 7
                elif w & ready != ready:
                    dest = state
                elif state in (2,3,4) and w & {2:16,3:32,4:64}[state]:
                    dest = 7
                else:
                    dest = min(6,state+1)
                self.assertEqual(r["trace"][-1],ACTIONS[dest],(state,w))
                self.assertEqual(r["first_fault"] is not None,dest==7)

    def test_interlocks_and_interruptions(self):
        reasons = ["reset","pcie","power_grant","thermal","lo","sample_clock","continuity","dma_space"]
        cases = [case(start()+[step(6,health=h,block=header(0)),step(7,0),step(8,3)])
                 for h in range(256)]
        for h,r in enumerate(self.replay(cases)):
            if h==255:
                self.assertEqual(r["first_fault"]["reason"],"epoch_reuse")
                self.assertEqual(r["valid_header_count"],1)
            else:
                self.assertEqual(r["first_fault"]["reason"],next(x for i,x in enumerate(reasons)
                                                                  if not h & (1<<i)))
                self.assertEqual(r["valid_header_count"],0)
        for phase in range(1,7):
            for bit in range(4):
                r, = self.replay([case(start()[:phase]+[step(phase,health=255^(1<<bit))])])
                self.assertEqual(r["first_fault"]["reason"],reasons[bit])

    def test_timeout_at_every_phase_and_wrap(self):
        runs = []
        for phase,word in enumerate([1,3,7,15,31,63,255]):
            prefix = start()[:phase] if phase else [step(0,1)]
            at = prefix[-1]["tick"]
            runs.append(case(prefix+[step(at+9,word),step(at+10,word),step(at+11,0)]))
        for result in self.replay(runs):
            self.assertEqual(result["first_fault"]["reason"],"timeout")
            self.assertEqual(result["first_fault"]["index"],len(result["trace"])-2)
        cases = [case([step(MAX-1,3),step(MAX,7),step(tick,15)]) for tick in [MAX,0]]
        for result in self.replay(cases):
            self.assertEqual(result["first_fault"]["reason"],"monitor_time")
        rows = [step(14,block=header(0)),step(23,block=header(1)),step(33,block=header(2))]
        r, = self.replay([case(start()+rows)])
        self.assertEqual(r["valid_header_count"],2)
        self.assertEqual(r["first_fault"]["reason"],"timeout")

    def test_no_stale_or_early_headers(self):
        cases = [case(start()[:i]+[step(i,w,block=header(0))]) for i,w in enumerate(WORDS)]
        for result in self.replay(cases):
            self.assertEqual(result["first_fault"]["reason"],"out_of_phase")
        for i in (2,3,4):
            result, = self.replay([case(start()[:i]+[step(i,255)]+start()[i+1:])])
            self.assertEqual(result["first_fault"]["reason"],"stale_ack")
        result, = self.replay([case(start()+[step(6,0),step(7,3)])])
        self.assertEqual(result["first_fault"]["reason"],"epoch_reuse")

    def test_all_single_bit_header_corruptions(self):
        cases = []
        for bit in range(512):
            damaged = header(1)
            damaged[bit//8] ^= 1 << (bit%8)
            cases.append(case(start()+[step(6,block=header(0)),step(7,block=damaged),
                                       step(8,block=header(1))]))
        for i,result in enumerate(self.replay(cases)):
            self.assertEqual(result["valid_header_count"],1,i)
            self.assertEqual(result["first_fault"]["index"],7,i)
        self.assertEqual(self.replay([cases[44*8+4]])[0]["first_fault"]["reason"],"sync_unavailable")

    def test_boundary_counts_and_gaps(self):
        boundaries = dict(seq=MAX,first=MAX-16383,ticks=MAX-8*16383)
        runs = [case(start()+[step(6,block=header(0,**boundaries)),step(7,block=header(0))])]
        for key in ("first","ticks"):
            runs.append(case(start()+[step(6,block=header(0,**{key:boundaries[key]+1}))]))
        for i in [0,2]:
            runs.append(case(start()+[step(6,block=header(0)),step(7,block=header(i))]))
        out = self.replay(runs)
        self.assertEqual([r["first_fault"]["reason"] for r in out],
                         ["discontinuity","wrap","wrap","discontinuity","discontinuity"])
        self.assertEqual(out[0]["valid_header_count"],1)

    def test_lnb_to_ifd_loss(self):
        # No hardware event on J4.20. Derive receiver qualification from the
        # actual V1 Rust state machine with synthetic register and timer inputs.
        steps = startup()
        steps[-1][6] = None
        steps.extend([event(t) for t in range(9,15)]+[event(15,status=0)])
        args = dict(steps=steps,limits_us=LIMITS,clocks=[NORMAL]*len(steps),
                    tim2=[[0,t*25,0,0] for t in range(len(steps))])
        lnb, = batch(self.exe,[args],"lnb_receiver")
        rows = lnb["trace"][8:]
        self.assertFalse(any(r["accept"] for r in rows))
        self.assertEqual(rows[-1]["reason"],"LockLost")
        self.assertTrue(all(r["phase"]=="Arm" for r in rows[:-1]))
        samples = [step(t,w,255 if r["on"] and not r["mute"] else 239,
                        header(t-6) if t>=6 else None)
                   for t,(r,w) in enumerate(zip(rows,WORDS+[255,255],strict=True))]
        result, = self.replay([case(samples)])
        self.assertEqual(result["valid_header_count"],1)
        self.assertEqual(result["first_fault"],dict(index=7,tick=7,reason="lo"))

    def test_carrier_tracking_to_session(self):
        # Exercise the actual continuity MCP. Slip is a candidate under
        # the predictor assumptions, never a measurement from a waveform.
        def observation(i):
            return [i*16384,16384,900+i*16384,9,1,15,250100*i,250100,20000]

        trials = []
        labels = ["Track","Slip","Slip","Uncertain","Gap","Invalid"]
        for change in (None,(6,1000000),(6,-1000000),(6,20001),(2,1),(4,-1)):
            blocks = [observation(i) for i in range(5)]
            if change:
                field,delta = change
                blocks[3][field] += delta
            trials.append(dict(blocks=blocks))
        traces = batch(self.exe,trials,"lnb_continuity")
        cases = []
        for trace,label in zip(traces,labels,strict=True):
            rows = trace["trace"]
            self.assertEqual([x["state"] for x in rows[:4]],["Invalid","Acquire","Track",label])
            record = [step(6+i,health=255 if row["join_previous"] else 191,block=header(i))
                      for i,row in enumerate(rows[2:])]
            cases.append(case(start()+record))
        ok,*failed = self.replay(cases)
        self.assertEqual(ok["valid_header_count"],3)
        for result in failed:
            self.assertEqual(result["valid_header_count"],1)
            self.assertEqual(result["first_fault"]["reason"],"continuity")

    def test_full_session_and_delayed_delivery(self):
        # Arrival jitter is independent of the 131072-tick sample stride.
        tick = 5
        steps = start()
        for i in range(250):
            tick += 1 + (i%9)
            steps.append(step(tick,block=header(i,first=2**32-16384,ticks=2**32-1)))
        result, = self.replay([case(steps)])
        self.assertEqual(result["valid_header_count"],250)
        self.assertIsNone(result["first_fault"])

    def test_input_contract(self):
        bad = [case([]),case([step(0)]*257),case(start(),timeout_ticks=0),case(start(),epoch=0),
               case(start(),slot=0),case(start(),slot=9),case(start(),lnb_revision="V3"),
               case(start(),other=1)]
        for name,val in [("tick",-1),("word",True),("word",512),("health",256),("health",None),
                         ("header",[]),("header",[0]*63),("header",[256]*64),("extra",0)]:
            row = step(7)
            row[name]=val
            bad.append(case([step(0,256),row]))
        for name in step(0):
            row=step(0)
            del row[name]
            bad.append(case([row]))
        batch(self.exe,bad,invalid=True)
