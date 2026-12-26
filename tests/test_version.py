import datetime
import os
from pathlib import Path
import re
import subprocess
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
            tag = os.environ["GITHUB_REF_NAME"]
            if tag == "V1":
                # A hardware snapshot is distinct from a v0.0.x software tag.
                import json
                lock = json.loads((ROOT/"hardware/lnb-v1/V1.lock.json").read_bytes())
                self.assertEqual(tag, lock["revision"])
                self.assertEqual(VERSION, lock["software_at_freeze"])
                self.assertEqual(subprocess.check_output(["git","rev-parse","refs/tags/V1^{commit}"],
                                 cwd=ROOT,text=True).strip(), subprocess.check_output(
                                     ["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip())
            else:
                self.assertEqual(tag, "v" + VERSION)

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
