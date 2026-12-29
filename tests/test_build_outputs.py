"""Use isolated fixtures. No access to saved project binaries or measurements."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import verify


class BuildOutputs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name).resolve() / "target"
        self.target.mkdir()
        self.run_dir = self.target / "plan/run-test"
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "manifest.toml").write_bytes(b"preserve")
        self.data = b"first"

    def build(self):
        work = Path(os.environ["CARGO_TARGET_DIR"])
        self.assertEqual(work.parent, self.target)
        self.assertEqual(os.environ["CARGO_INCREMENTAL"], "0")
        for rel in verify.OUTPUTS:
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_bytes(self.data)
        (work / "discard.o").write_bytes(b"intermediate")

    def run_build(self, version, action=None):
        before = dict(os.environ)
        try:
            with patch.object(verify, "validate", action or self.build):
                verify.verify(self.target, version)
        finally:
            self.assertTrue(before == dict(os.environ), "verification changed the caller environment")

    def check_files(self, version, expected):
        manifest = json.loads((self.target / "verified.json").read_bytes())
        self.assertEqual(manifest["version"], version)
        self.assertEqual(len(verify.OUTPUTS), 9)
        self.assertEqual(manifest["sha256"], {
            path.as_posix(): hashlib.sha256(expected).hexdigest() for path in verify.OUTPUTS})
        self.assertEqual({p.relative_to(self.target) for p in self.target.rglob("*") if p.is_file()},
                         {*verify.OUTPUTS, Path("verified.json"), Path("plan/run-test/manifest.toml")})
        for path in verify.OUTPUTS:
            self.assertEqual((self.target / path).read_bytes(), expected)
        self.assertEqual((self.run_dir / "manifest.toml").read_bytes(), b"preserve")
        self.assertFalse(list(self.target.glob(".verify-*")))

    def test_repeated_success_replaces_in_place(self):
        self.run_build("0.0.1")
        self.data = b"second"
        self.run_build("0.0.2")
        self.check_files("0.0.2", b"second")

    def test_failure_and_missing_output_preserve_previous(self):
        self.run_build("0.0.1")
        self.data = b"second"

        def fail():
            self.build()
            raise RuntimeError("simulated verification failure")

        def incomplete():
            self.build()
            (Path(os.environ["CARGO_TARGET_DIR"]) / verify.OUTPUTS[-1]).unlink()

        for action, error in [(fail, RuntimeError), (incomplete, ValueError)]:
            with self.assertRaises(error):
                self.run_build("0.0.2", action)
            self.check_files("0.0.1", b"first")

    def test_locked_file_rolls_back_partial_update(self):
        self.run_build("0.0.1")
        self.data = b"second"
        replace = os.replace

        def fail_one(src, dest):
            if dest == self.target / verify.OUTPUTS[2]:
                raise PermissionError("simulated file in use")
            replace(src, dest)

        with patch.object(os, "replace", fail_one), self.assertRaises(PermissionError):
            self.run_build("0.0.2")
        self.check_files("0.0.1", b"first")

    def test_no_external_scratch(self):
        with self.assertRaises(ValueError):
            verify.retain(self.target, self.target.parent, "0.0.1")

    def test_single_cache_path_never_selects_plan(self):
        # Dry-run only, in an isolated Git repository. Ignoring /target/ itself
        # allowed Git to collapse a single metadata match to the whole tree.
        root = self.target.parent
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(LC_ALL="C", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(["git", "init", "-q"], cwd=root, env=env, check=True)
        (root / ".gitignore").write_bytes((verify.ROOT / ".gitignore").read_bytes())
        (self.target / ".rustc_info.json").write_text("{}", encoding="utf8")
        preview = subprocess.check_output(
            ["git", "clean", "--dry-run", "-X", "--", "target/.rustc_info.json"],
            cwd=root, env=env, text=True)
        self.assertEqual(preview.splitlines(), ["Would remove target/.rustc_info.json"])
        self.assertEqual((self.run_dir / "manifest.toml").read_bytes(), b"preserve")
