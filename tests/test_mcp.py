import json
import itertools
import math
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


class McpTests(unittest.TestCase):
    def test_protocol_and_domain(self):
        messages = subprocess.check_output(
            ["cargo", "build", "--locked", "--features", "mcp", "--bin", "lnb-mcp",
             "--message-format=json"], cwd=ROOT, text=True)
        exe = next(item["executable"] for item in map(json.loads, messages.splitlines())
                   if item.get("executable") and item["target"]["name"] == "lnb-mcp")
        self.check_line_pairs(exe)
        requests = []
        def request(method, params):
            requests.append(dict(jsonrpc="2.0", method=method, params=params, id=len(requests)))

        request("tools/list", {})
        request("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                   clientInfo=dict(name="test", version="1")))
        requests.append(dict(jsonrpc="2.0", method="notifications/initialized"))
        request("tools/list", {})
        expected = []
        def continuity(rows, labels):
            request("tools/call", dict(name="lnb_continuity", arguments={"blocks": rows}))
            trace = []
            for label in labels:
                k = label if isinstance(label, int) else None
                state = "Slip" if k is not None else label
                trace.append(dict(lock_qualified=state != "Invalid", state=state,
                                  candidate_cycles=k, join_previous=state == "Track"))
            expected.append(dict(trace=trace, hardware_run=False))
        def block(i, delta=0, flags=15, epoch=7, status=1):
            return [i*250000,250000,900+i*250000,epoch,status,flags,
                    250100*i+delta,250100,20000]
        for k in (-9,-1,0,1,9):
            for err in (-20001,-20000,0,20000,20001,500000):
                label = "Uncertain" if abs(err)>20000 else (k or "Track")
                continuity([block(0),block(1),block(2,k*1000000+err),block(3)],
                           ["Invalid","Acquire",label,"Track" if label=="Track" else "Acquire"])
        for j in (0,2):
            for gap in (-250000,-1,1,250000):
                bad = block(2)
                bad[j] += gap
                continuity([block(0),block(1),bad], ["Invalid","Acquire","Gap"])
        for bad in (block(2,status=None),block(2,status=0),block(2,flags=14),
                    block(2,flags=13),block(2,flags=11)):
            continuity([block(0),block(1),bad,block(3),block(4),block(5)],
                       ["Invalid","Acquire","Invalid","Invalid","Acquire","Track"])
        continuity([block(0),block(1),block(2,epoch=8),block(3,epoch=8)],
                   ["Invalid","Acquire","Invalid","Acquire"])
        uncertain = block(2)
        uncertain[-1] = 500000
        continuity([block(0),block(1),uncertain], ["Invalid","Acquire","Uncertain"])
        # Independent rational reference, including strict equality and max operands.
        for area,perimeter,width in [(60000,1000,200),(78000,1120,260),(66000,1000,150),
                                      (66001,1000,151),(65999,1000,149),(1,4,1),
                                      (2**32-1,2**32-1,2**32-1)]:
            for foil in (1,80,100,120,127,150,1000):
                request("tools/call",dict(name="lnb_ifd_stencil",arguments=dict(
                    area_um2=area,perimeter_um=perimeter,width_um=width,foil_um=foil)))
                release = Fraction(area,perimeter*foil)>Fraction(66,100)
                aspect = Fraction(width,foil)>Fraction(3,2)
                expected.append(dict(area_ratio=[area,perimeter*foil],aspect_ratio=[width,foil],
                                     area_ok=release,aspect_ok=aspect,geometry_ok=release and aspect,
                                     production_approved=False))
        # Geometric fixtures, not PCB traces. Positive angles are CCW in y-up axes.
        # Independent edge coordinates in nanometres, including a shifted slot,
        # unequal pad widths, a half-micron boundary and a physical overlap.
        for l, r, slot, d in itertools.product((650,700,701,750,751), (650,700,750),
                                               (1800,1840,1900,1960), (-300,-1,0,1,300)):
            request("tools/call", dict(name="lnb_ifd_key", arguments=dict(
                left_um=l, right_um=r, slot_um=slot, offset_um=d)))
            key_left = 1000*d - 500*slot
            key_right = 1000*d + 500*slot
            a = key_left - (-1500000+500*l)
            b = (1500000-500*r) - key_right
            expected.append(dict(left_nm=a,right_nm=b,minimum_nm=min(a,b),
                                 widths_in_range=650<=l<=750 and 650<=r<=750 and 1840<=slot<=1960,
                                 at_least_200um=a>=200000 and b>=200000,
                                 at_least_300um=a>=300000 and b>=300000,approved=False))
        def junction(rows, joins, tips=2, failures=()):
            request("tools/call", dict(name="lnb_ifd_routes", arguments={"segments": rows}))
            expected.append(dict(segments=len(rows), arcs=sum(r[4] != 0 for r in rows),
                smooth_joins=joins, tips=tips, scope="shared_endpoints_only",
                hardware_run=False, violations=[
                    dict(at_nm=point, segments=indices, reason=reason)
                    for point, indices, reason in failures]))
        line = [0, 0, 100, 0, 0]
        arc = [100, 0, 200, 100, 90_000_000]
        rise = [200, 100, 200, 200, 0]
        sharp = ([100, 0], [0, 1], "sharp_or_reversed")
        junction([line, arc, rise], 2)
        junction([rise, line, [200, 100, 100, 0, -90_000_000]], 2)
        junction([line, arc, [200, 100, 300, 200, -90_000_000]], 2)
        junction([line, [200, 0, 100, 0, 0]], 1)
        junction([line, [100, 0, 100, 100, 0]], 0, failures=[sharp])
        junction([line, [100, 0, 200, 100, 0], rise], 0, failures=[
            sharp, ([200, 100], [1, 2], "sharp_or_reversed")])
        junction([line, [100, 0, 50, 0, 0]], 0, failures=[sharp])
        junction([line, [100, 0, 1_000_000, 1, 0]], 0, failures=[sharp])
        # A 45 degree chord with half-sweep 44.995 vs 44.994 degrees.
        junction([line, [100, 0, 200, 100, 89_990_000]], 1)
        junction([line, [100, 0, 200, 100, 89_988_000]], 0,
                 failures=[([100, 0], [0, 1], "not_tangent")])
        junction([line, arc, [100, 0, 200, 0, 0]], 0, 3,
                 [([100, 0], [0, 1, 2], "branch")])
        junction([line, rise], 0, 4)  # Unconnected tips require a separate netlist check.
        for slot in range(1, 9):
            request("tools/call", dict(name="lnb_ifd", arguments={"slot": slot}))
            rf = (10575 + 250*slot) * 10**6
            rate = 1_475_000_000
            # Independent nearest signed tuning word, then project to unsigned phase.
            word = round(Fraction(-500_000_000 * 2**32, rate)) % 2**32
            residual = Fraction(word, 2**32) * rate - 975_000_000
            expected.append(dict(
                board="SpaceLibre-IFD", stage="design", hardware_run=False, slot=slot,
                rf_Hz=[rf-125_000_000, rf, rf+125_000_000], lo_Hz=rf-1_975_000_000,
                if_Hz=[1_850_000_000, 1_975_000_000, 2_100_000_000],
                model_grid_offset_Hz_ratio=[240_000_000 // 1024, 2],
                model_iq_per_frame_ratio=[368_750_000, 750],
                test_Hz=[1_855_000_000, 2_095_000_000], ref_Hz=25_000_000, adc_Sps=rate,
                alias_Hz=[375_000_000, 500_000_000, 625_000_000],
                fs_over_4_clearance_Hz=6_250_000, nco_word=word,
                residual_Hz_ratio=[int(residual * 2**32), 2**32], iq_Sps=368_750_000,
                protected_Hz=295_000_000, edge_margin_Hz=22_500_000,
                jesd_lanes=4, jesd_lane_bps=3_687_500_000, pcie_gen=3, pcie_lanes=4,
                pcie_encoding_ceiling_Bps_floor=3_938_461_538,
                payload_Bps=1_475_000_000, payload_B_per_min=88_500_000_000))
            legacy = expected[-1]
            request("tools/call", dict(name="lnb_ifd", arguments={"slot": slot, "lnb_revision": "V1"}))
            expected.append(dict(legacy, lnb_revision="V1", nco_preset=0))
            request("tools/call", dict(name="lnb_ifd", arguments={"slot": slot, "lnb_revision": "V2"}))
            lo = (8825, 9075, 9325, 9575, 9825, 10075, 10325, 10575)[slot-1] * 10**6
            w2 = round(Fraction(-525_000_000 * 2**32, rate)) % 2**32
            expected.append(dict(
                legacy, lnb_revision="V2", nco_preset=1, lo_Hz=lo,
                if_Hz=[1_875_000_000, 2_000_000_000, 2_125_000_000],
                test_Hz=[1_880_000_000, 2_120_000_000], nco_word=w2,
                alias_Hz=[400_000_000, 525_000_000, 650_000_000],
                fs_over_4_clearance_Hz=31_250_000,
                residual_Hz_ratio=[w2*rate - 950_000_000*2**32, 2**32]))
            request("tools/call", dict(name="lnb_v2", arguments={"slot": slot}))
            image = [lo - freq for freq in reversed(expected[-1]["if_Hz"])]
            vco = Fraction(25_000_000, 15) * 144
            self.assertEqual((vco, vco/4, vco/5), (240_000_000, 60_000_000, 48_000_000))
            expected.append(dict(
                board="SpaceLibre-LNB V2", stage="architecture", slot=slot, hardware_run=False,
                origin_verified=False, pcb_released=False, soc_candidate="GD32F405RET6",
                converter_candidate="KTD1025QA", lna_candidate="KTD358",
                converter_mpn=None, rf_Hz=expected[-1]["rf_Hz"], if_Hz=expected[-1]["if_Hz"],
                lo_Hz=lo, lo_over_ref=Fraction(lo, 25_000_000), image_Hz=image,
                ref_Hz=25_000_000, pll_vco_Hz=vco, cpu_Hz=vco/4, usb_Hz=vco/5,
                j4_18="always_on_high_z_load", j4_20="reserved_high_z"))
            request("tools/call", dict(name="lnb_channel", arguments={"slot": slot}))
            n = 172 + slot * 5
            expected.append(dict(slot=slot, rf_mid_MHz=10575+250*slot, lo_MHz=n*50,
                                 cold_init=[[0, 153], [0, 24], [259, 0], [555, 11], [559, 39],
                                            [776, 2], [777, 51], [778, 72], [781, 9], [782, 9], [768, 31]],
                                 after_cold_init=[768, 11],
                                 if_MHz=1975, divider=n, before_tuning=[[259, 1], [590, 1]],
                                 writes=[[524, 1], [526, 4], [513, 0], [512, n]]))
        for db in range(32):
            request("tools/call", dict(name="lnb_attenuation", arguments={"db": db}))
            expected.append(dict(db=db, code=31-db))
        for byte in range(256):
            request("tools/call", dict(name="lnb_lock", arguments={"status": byte}))
            expected.append(dict(status=byte, locked=bool(byte % 2)))
        for flags in range(256):
            request("tools/call", dict(name="lnb_v1", arguments={"flags": flags}))
            cc1, cc2, reserved2, reserved3, ext, req, configured, lock = [
                bool(flags & 2**i) for i in range(8)]
            power = (cc1, cc2) in [(False, True), (False, False)] and not (reserved2 or reserved3) and req
            on = power and not ext and configured
            expected.append(dict(rf_req=power, mcu_on=on, mcu_mute=not (on and lock)))
        request("tools/call", dict(name="lnb_section", arguments=dict(vacuum_ff_m=40000, loaded_ff_m=160000)))
        expected.append(dict(z_ohm=1e15/(299792458*80000), eps_eff=4.0))
        request("tools/call", dict(name="lnb_ifd_boot",
                                   arguments={"steps":[3,7,15,31,63,127,255,247,255,0,256]}))
        expected.append(dict(trace=[25,26,43,76,141,141,270,535,535,16,535],
                             hardware_run=False, stream_authorized=False, manufacturing_released=False))
        for n in range(1, 7):
            request("tools/call", dict(name="lnb_budget", arguments={"scenario": n}))
        for name, args in [
            ("lnb_ifd_boot", {"steps":[]}),
            ("lnb_ifd_boot", {"steps":[0]*257}),
            ("lnb_ifd_boot", {"steps":[-1]}),
            ("lnb_ifd_boot", {"steps":[512]}),
            ("lnb_ifd_boot", {"steps":[3], "hw":True}),
            ("lnb_sdr", {"slot": 4}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "variant": "other"}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "variant": "ADI", "raw_words": [0]*193}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "raw_words": [0]*192}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "raw_words": [0]*1025}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "raw_words": [4096]*193}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "headers": [[0]*64]}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "headers": []}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V3"}),
            ("lnb_sdr", {"slot": 4, "lnb_revision": "V1", "write": True}),
            ("lnb_sdr", {"slot": 0, "lnb_revision": "V1"}),
            ("lnb_sdr", {"slot": 9, "lnb_revision": "V2"}),
            ("lnb_ifd_stencil", {}),
            ("lnb_ifd_stencil", dict(area_um2=60000,perimeter_um=1000,width_um=0,foil_um=80)),
            ("lnb_ifd_stencil", dict(area_um2=2**32,perimeter_um=1000,width_um=200,foil_um=80)),
            ("lnb_ifd_stencil", dict(area_um2=60000,perimeter_um=1000,width_um=200,foil_um=1001)),
            ("lnb_ifd_stencil", dict(area_um2=60000,perimeter_um=-1,width_um=200,foil_um=80)),
            ("lnb_ifd_stencil", dict(area_um2=1.1,perimeter_um=1000,width_um=200,foil_um=80)),
            ("lnb_ifd_stencil", dict(area_um2=60000,perimeter_um=1000,width_um=200,foil_um=80,x=0)),
            ("lnb_ifd_key", {}),
            ("lnb_ifd_key", dict(left_um=700,right_um=0,slot_um=1900,offset_um=1)),
            ("lnb_ifd_key", dict(left_um=700,right_um=700,slot_um=1900,offset_um=1501)),
            ("lnb_ifd_key", dict(left_um=700,right_um=700,slot_um=1900,offset_um=1.25)),
            ("lnb_ifd_key", dict(left_um=700,right_um=700,slot_um=1900,offset_um=0,extra=1)),
            ("lnb_ifd_routes", {"segments": []}),
            ("lnb_ifd_routes", {"segments": [line], "inspect_lines": 1}),
            ("lnb_ifd_routes", {"segments": [line], "inspect_lines": True, "unknown": False}),
            ("lnb_ifd_routes", {"segments": [[1, 2, 1, 2, 1]]}),
            ("lnb_ifd_routes", {"segments": [[0, 0, 1, 2, 360000000]]}),
            ("lnb_ifd_routes", {"segments": [[0, 0, 1, 2, 1.25]]}),
            ("lnb_v2", {"slot": 0}), ("lnb_v2", {"slot": 9}),
            ("lnb_v2", {"slot": True}), ("lnb_v2", {"slot": 2.5}),
            ("lnb_v2", {"slot": "4"}), ("lnb_v2", {"slot": 1, "write": True}),
            ("lnb_ifd", {"slot": 4, "lnb_revision": None}),
            ("lnb_ifd", {"slot": 4, "lnb_revision": "V3"}),
            ("lnb_ifd", {"slot": 4, "lnb_revision": 2}),
            ("lnb_ifd", {"slot": 4, "lnb_revision": "V2", "write": True}),
            ("lnb_channel", {"slot": 4, "lnb_revision": "V2"}),
            ("lnb_v2", {"slot": 4, "lnb_revision": "V1"}),
            ("lnb_ifd", {"slot": 0}), ("lnb_ifd", {"slot": 9}),
            ("lnb_ifd", {"slot": "4"}), ("lnb_ifd", {"slot": 1, "write": True}),
            ("lnb_channel", {"slot": 0}), ("lnb_channel", {"slot": 9}),
            ("lnb_channel", {"slot": "4"}), ("lnb_channel", {"slot": 2.5}),
            ("lnb_channel", {"slot": 1, "write": True}), ("lnb_lock", {"status": 256}),
            ("lnb_attenuation", {"db": 32}), ("lnb_attenuation", {"db": -1}),
            ("lnb_continuity", {"blocks":[]}),
            ("lnb_continuity", {"blocks":[block(0, flags=16)]}),
            ("lnb_continuity", {"blocks":[block(0, status=256)]}),
            ("lnb_continuity", {"blocks":[block(0)[:-1]]}),
            ("unknown", {}),
            ("lnb_v1", {"flags": 256}),
            ("lnb_window", {"edge": 4}),
            ("lnb_shunt", {"edge": 2}),
            ("lnb_wav", {"recording": 0}),
            ("lnb_thermal", {"scenario": 8}),
            ("lnb_isolation", {"cap_uf": 21}),
            ("lnb_set_range", {}),
            ("lnb_screen", {}),
            ("lnb_supervise", {"ticks":[]}),
            ("lnb_supervise", {"ticks":[[8192,0,0,0]]}),
            ("lnb_supervise", {"ticks":[[0,-1,0,0]]}),
            ("lnb_supervise", {"ticks":[[0,0,0]]}),
            ("lnb_supervise", {"ticks":[[0,0,0,0]]*129}),
            ("lnb_screen", dict(rail="PLL", min_uv=2, max_uv=1, enable_min_uv=0, enable_max_uv=1)),
            ("lnb_section", dict(vacuum_ff_m=0, loaded_ff_m=1)),
            ("lnb_section", dict(vacuum_ff_m=2, loaded_ff_m=1)),
            ("lnb_set_range", dict(i_min_na=100001, i_max_na=100000, extra_uv=0)),
            ("lnb_set_range", dict(i_min_na=98000, i_max_na=102000, extra_uv=-1)),
            ("lnb_budget", {"scenario": 7}),
            ("lnb_iq", {"slot": 5}),
        ]:
            request("tools/call", dict(name=name, arguments=args))
        request("tools/call", dict(name="lnb_iq", arguments={"slot": 4}))
        with tempfile.TemporaryDirectory() as folder:
            run = subprocess.run([exe], input="".join(json.dumps(r)+"\n" for r in requests),
                                 cwd=folder, text=True, capture_output=True, timeout=20, check=True)
            self.assertFalse(list(Path(folder).iterdir()))
        self.assertEqual(run.stderr, "")
        replies = list(map(json.loads, run.stdout.splitlines()))
        self.assertEqual([r["id"] for r in replies], [r["id"] for r in requests if "id" in r])
        self.assertEqual(replies[0]["error"]["code"], -32002)
        version = tomllib.loads((ROOT/"Cargo.toml").read_text("utf8"))["package"]["version"]
        self.assertEqual(replies[1]["result"]["serverInfo"]["version"], version)
        self.assertEqual([t["name"] for t in replies[2]["result"]["tools"]],
                         ["lnb_v2", "lnb_ifd", "lnb_channel", "lnb_attenuation", "lnb_lock", "lnb_budget", "lnb_iq",
                          "lnb_v1", "lnb_thermal", "lnb_wav", "lnb_section", "lnb_continuity", "lnb_sdr", "lnb_ifd_key", "lnb_ifd_stencil", "lnb_ifd_routes", "lnb_receiver", "lnb_ifd_boot", "lnb_ifd_session", "lnb_ifd_aux", "lnb_ifd_multiband"])
        ifd = next(t for t in replies[2]["result"]["tools"] if t["name"] == "lnb_ifd")
        self.assertEqual(ifd["inputSchema"]["properties"]["lnb_revision"],
                         dict(type="string", enum=["V1", "V2"], default="V1"))
        for idx, data in enumerate(expected, 3):
            value = json.loads(replies[idx]["result"]["content"][0]["text"])
            self.assertEqual(value, dict(kind="calculated", version=version, result=data))
        start = 3 + len(expected)
        for i, reply in enumerate(replies[start:start+6]):
            data = json.loads(reply["result"]["content"][0]["text"])
            self.assertEqual(data["kind"], "calculated")
            row = data["result"]
            self.assertEqual(row["scenario"], i+1)
            self.assertEqual(row["input_loss_dB"], [0.2, 0.4, 0.7][i//2])
            self.assertEqual(row["ic_gain_dB"], [21, 27][i%2])
            self.assertAlmostEqual(row["gain_dB"], [40.8,46.8,40.6,46.6,40.3,46.3][i])
            self.assertAlmostEqual(row["nf_dB"], [1.55,1.54,1.75,1.74,2.05,2.04][i], delta=0.005001)
            self.assertAlmostEqual(row["noise_240MHz_dBm"], [-47.84,-41.86][i%2], delta=0.005001)
        for reply in replies[start+6:-1]:
            self.assertEqual(reply["error"]["code"], -32602)
        self.assertTrue(replies[-1]["result"]["isError"])

    def check_line_pairs(self, exe):
        from test_ifd_session import batch

        # Independent orientation test, including reversed order and
        # nanometre offsets at the input extremes. No rational division.
        def orient(a,b,p):
            return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])

        def interior(a,b,p):
            return orient(a,b,p)==0 and sum((x-u)*(x-v) for x,u,v in zip(p,a,b))<0

        def reason(a,b,c,d):
            x,y = orient(a,b,c),orient(a,b,d)
            u,v = orient(c,d,a),orient(c,d,b)
            if x*y<0 and u*v<0:
                return "crossing"
            in_body = (interior(a,b,c) or interior(a,b,d) or
                       interior(c,d,a) or interior(c,d,b))
            if x==y==0:
                return "overlap" if in_body or {a,b}=={c,d} else None
            return "tee" if in_body else None

        grid = list(itertools.product((-1,0,1),repeat=2))
        lines = list(itertools.combinations(grid,2))
        m = 2_000_000_000
        lines.extend([((-m,-m),(m,m)), ((m,-m),(-m,m)), ((-m,-m+1),(m,m-1))])
        # Keep a nonzero-sweep chord between the two straight segments.
        # Its interior must never be used as a line. Indices stay original.
        cases, labels = [], []
        for (a,b),(c,d) in itertools.product(lines,repeat=2):
            cases.append(dict(inspect_lines=True,segments=[
                [*a,*b,0], [9,8,7,6,90000000], [*d,*c,0]]))
            labels.append(reason(a,b,c,d))
        cases.append(dict(inspect_lines=True,segments=[[0,0,0,1,0]]*20))
        output = batch(exe,cases,"lnb_ifd_routes")
        many = output.pop()["line_pairs"]
        self.assertEqual((many["overlaps"],len(many["findings"]),many["truncated"]),(190,128,True))
        for (case,expected,result) in zip(cases[:-1],labels,output,strict=True):
            self.assertEqual(result["line_pairs"],dict(lines=2, overlaps=int(expected=="overlap"),
                crossings=int(expected=="crossing"), tees=int(expected=="tee"), truncated=False,
                findings=[dict(segments=[0,2],reason=expected)] if expected else []),case)
