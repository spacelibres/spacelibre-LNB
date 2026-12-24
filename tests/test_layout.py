from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LayoutTests(unittest.TestCase):
    def test_tracked_files(self):
        top = {".gitattributes", ".gitignore", "AGENTS.md", "CHANGELOG.md",
               "Cargo.lock", "Cargo.toml", "README.md"}
        folders = {".github", ".agents", "proofs", "firmware", "tools", "hardware", "docs", "tests", "data"}
        files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
        for name in filter(None, files):
            with self.subTest(path=name):
                parts = name.split("/")
                if len(parts) == 1:
                    self.assertIn(name, top)
                    continue
                self.assertIn(parts[0], folders)
                if parts[0] == "data":
                    self.assertEqual(parts[1], "reference")
                if name.endswith(".py"):
                    self.assertEqual(parts[0], "tests")
                if name.endswith(".rs"):
                    self.assertIn(parts[0], {"firmware", "tools"})
                if parts[0] in {"firmware", "tools"} and "src" in parts:
                    self.assertTrue(name.endswith(".rs"))
