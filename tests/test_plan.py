"""Check the Rust program in isolated working directories, never on measurement files."""
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "data/reference"


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        messages = subprocess.check_output(
            ["cargo", "build", "--bin", "plan", "--locked", "--message-format=json"],
            cwd=ROOT, text=True,
        )
        cls.exe = next(item["executable"] for item in map(json.loads, messages.splitlines())
                       if item.get("executable") and item["target"]["name"] == "plan")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.output = self.work / "target/plan/run-test01"

    def invoke(self, *args):
        return subprocess.run([self.exe, *args], cwd=self.work, capture_output=True)

    def generate(self):
        result = self.invoke("--run", "test01")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout.splitlines(), [b"target/plan/run-test01/manifest.toml"])
        self.assertEqual({p.name for p in self.output.iterdir()},
                         {"channels.csv", "budget.csv", "manifest.toml"})

    def test_invalid_input_has_no_side_effects(self):
        for args in [(), ("--run",), ("--run", ""), ("--run", "../raw"),
                     ("--run", "x" * 49), ("--run", "a", "b"), ("channels.csv",),
                     ("--bad", "a"), ("--run", "x.y")]:
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertTrue(result.stderr)
                self.assertFalse(list(self.work.iterdir()))

    def test_refuse_overwrite(self):
        self.generate()
        file = self.output / "channels.csv"
        file.write_bytes(b"test-only sentinel")
        result = self.invoke("--run", "test01")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertTrue(result.stderr)
        self.assertEqual(file.read_bytes(), b"test-only sentinel")

    def test_manifest(self):
        self.generate()
        meta = tomllib.loads((self.output / "manifest.toml").read_text("utf8"))
        version = tomllib.loads((ROOT / "Cargo.toml").read_text("utf8"))["package"]["version"]
        self.assertEqual(meta, dict(schema=1, kind="calculated", version=version,
                                    run="test01", reference_MHz=25, if_MHz=1975))

    def test_channels_and_reference_integrity(self):
        self.generate()
        baseline = (REF / "channels.csv").read_bytes()
        meta = tomllib.loads((REF / "channels.toml").read_text("utf8"))
        self.assertEqual(meta["kind"], "calculated")
        self.assertEqual(hashlib.sha256(baseline).hexdigest(), meta["sha256"])
        output = (self.output / "channels.csv").read_bytes()
        self.assertEqual(output, baseline)
        rows = list(csv.reader(output.decode("utf-8-sig").splitlines()))
        self.assertEqual(len(rows), 9)
        for index, row in enumerate(rows[1:]):
            low = 10700 + 250 * index
            lo = low - 1850
            n = lo // 50
            self.assertEqual(row, list(map(str, [
                index+1, low, low+125, low+250, lo, n, "0x00", f"0x{n:02X}",
                lo-2100, lo-1850, lo-1975, low+5, low+245,
            ])))

    def test_budget_all_rows(self):
        self.generate()
        rows = list(csv.reader((self.output / "budget.csv").read_text("utf8").splitlines()))
        self.assertEqual(rows[0], ["input_loss_dB", "ic_gain_dB", "gain_dB", "nf_dB",
                                   "noise_240MHz_dBm"])
        cases = [(loss, g, nf) for loss in (0.2, 0.4, 0.7) for g, nf in ((21, 5.2), (27, 4.2))]
        self.assertEqual(len(rows), 1 + len(cases))
        for row, (loss, g, nf) in zip(rows[1:], cases, strict=True):
            a, b, gain, noise, output = map(float, row)
            self.assertEqual((a, b), (loss, g))
            # Independent closed form of Friis with passive input and output loss.
            expected_gain = 24 - loss - 2 + g - 2
            factor = (10**0.13 + (10**((2+nf)/10)-1)/10**2.4
                      + (10**0.2-1)/10**((22+g)/10))
            expected_nf = loss + 10*math.log10(factor)
            total = -174 + 10*math.log10(240e6) + expected_gain + expected_nf
            for actual, expected in zip((gain, noise, output), (expected_gain, expected_nf, total)):
                self.assertTrue(math.isfinite(actual))
                self.assertAlmostEqual(actual, expected, delta=0.005001)
