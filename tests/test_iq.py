"""Offline tests with generated fixtures, no network or third-party recordings."""
import csv
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class IQTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = subprocess.check_output(["cargo", "build", "--locked", "--bin", "iq",
                                         "--features", "iq", "--message-format=json"],
                                        cwd=ROOT, text=True)
        cls.exe = next(m["executable"] for m in map(json.loads, lines.splitlines())
                       if m.get("executable") and m["target"]["name"] == "iq")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def invoke(self, *args):
        return subprocess.run([self.exe, *args], cwd=self.work, text=True,
                              capture_output=True, timeout=45)

    def test_iq_tones(self):
        for source, name, fmt, k in [("fixture","fixture.cf32","<ff",8),
                                      ("fixture16","fixture.ci16","<hh",-8)]:
            data = bytearray()
            for i in range(4096):
                phase = math.tau*k*i/4096
                x = (16000*math.cos(phase),16000*math.sin(phase))
                data.extend(struct.pack(fmt, *(map(round, x) if fmt=="<hh" else x)))
            (self.work/name).write_bytes(data)
            result = self.invoke(source, "tone")
            self.assertEqual(result.returncode, 0, result.stderr)
            path = self.work/result.stdout.strip()
            m = json.loads(path.read_text("utf8"))
            self.assertEqual(m["source_kind"], "synthetic")
            self.assertEqual(m["source_sha256"], hashlib.sha256(data).hexdigest())
            for f, sha in m["sha256"].items():
                self.assertEqual(hashlib.sha256((path.parent/f).read_bytes()).hexdigest(), sha)
            with (path.parent/"psd.csv").open() as file:
                rows = list(csv.reader(file))[1:]
            self.assertEqual(len(rows), 4096)
            power = [float(r[1])*m["df_Hz"] for r in rows]
            # A periodic Hann window puts 2/3 in the central bin, 1/6 in each neighbor.
            for d, fraction in [(-1,1/6),(0,2/3),(1,1/6)]:
                self.assertAlmostEqual(power[2048+k+d]/16000**2, fraction, delta=0.0001)
            self.assertEqual(m["obw99_Hz"], 3*50e6/4096)
            self.assertAlmostEqual(m["simulation"]["checked_shift_Hz"], 12500, delta=0.001)
            with (path.parent/"offset.csv").open() as file:
                self.assertEqual(float(list(csv.reader(file))[1][1]), k*50e6/4096)
            with (path.parent/"simulation.csv").open() as file:
                self.assertAlmostEqual(float(list(csv.reader(file))[1][2]), -62500, delta=0.001)
            self.assertIsNone(m["doppler_Hz"])
            self.assertNotEqual(self.invoke(source, "tone").returncode, 0)

    def test_reject_corruption(self):
        for payload in (bytes(4096*8), b"x"*32769, struct.pack("<ff",math.nan,1)*4096):
            (self.work/"fixture.cf32").write_bytes(payload)
            self.assertNotEqual(self.invoke("fixture","bad").returncode, 0)
        for args in [("4","missing"), ("6","../bad"), ("fixture",".."), ("9","test")]:
            self.assertNotEqual(self.invoke(*args).returncode, 0)
        self.assertFalse((self.work/"data/derived").exists())

    def test_tampered_manifest(self):
        d = self.work/"data/raw/ucsd-0708de99"
        d.mkdir(parents=True)
        (d/"manifest.json").write_text('{"payload":"../../outside"}')
        result = self.invoke("4","bad")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("metadata mismatch",result.stderr)
