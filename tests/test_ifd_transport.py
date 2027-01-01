"""Independent synthetic AD9699 frame generator and SLIF 3 diagnostic tests."""
from fractions import Fraction
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import tomllib
import unittest

from test_ifd_session import batch, binary, ROOT
from test_ifd_multiband import config, TOOL

FPGA = ROOT / "hardware/ifd/adi/fpga"
CENTERS = [1_881_000_000, 1_939_000_000, 1_996_000_000, 2_054_000_000]
FORM = struct.Struct("<4sHHQQQQH6B4I")
FS = 2_950_000_000


def head(n, seq=0, source=1, **changes):
    d = {1: 8, 2: 16, 4: 24}[n]
    start = seq * (16384 // n)
    fields = dict(magic=b"SLIF", version=3, size=64, epoch=5, seq=seq, first=start,
                  tick=37+start*d, status=15 if source == 1 else 7, source=source,
                  rev=1 if source == 1 else 0, slot=4 if source == 1 else 0, count=n,
                  stride=d, reserved=0)
    centers = changes.pop("centers", CENTERS[:n] + [0]*(4-n))
    fields.update(changes)
    return FORM.pack(*fields.values(), *centers)


def wire(data, n):
    """Pack consecutive LE I,Q axes into big-endian JESD frames, then per-lane AXI."""
    lane0, lane1 = bytearray(), bytearray()
    for frame in struct.iter_unpack(f"<{2*n}H", data):
        lane0.extend(struct.pack(f">{n}H", *frame[:n]))
        lane1.extend(struct.pack(f">{n}H", *frame[n:]))
    return b"".join(lane0[i:i+4]+lane1[i:i+4] for i in range(0,len(lane0),4))


def cli(exe, *args, reject=False):
    result = subprocess.run([exe,*args], capture_output=True, timeout=60)
    if reject:
        if result.returncode != 2 or result.stdout or "error" not in json.loads(result.stderr):
            raise AssertionError((args,result))
    elif result.returncode or result.stderr:
        raise AssertionError((args,result))
    else:
        return json.loads(result.stdout)


class Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sdr = binary("ifd-sdr","sdr")
        cls.mcp = binary("lnb-mcp","mcp")

    def test_wire_round_trip_and_independent_band_files(self):
        for n,source in [(1,1),(2,4),(4,1),(4,4)]:
            with self.subTest(n=n, source=source), tempfile.TemporaryDirectory() as t:
                base = Path(t)
                raw, dst = base/"raw.jrx",base/"iq.slif"
                payload = bytearray()
                flagged = [0]*n
                for i in range(2*16384):
                    t0,k = divmod(i,n)
                    # Distinct signed codes and disjoint flags in each axis.
                    a = (i*13+7) % 32768 - 16384
                    b = (i*53+17) % 32768 - 16384
                    oi,oq = t0 == k, t0 in (8+k, 11+k) or (k==0 and t0==0)
                    flagged[k] += int(oi or oq)
                    payload.extend(struct.pack("<hh",2*a+oi,2*b+oq))
                rx = wire(payload,n)
                raw.write_bytes(b"".join(head(n,i,source,magic=b"JRXD")+rx[i*65536:(i+1)*65536]
                                         for i in range(2)))
                report = cli(self.sdr,"deframe",raw,dst)
                self.assertEqual(dst.read_bytes(), b"".join(
                    head(n,i,source)+payload[i*65536:(i+1)*65536] for i in range(2)))
                self.assertEqual(cli(self.sdr,"inspect",dst),report)
                self.assertEqual(report["flagged_pairs_per_band"],flagged)
                self.assertEqual(report["centers_hz"],CENTERS[:n])
                self.assertEqual(report["last_tick"],37+(32768//n-1)*{1:8,2:16,4:24}[n])
                self.assertEqual("slot" in report,source==1)
                self.assertFalse(report["stream_authorized"] or report["header_sync_claim"])
                for k in range(n):
                    iq = base/f"band{k}.iqw"
                    view = cli(self.sdr,"extract",dst,str(k),iq)
                    self.assertEqual(view["extracted_band"],k)
                    self.assertEqual(iq.read_bytes(),b"".join(
                        payload[i:i+4] for i in range(4*k,len(payload),4*n)))
                cli(self.sdr,"extract",dst,str(n),base/"bad.iqw",reject=True)
                cli(self.sdr,"deframe",raw,dst,reject=True)
                cli(self.sdr,"inspect",raw,reject=True)
                self.assertFalse(list(base.glob("*.partial")))

    def test_torn_or_discontinuous_capture_never_published(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            raw,dst = base/"raw.jrx",base/"out.slif"
            def record(i, **options):
                return head(4,i,4,magic=b"JRXD",**options) + bytes(65536)
            a,b,c = (record(i) for i in range(3))
            for stream in (b"",a[:-1],a+b+c[:-1],a+a,a+c,b+a,a+record(1,tick=98340),
                           a+record(1,epoch=7),a+record(1,status=0x27),
                           a+record(1,centers=CENTERS[::-1]),a+head(4,1)+bytes(65536)):
                raw.write_bytes(stream)
                cli(self.sdr,"deframe",raw,dst,reject=True)
                self.assertFalse(dst.exists() or list(base.glob("*.partial")))
            raw.write_bytes(b+c)
            mid = cli(self.sdr,"deframe",raw,dst)
            self.assertEqual((mid["first_sequence"],mid["first_sample_per_band"]),(1,4096))
            saved = dst.read_bytes()
            raw.write_bytes(a)
            cli(self.sdr,"deframe",raw,dst,reject=True)
            self.assertEqual(dst.read_bytes(),saved)

    def test_mcp_word_status_and_identity(self):
        for n in (1,2,4):
            request = config(*CENTERS[:n],source="J1")
            rx = wire(bytes(range(16)),n)
            heads = [list(head(n,i)) for i in range(3)]
            msg = dict(request,rx_word=list(rx),headers=heads)
            result, = batch(self.mcp,[msg],TOOL)
            body = result["slif3"]
            self.assertEqual(body["iq_bytes"],list(range(16)))
            self.assertEqual(body["headers_checked"],3)
            self.assertEqual(body["ticks_per_record"],98304 if n==4 else 131072)
            self.assertEqual(Fraction(*body["dma_bytes_per_second"]),
                             Fraction(FS*65600,body["ticks_per_record"]))
            self.assertLess(Fraction(*body["dma_bytes_per_second"]),2_000_000_000)
            bad = [dict(msg,rx_word=v) for v in [[0]*15,[0]*15+[256],[False]*16]]
            for key,val in [("epoch",0),("first",1),("tick",2**64-1),("reserved",1),
                            ("status",7),("status",31),("status",0x80f),("count",3),
                            ("slot",0),("version",2),("stride",4),("rev",0),("size",63)]:
                bad.append(dict(msg,headers=[list(head(n,**{key:val}))]))
            for change in [dict(slot=5), dict(rev=2),dict(epoch=6),dict(tick=0)]:
                bad.append(dict(msg,headers=[heads[0],list(head(n,1,**change))]))
            for h in [[],heads*3,heads[::-1],heads[1:]*2,[[0]*63],[list(head(n,source=4))]]:
                bad.append(dict(msg, headers=h))
            bad.extend([dict(msg,source="J4"),dict(msg,centers_hz=[f+1 for f in CENTERS[:n]])])
            batch(self.mcp,bad,TOOL,invalid=True)
        j4 = config(*CENTERS)
        good = dict(j4,headers=[list(head(4,source=4))])
        batch(self.mcp,[good],TOOL)
        batch(self.mcp,[dict(j4,headers=[list(head(4,source=4,**{key:val}))])
                        for key,val in [("status",15),("status",0),("rev",1),("slot",4)]],TOOL,invalid=True)
        for rev, f in [(1,2_100_000_001),(2,1_874_999_999)]:
            batch(self.mcp,[dict(config(f,source="J1"),headers=[
                list(head(1,rev=rev,centers=[f,0,0,0]))])],TOOL,invalid=True)

    def test_vivado_inputs_against_two_lane_frames(self):
        import tkinter
        version = tomllib.loads((ROOT/"Cargo.toml").read_text("utf8"))["package"]["version"]
        for n in (1,2,4):
            t = tkinter.Tcl()
            t.call("set","argv", (str(FPGA), str(n)))
            with self.assertRaisesRegex(tkinter.TclError,"overwrite"):
                t.call("source",str(FPGA/"project.tcl"))
            with self.assertRaisesRegex(tkinter.TclError,"stale"):
                t.call("byte_map",self.sdr,n,"0.0.0")
            mapping = t.call("byte_map",self.sdr,n,version)
            order = []
            for s in reversed(mapping.split(",")):
                hi,lo = map(int,re.fullmatch(r"tdata\[(\d+):(\d+)\]",s).groups())
                self.assertEqual((hi-lo,lo%8),(7,0))
                order.append(lo//8)
            data = wire(bytes(range(16)),n)
            self.assertEqual(bytes(data[j] for j in order),bytes(range(16)))
            xdc = t.call("clock_constraints",str(FPGA),t.getvar("period"))
            cycles = re.findall("jesd_ref -period ([0-9.]+)",xdc)
            self.assertEqual(len(cycles),1)
            fields = t.splitlist(t.getvar("ip_plan"))
            gt = t.splitlist(t.splitlist(fields[2])[2])
            g = dict(zip(gt[::2],gt[1::2],strict=True))
            ref = FS/(12 if n==4 else 16)
            for prefix in ("","RX_"):
                self.assertAlmostEqual(float(g[prefix+"GT_REFCLK_FREQ"])*1e6,ref,delta=.001)
                self.assertAlmostEqual(float(g[prefix+"GT_Line_Rate"])*1e9,40*ref,delta=1)
            self.assertEqual(int(t.splitlist(t.getvar("interface_clocks"))[1]),round(ref))
            self.assertAlmostEqual(float(cycles[0]),1e9/ref,delta=1e-9)
            fifo = t.splitlist(t.splitlist(fields[3])[2])
            props = dict(zip(fifo[::2],fifo[1::2],strict=True))
            self.assertEqual(int(props["TDATA_NUM_BYTES"]),16 if n==4 else 8)
            self.assertEqual(int(props["FIFO_DEPTH"]),4096)
            # Trace the actual Tcl wiring procedures. Does not generate AMD IP.
            arcs = []
            for name in ("get_bd_ports","get_bd_intf_pins","get_bd_pins"):
                t.createcommand(name,lambda *pins: pins[-1])
            for name in ("connect_bd_net","connect_bd_intf_net","make_bd_intf_pins_external"):
                t.createcommand(name,lambda a,*pins: arcs.extend((a,b) for b in pins or ("external",)))
            t.call("wire_payload",n)
            t.call("wire_domains",n)
            a,b = ("pack_dma","samples_cdc") if n==4 else ("samples_cdc","pack_dma")
            domain = "rx" if n==4 else "dma"
            self.assertCountEqual(arcs,[
                (a+"/S_AXIS","external"),(a+"/M_AXIS",b+"/S_AXIS"),
                (b+"/M_AXIS","order_iq/S_AXIS"),("order_iq/M_AXIS","external"),
                ("rx_clk","samples_cdc/s_axis_aclk"),("rx_resetn","samples_cdc/s_axis_aresetn"),
                ("dma_clk","samples_cdc/m_axis_aclk"),("dma_resetn","samples_cdc/m_axis_aresetn"),
                ("dma_clk","order_iq/aclk"),("dma_resetn","order_iq/aresetn"),
                (domain+"_clk","pack_dma/aclk"),(domain+"_resetn","pack_dma/aresetn")])
        cli(self.sdr,"remap","3",reject=True)
        t.call("set","argv",(str(FPGA),"3"))
        with self.assertRaisesRegex(tkinter.TclError,"DDCs"):
            t.call("source",str(FPGA/"project.tcl"))

    def test_four_band_backpressure(self):
        # 128-bit vectors arrive at 2950/24 MHz. Compare DMA clock edges as
        # exact integers. Consume 4 cycles per block to commit the header.
        def trial(pause_us):
            queued = sent = busy = peak = 0
            for i in range(9*4096):
                if i < 8*4096:
                    if queued == 4096:
                        return "overflow",i
                    queued += 1
                    peak = max(peak,queued)
                for cycle in range(i*120//59,(i+1)*120//59):
                    if cycle < 250*pause_us:
                        continue
                    if busy:
                        busy -= 1
                    elif queued:
                        queued -= 1
                        sent += 1
                        if sent % 4096 == 0:
                            busy = 4
                self.assertEqual(queued+sent,min(8*4096,i+1))
            self.assertEqual((queued,busy,sent),(0,0,8*4096))
            return "complete",peak
        self.assertEqual(trial(0),("complete",2))
        self.assertEqual(trial(30),("complete",3688))
        self.assertEqual(trial(34),("overflow",4096))

    def test_lane_polarity_through_couplers(self):
        for name in ("native","board"):
            netlist = json.loads((FPGA.parent/f"review/{name}.json").read_bytes())
            pins = {c["props"]["Designator"]:{k:p["net"] for k,p in c["pinInfoMap"].items()}
                    for c in netlist["components"].values()}
            for index,(src,dst) in enumerate([("N11","Y2"),("P11","Y1"),("N10","V2"),("P10","V1")]):
                tag = str(index//2)+"_"+"PN"[index%2]
                self.assertEqual(pins["U2"][src],"TX"+tag)
                self.assertEqual(pins["U6"][dst],"GT_RX"+tag)
                self.assertCountEqual(pins["C"+str(70+index)].values(),["TX"+tag,"GT_RX"+tag])
