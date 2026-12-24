import json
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
        requests = []
        def request(method, params):
            requests.append(dict(jsonrpc="2.0", method=method, params=params, id=len(requests)))

        request("tools/list", {})
        request("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                   clientInfo=dict(name="test", version="1")))
        requests.append(dict(jsonrpc="2.0", method="notifications/initialized"))
        request("tools/list", {})
        expected = []
        for slot in range(1, 9):
            request("tools/call", dict(name="lnb_channel", arguments={"slot": slot}))
            n = 172 + slot * 5
            expected.append(dict(slot=slot, rf_mid_MHz=10575+250*slot, lo_MHz=n*50,
                                 if_MHz=1975, divider=n,
                                 writes=[[524, 1], [526, 4], [513, 0], [512, n]]))
        for db in range(32):
            request("tools/call", dict(name="lnb_attenuation", arguments={"db": db}))
            expected.append(dict(db=db, code=31-db))
        for byte in range(256):
            request("tools/call", dict(name="lnb_lock", arguments={"status": byte}))
            expected.append(dict(status=byte, locked=bool(byte % 2)))
        for flags in range(256):
            request("tools/call", dict(name="lnb_a4", arguments={"flags": flags}))
            cc1, cc2, ok, win, ext, req, configured, lock = [
                bool(flags & 2**i) for i in range(8)]
            power = (cc1, cc2) in [(False, True), (False, False)] and ok and req
            on = power and win and not ext and configured
            expected.append(dict(rf_req=power, mcu_on=on, mcu_mute=not (on and lock)))
        for n in range(1, 7):
            request("tools/call", dict(name="lnb_budget", arguments={"scenario": n}))
        for name, args in [
            ("lnb_channel", {"slot": 0}), ("lnb_channel", {"slot": 9}),
            ("lnb_channel", {"slot": "4"}), ("lnb_channel", {"slot": 2.5}),
            ("lnb_channel", {"slot": 1, "write": True}), ("lnb_lock", {"status": 256}),
            ("lnb_attenuation", {"db": 32}), ("lnb_attenuation", {"db": -1}),
            ("unknown", {}),
            ("lnb_a4", {"flags": 256}),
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
                         ["lnb_channel", "lnb_attenuation", "lnb_lock", "lnb_budget", "lnb_iq", "lnb_a4"])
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
