import csv
import datetime
import os
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text("utf8"))["package"]["version"]


def is_next(old, new):
    return bool(re.fullmatch(r"0\.0\.(0|[1-9][0-9]*)", old)) and (
        new == f"0.0.{int(old.split('.')[-1]) + 1}"
    )


class ProjectTests(unittest.TestCase):
    def test_patch_only(self):
        self.assertTrue(is_next("0.0.0", "0.0.1"))
        self.assertTrue(is_next("0.0.9", "0.0.10"))
        for wrong in ("0.0.0", "0.0.2", "0.1.0", "1.0.0", "0.0.01", "0.0.1-rc"):
            self.assertFalse(is_next("0.0.0", wrong))

    def test_version_history(self):
        log = (ROOT / "CHANGELOG.md").read_text("utf8")
        sections = re.split(r"^## ", log, flags=re.M)[1:]
        self.assertTrue(sections)
        self.assertEqual(VERSION, f"0.0.{len(sections)-1}")
        last = datetime.date.min
        for number, section in enumerate(reversed(sections)):
            header, body = section.split("\n", 1)
            version, date = header.split(" - ")
            self.assertEqual(version, f"[0.0.{number}]")
            self.assertGreaterEqual(datetime.date.fromisoformat(date), last)
            last = datetime.date.fromisoformat(date)
            for name in ("变更", "验证", "限制"):
                self.assertRegex(body, rf"(?m)^### {name}\n- \S.+")
        if os.getenv("GITHUB_REF_TYPE") == "tag":
            self.assertEqual(os.environ["GITHUB_REF_NAME"], "v" + VERSION)

    def test_lock_and_increment(self):
        lock = tomllib.loads((ROOT / "Cargo.lock").read_text("utf8"))
        package = next(p for p in lock["package"] if p["name"] == "spacelibre-lnb")
        self.assertEqual(package["version"], VERSION)
        base = os.getenv("LNB_BASE")
        if not base or not base.strip("0"):
            return
        def previous(path):
            return subprocess.check_output(
                ["git", "show", f"{base}:{path}"], cwd=ROOT
            ).decode("utf8")
        old = tomllib.loads(previous("Cargo.toml"))["package"]["version"]
        self.assertTrue(is_next(old, VERSION), f"{old} -> {VERSION}")
        history = previous("CHANGELOG.md").split("## ", 1)[1]
        self.assertTrue((ROOT / "CHANGELOG.md").read_text("utf8").endswith("## " + history))

    def test_plan(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "plan.csv"
            report = subprocess.check_output(
                ["cargo", "run", "--locked", "--quiet", "--bin", "plan", "--", str(output)],
                cwd=ROOT, text=True,
            )
            self.assertEqual(output.read_bytes(), (ROOT / "channels.csv").read_bytes())
            self.assertEqual(report.splitlines()[0], "SpaceLibre-LNB " + VERSION)
            self.assertIn("gain 40.60 dB, NF 1.75 dB", report)
            self.assertIn("gain 46.60 dB, NF 1.74 dB", report)
            with output.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 8)
        for i, row in enumerate(rows):
            lo = int(row["LO"])
            self.assertEqual(lo, 8850 + i*250)
            self.assertEqual(int(row["RF_mid"]) - lo, 1975)
            self.assertEqual(lo - int(row["Image_low"]), 2100)
            self.assertEqual(lo - int(row["Image_high"]), 1850)
            n = int(row["INT_H_201"], 16)*256 + int(row["INT_L_200"], 16)
            self.assertEqual(n*50, lo)


if __name__ == "__main__":
    unittest.main()
