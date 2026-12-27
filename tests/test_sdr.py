"""Independent integer reference, binary boundaries and net handoff. No hardware access."""
import csv
from collections import Counter
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
IFD = ROOT / "hardware/ifd"
HEADER = struct.Struct("<4sHHQQQQIIIBBBBQ")


def rows(path):
    with (IFD / path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def nearest(x):
    return int(math.copysign(math.floor(abs(x) + .5), x))


def coefficients():
    taps = []
    for j in range(193):
        t = j - 96
        w = .42 - .5*math.cos(math.tau*j/192) + .08*math.cos(math.tau*j/96)
        taps.append(nearest(w*131072*math.sin(math.pi*t/4)/(math.pi*t)) if t else 0)
    taps[96] = 131072 - sum(taps)
    return taps


def reference(samples, step, hits):
    # Full convolution with no ring, no folding and an absolute phase per sample.
    taps = coefficients()
    out = bytearray()
    for end in range(192, len(samples), 4):
        for axis in (math.cos, math.sin):
            acc = 0
            for j, h in enumerate(taps):
                n = end - j
                osc = nearest(65536*axis(-math.tau*n*step/59))
                acc += h*nearest(samples[n]*osc/8192)
            y = nearest(acc/65536)
            q = max(-16384, min(y, 16383))
            flagged = y != q or any(end-192 <= n <= end for n in hits)
            out.extend(struct.pack("<h", q*2 + flagged))
    return bytes(out)


class Sdr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        log = subprocess.check_output(["cargo", "build", "--locked", "--features", "mcp,sdr",
                                       "--bin", "ifd-sdr", "--bin", "lnb-mcp",
                                       "--message-format=json"], cwd=ROOT, text=True)
        cls.bin = {x["target"]["name"]: x["executable"] for x in map(json.loads, log.splitlines())
                   if x.get("executable")}

    def test_adi_external_loop(self):
        import cmath
        import itertools

        # Evaluate the two parallel impedances directly in the frequency domain.
        def check(r, c1, c2, current, sensitivity):
            def gain(f):
                s = 1j * math.tau * f
                z = 1 / (s*c1 + 1/(r + 1/(s*c2)))
                return current * sensitivity * z / (118*s)
            low, high = 1e4, 2e5
            self.assertGreater(abs(gain(low)), 1)
            self.assertLess(abs(gain(high)), 1)
            for _ in range(52):
                f = math.sqrt(low*high)
                if abs(gain(f)) > 1:
                    low = f
                else:
                    high = f
            return f, 180 + math.degrees(cmath.phase(gain(f)))

        p = self.cli("adi", "V1", "4")["pll2"]
        self.assertEqual((p["model"], p["corner_count"]), ("external_rc_only", 32))
        nominal = check(560, 680e-12, 22e-9, .00256, 37.5e6)
        self.assertTrue(443000 < math.tau * nominal[0] < 444000)
        points = [check(*v) for v in itertools.product(
            (554.4, 565.6), (646e-12, 714e-12), (19.8e-9, 24.2e-9),
            (.00192, .00320), (35e6, 40e6))]
        for i, key in enumerate(["crossover_Hz", "margin_deg"]):
            self.assertAlmostEqual(p["nominal_" + key], nominal[i], places=6)
            results = [x[i] for x in points]
            for actual, expected in zip(p["corner_" + key], (min(results), max(results)), strict=True):
                self.assertAlmostEqual(actual, expected, places=6)

    def cli(self, *args, bad=False):
        p = subprocess.run([self.bin["ifd-sdr"], *args], capture_output=True)
        self.assertEqual(p.returncode, 2 if bad else 0, (args, p.stderr))
        self.assertEqual(p.stdout if bad else p.stderr, b"")
        data = json.loads(p.stderr if bad else p.stdout)
        if bad:
            self.assertIn("error", data)
        return data

    def test_profiles(self):
        msgs = [dict(jsonrpc="2.0", id=1, method="initialize",
                     params=dict(protocolVersion="2025-06-18", capabilities={},
                                 clientInfo=dict(name="check", version="1"))),
                dict(jsonrpc="2.0", method="notifications/initialized")]
        wanted = []
        for rev, center, step in (("V1", 1975, 20), ("V2", 2000, 21)):
            for i in range(1, 9):
                x = self.cli("plan", rev, str(i))
                rf = (10575 + 250*i)*10**6
                for k, val in dict(lnb_revision=rev, slot=i, rf_center_Hz=rf, lo_Hz=rf-center*10**6,
                                   if_center_Hz=center*10**6, ref_Hz=25000000, adc_Sps=1475000000,
                                   fpga_clock_Hz=184375000, raw_lanes_target=8, raw_lane_bps=3687500000,
                                   nco_negative_ratio=[step, 59], iq_Sps=368750000, slif_version=2,
                                   record_bytes=65600, ticks_per_record=65536, ring_records=2**30//65600,
                                   dma_Bps_ratio=[368750000*65600, 16384], stream_authorized=False,
                                   origin_verified=False, hardware_run=False).items():
                    self.assertEqual(x[k], val, k)
                wanted.append(x)
                msgs.append(dict(jsonrpc="2.0", method="tools/call", id=len(msgs),
                                 params=dict(name="lnb_sdr", arguments=dict(slot=i, lnb_revision=rev))))
        for rev, center in (("V1", 1975), ("V2", 2000)):
            for i in range(1, 9):
                x = self.cli("adi", rev, str(i))
                ftw = round((center-2950)*(2**48)/2950) % 2**48
                delta = (ftw - 2**48) * 2950000000 - (center-2950)*10**6 * 2**48
                self.assertLessEqual(abs(delta), 2950000000//2)
                self.assertEqual(int(x["ftw_hex"], 16), ftw)
                self.assertEqual(bytes(x["ftw_0316_to_031b"]), ftw.to_bytes(6, "little"))
                self.assertEqual(x["nco_error_Hz_ratio"], [delta, 2**48])
                self.assertEqual(x["rf_center_Hz"] - x["lo_Hz"], center*10**6)
                self.assertEqual(x["alias_signed_Hz"], (center-2950)*10**6)
                self.assertEqual(x["adc_Sps"], 2950000000)
                self.assertEqual(x["adc_Sps"]//x["decimation"], x["iq_Sps"])
                self.assertEqual(x["iq_Sps"], 368750000)
                self.assertEqual(x["lmfsk"], [2, 2, 2, 1, 32])
                self.assertEqual(x["lane_bps"], 7375000000)
                self.assertEqual(x["lmfc_Hz_ratio"], [368750000, 32])
                self.assertEqual(x["sysref_Hz_ratio"], [2950000000, 1024])
                self.assertEqual(x["ticks_per_record"], 131072)
                self.assertEqual(x["sample_format"], 2)
                self.assertFalse(x["stream_authorized"] or x["manufacturing_released"])
                for offset in range(-1250, 1251):
                    f = center*10 + offset
                    self.assertTrue(14750 < f < 29500)
                    self.assertEqual(f - 29500 - x["alias_signed_Hz"]//100000, offset)
                wanted.append(x)
                msgs.append(dict(jsonrpc="2.0", method="tools/call", id=len(msgs),
                                 params=dict(name="lnb_sdr", arguments=dict(variant="ADI",
                                                                            slot=i, lnb_revision=rev))))
        words = [n*907 % 4096 for n in range(221)]
        words[20] |= 32768
        pairs = reference([(w+2048) % 4096 - 2048 for w in words], 20, {20})
        headers = [list(HEADER.pack(b"SLIF", 2, 64, 7, n, n*16384, 96+n*65536,
                                    16384, 15, 368750000, 4, 1, 1, 0, 0)) for n in range(2)]
        wanted.append(dict(wanted[3], valid_header_count=2, payload_checked=False,
                           offline_iqw_u16=[list(q) for q in struct.iter_unpack("<HH", pairs)]))
        msgs.append(dict(jsonrpc="2.0", method="tools/call", id=len(msgs),
                         params=dict(name="lnb_sdr", arguments=dict(slot=4, lnb_revision="V1",
                                                                    raw_words=words, headers=headers))))
        ans = subprocess.check_output([self.bin["lnb-mcp"]], text=True, cwd=ROOT,
                                      input="".join(json.dumps(m)+"\n" for m in msgs))
        values = [json.loads(m["result"]["content"][0]["text"])["result"]
                  for m in map(json.loads, ans.splitlines()[1:])]
        self.assertEqual(wanted, values)
        for args in [("V1",), ("V3", "2"), ("V1", "9"), ("V2", "0")]:
            self.cli("plan", *args, bad=True)

    def test_coefficients(self):
        k = self.cli("coefficients")
        h = coefficients()
        self.assertEqual(k["fir_q17"], h)
        self.assertEqual((h, sum(h), sum(map(abs, h)), sum(bool(t) for t in h)),
                         (h[::-1], 131072, 260816, 139))
        self.assertEqual(k["lo_q16"], [[nearest(65536*f(-math.tau*j/59))
                                        for f in (math.cos, math.sin)] for j in range(59)])
        for f in (0, 80, 120, 125, 221.25, 250, 300, 500, 737.5):
            a = abs(sum(t*math.cos(math.tau*f*(j-96)/1475) for j, t in enumerate(h)))/131072
            self.assertLess(abs(a-1) if f <= 125 else a, .0001)

    def test_ddc(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder)/"vector.if12"
            for step, rev in [(20, "V1"), (21, "V2")]:
                for kind, hits in [("full", {0, 193, 596}), ("sat", set()), ("edge", set())]:
                    x = [((n*379) % 4096)-2048 for n in range(600)]
                    if kind == "sat":
                        x = [2047 if math.cos(math.tau*n*step/59) > 0 else -2048 for n in range(600)]
                    if kind == "edge":
                        x = [nearest(1300*math.cos(math.tau*n*(step+5)/59)) for n in range(600)]
                    raw.write_bytes(b"".join(struct.pack("<H", (v & 4095) | (32768 if i in hits else 0))
                                             for i, v in enumerate(x)))
                    out = Path(folder)/(rev+kind+".iqw")
                    data = self.cli("ddc", rev, raw, out)
                    expected = reference(x, step, hits)
                    self.assertEqual(out.read_bytes(), expected)
                    flags = sum((a | b) & 1 for a, b in struct.iter_unpack("<hh", expected))
                    self.assertEqual((data["flagged_pairs"], data["pairs"]), (flags, len(expected)//4))
                    if kind == "sat":
                        self.assertGreater(flags, 0)
                    self.cli("ddc", rev, raw, out, bad=True)
                    self.assertEqual(out.read_bytes(), expected)
            for payload in [bytes(1), bytes(384), bytes(387), bytes(400)+b"\x00\x10"]:
                raw.write_bytes(payload)
                target = raw.with_suffix(".iqw")
                self.cli("ddc", "V1", raw, target, bad=True)
                self.assertFalse(target.exists() or target.with_suffix(".iqw.partial").exists())

    def test_stream(self):
        def block(i, **change):
            h = dict(magic=b"SLIF", version=2, size=64, epoch=7, seq=4+i,
                     first=65536+i*16384, ticks=262240+i*65536,
                     count=16384, status=15, rate=368750000, slot=4, rev=1,
                     fmt=1, zero=0, loss=0)
            h.update(change)
            return HEADER.pack(*h.values()) + b"\1\0\1\0\0\0\1\0" + bytes(65528)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"cut.slif"
            for state in (15, 31):
                path.write_bytes(b"".join(block(i, status=state) for i in range(3)))
                x = self.cli("inspect", path)
                self.assertEqual((x["records"], x["flagged_pairs"], x["header_sync_claim"],
                                  x["stream_authorized"]), (3, 6, state == 31, False))
            path.write_bytes(block(0, fmt=2) + block(1, fmt=2, ticks=262240+131072))
            self.assertEqual(self.cli("inspect", path)["ticks_per_pair"], 8)
            for bad in [block(0, fmt=2)+block(1, fmt=2), block(0, fmt=3),
                        block(0, fmt=2, ticks=2**64-65536)]:
                path.write_bytes(bad)
                self.cli("inspect", path, bad=True)
            for key, value in dict(magic=b"FIIS", version=1, size=63, epoch=0, seq=4, first=81921,
                                   ticks=327777, count=1, status=31, rate=250000000, slot=8,
                                   rev=2, fmt=2, zero=1, loss=1).items():
                path.write_bytes(block(0)+block(1, **{key: value}))
                self.cli("inspect", path, bad=True)
            for bad in (b"", block(0)[:-1], block(0, ticks=2**64-1), block(0, first=2**64-1),
                        block(0, seq=2**64-1)+block(1, seq=0), block(0, rev=3), block(0, slot=9),
                        block(0, status=14), block(0, status=47), block(0, status=0x8000000f)):
                path.write_bytes(bad)
                self.cli("inspect", path, bad=True)

    def test_handoff(self):
        planned = rows("sdr/parts.csv")
        self.assertEqual(Counter((r["legacy_mpn"], ref) for r in planned for ref in r["legacy_refs"].split()),
                         Counter((r["mpn"], r["ref"]) for r in rows("review/bom.csv")))
        self.assertTrue(all(r["lot_origin"] == "UNKNOWN" and r["release"] == "HOLD" for r in planned))
        pins = rows("review/pins.csv")
        count = Counter(x["net"] for x in pins)
        links = rows("sdr/handoff.csv")
        self.assertEqual(Counter((r["legacy_net"], r["legacy_endpoint"]) for r in links if r["legacy_endpoint"]),
                         Counter((x["net"], x["ref"]+"."+x["pin"]) for x in pins if count[x["net"]] == 1))
        targets = Counter(r["target_net"] for r in links)
        self.assertTrue(all(v == 1 for v in targets.values()))
        self.assertEqual({k for k in targets if k.startswith("GT_RX")},
                         {f"GT_RX{i}_{s}" for i in range(8) for s in "PN"})
        self.assertEqual(sum(k.startswith("PCIE_") and k.endswith("_PN") for k in targets), 9)
        ET.parse(IFD/"sdr/system.svg")

    def test_floorplan(self):
        zones = rows("sdr/zones.csv")
        drawing = ET.parse(IFD/"sdr/floorplan.svg")
        used = {}
        for z in zones:
            name = z["zone"]
            self.assertNotIn(name, used)
            x, y, w, h = (int(z[f"{a}_mm"]) for a in ("x", "y", "width", "height"))
            self.assertTrue(0 <= x < x+w <= 160 and 0 <= y < y+h <= 100)
            for other, (a, b, c, d) in used.items():
                self.assertTrue(x+w <= a or a+c <= x or y+h <= b or b+d <= y, (name, other))
            used[name] = (x, y, w, h)
            g = drawing.find(f".//*[@id='{name}']")
            self.assertEqual(g.get("transform"), f"translate({8*x} {8*y})")
            self.assertEqual((int(g[0].get("width")), int(g[0].get("height"))), (8*w, 8*h))
        self.assertTrue({"bracket", "slot", "feed", "ffc_exit", "if", "adc", "jesd", "fpga", "fpc",
                         "pll", "quiet", "gtref", "pcie", "boot", "power", "protect", "flow"} <= used.keys())
        self.assertGreaterEqual(min(used["fpga"][2:]), 31)
        self.assertGreaterEqual(min(used["pll"][2:]), 9)
        chain = [used[k][0] for k in ("if", "adc", "jesd", "fpga", "power")]
        self.assertEqual(chain, sorted(chain))
