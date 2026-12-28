import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

from check_version import check_step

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
        # Independent comparison with the immediate parent, also on a clean checkout.
        dirty = subprocess.check_output(["git", "diff", "--name-only", "HEAD"], cwd=ROOT)
        if not dirty and VERSION == "0.0.0":
            return
        tip = ("HEAD^2" if os.getenv("GITHUB_EVENT_NAME") == "pull_request"
               and os.getenv("GITHUB_REF", "").endswith("/merge") else "HEAD")
        base = "HEAD" if dirty else tip + "^"
        def previous(path):
            return subprocess.check_output(["git", "show", f"{base}:{path}"], cwd=ROOT)
        old = tomllib.loads(previous("Cargo.toml").decode())["package"]["version"]
        self.assertTrue(is_next(old, VERSION), f"{old} -> {VERSION}")
        history = previous("CHANGELOG.md").split(b"## ", 1)[1]
        self.assertTrue((ROOT / "CHANGELOG.md").read_bytes().endswith(b"## " + history))


class CommitVersionTests(unittest.TestCase):
    @staticmethod
    def files(n, history="", day="2026-12-29"):
        v = f"0.0.{n}"
        return [
            f'[package]\nname = "spacelibre-lnb"\nversion = "{v}"\n',
            f'[[package]]\nname = "spacelibre-lnb"\nversion = "{v}"\n',
            f"# 变更记录\n\n## [{v}] - {day}\n\n"
            "### 变更\n- 合成测试\n\n### 验证\n- 输入检查\n\n### 限制\n- 无实测\n\n" + history,
        ]

    def test_reject_incomplete_or_rewritten_entry(self):
        base = check_step(self.files(0))
        manifest, lock, log = self.files(1, base[2])
        self.assertEqual(check_step([manifest, lock, log], base)[0], 1)
        for bad in (self.files(0), self.files(2, base[2]), self.files(1),
                    self.files(1, base[2], "2026-12-28"), self.files(1, base[2], "2026-02-29"),
                    [manifest, lock + lock, log], [manifest, lock.replace("0.0.1", "0.0.0"), log],
                    [manifest, lock, log.replace("[0.0.1]", "[0.0.2]")],
                    [manifest, lock, log.replace("- 输入检查", "- ", 1)],
                    [manifest, lock, log.replace("### 限制", "### 验证", 1)],
                    [manifest, lock, log.replace("### 变更", "### 未知", 1)],
                    [manifest, lock, log.replace("合成测试", "改写历史")],
                    [manifest, lock, log + base[2]]):
            with self.subTest(files=bad), self.assertRaises(ValueError):
                check_step(bad, base)

    def test_real_git_index_and_intermediate_commits(self):
        # A disposable local repo, never the user's working tree or Git index.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(("GIT_", "GITHUB_", "LNB_BASE"))}
            def execute(*cmd, success=True):
                result = subprocess.run(cmd, cwd=root, capture_output=True, env=env)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return result.stderr.decode("utf8", "replace")

            def git(*args, success=True):
                return execute("git", *args, success=success)

            def write(files):
                for name, contents in zip(("Cargo.toml", "Cargo.lock", "CHANGELOG.md"),
                                          files, strict=True):
                    (root / name).write_bytes(contents.encode())

            git("init", "-q")
            git("config", "user.name", "Local tests")
            git("config", "user.email", "test@example.invalid")
            git("config", "commit.gpgsign", "false")
            git("config", "core.hooksPath", "tests/hooks")
            initial = self.files(0)
            write(initial)
            git("add", ".")
            git("commit", "-qm", "initial")
            (root / "tests/hooks").mkdir(parents=True)
            for file in ("tests/check_version.py", "tests/hooks/pre-commit"):
                shutil.copyfile(ROOT / file, root / file)
            (root / "tests/hooks/pre-commit").chmod(0o755)
            git("config", "lnb.python", Path(sys.executable).as_posix())
            git("add", "tests")
            self.assertIn("0.0.1", git("commit", "-qm", "reused", success=False))
            next_files = self.files(1, check_step(initial)[2])
            write(next_files)
            git("add", "Cargo.toml", "Cargo.lock")
            self.assertIn("CHANGELOG.md", git("commit", "-qm", "partial", success=False))
            git("add", "CHANGELOG.md")
            git("commit", "-qm", "valid")
            third = self.files(2, check_step(next_files, check_step(initial))[2])
            write(third)
            git("add", ".")
            git("commit", "-qm", "second valid")
            execute(sys.executable, "tests/check_version.py")
            # Simulate a bad earlier commit that a tip-only check would miss.
            git("commit", "--no-verify", "--allow-empty", "-qm", "repeated version")
            write(self.files(3, third[2].split("\n\n", 1)[1]))
            git("add", ".")
            git("commit", "-qm", "valid tip")
            self.assertIn("0.0.3", execute(sys.executable, "tests/check_version.py", success=False))
