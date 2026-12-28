"""Validate the Git index or every saved version. No file writes or release actions."""
from datetime import date
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
FILES = ("Cargo.toml", "Cargo.lock", "CHANGELOG.md")
TITLE = "# 变更记录\n\n"
FIELDS = ["变更", "验证", "限制"]


def git(*args, **kwargs):
    return subprocess.check_output(["git", *args], cwd=ROOT, **kwargs)


def snapshots(refs):
    # An empty ref means the Git index (including a temporary commit index).
    keys = [f"{ref}:{path}" for ref in refs for path in FILES]
    stream = BytesIO(git("cat-file", "--batch", input="".join(k + "\n" for k in keys).encode()))
    for ref in refs:
        files = []
        for path in FILES:
            info = stream.readline().split()
            if len(info) != 3 or info[1] != b"blob":
                raise ValueError(f"{ref or '暂存区'} 缺少 {path}")
            files.append(stream.read(int(info[2])).decode("utf8"))
            if stream.read(1) != b"\n":
                raise ValueError(f"读取 {path} 失败")
        yield files


def check_step(files, previous=None):
    manifest, lock, log = files
    version = tomllib.loads(manifest)["package"]["version"]
    expected = "0.0.0" if previous is None else f"0.0.{previous[0] + 1}"
    if version != expected:
        raise ValueError(f"Cargo.toml 应为 {expected}，实际为 {version}")
    versions = [p["version"] for p in tomllib.loads(lock)["package"]
                if p["name"] == "spacelibre-lnb" and "source" not in p]
    if versions != [version]:
        raise ValueError(f"Cargo.lock 中的本项目版本必须唯一且等于 {version}")
    if not log.startswith(TITLE):
        raise ValueError("CHANGELOG.md 缺少原有标题")
    entries = log[len(TITLE):]
    header, _, body = entries.partition("\n")
    prefix = f"## [{version}] - "
    if not header.startswith(prefix):
        raise ValueError(f"CHANGELOG.md 首条应为 {prefix}YYYY-MM-DD")
    day = date.fromisoformat(header[len(prefix):])
    if day.isoformat() != header[len(prefix):] or (previous and day < previous[1]):
        raise ValueError("版本日期必须采用 YYYY-MM-DD 且不得倒退")
    # Compare the entire previous entry sequence, including whitespace.
    boundary = re.search(r"^## ", body, re.M)
    first, history = (body[:boundary.start()], body[boundary.start():]) if boundary else (body, "")
    if history != (previous[2] if previous else ""):
        raise ValueError("只能在顶部新增一版，禁止改写、删除或重复历史记录")
    if re.findall(r"^### (变更|验证|限制)$", first, re.M) != FIELDS:
        raise ValueError("必须依次包含唯一的变更、验证、限制小节")
    for name in FIELDS:
        section = first.split(f"### {name}\n", 1)[-1].split("\n### ", 1)[0]
        if not re.match(r"- \S.+", section) or not re.search(r"[\u4e00-\u9fff]", section):
            raise ValueError(f"请在 {name} 小节填写具体中文条目")
    return int(version.split(".")[-1]), day, entries


def check_index():
    head, staged = snapshots(["HEAD", ""])
    # Only the parent version, date and preserved log are needed by the hook.
    parent = tomllib.loads(head[0])["package"]["version"]
    if not re.fullmatch(r"0\.0\.(0|[1-9]\d*)", parent) or not head[2].startswith(TITLE):
        raise ValueError("HEAD 版本或变更记录格式错误")
    day = date.fromisoformat(head[2][len(TITLE):].splitlines()[0].split(" - ")[1])
    return check_step(staged, (int(parent.split(".")[-1]), day, head[2][len(TITLE):]))


def check_history():
    # A GitHub pull_request checkout is a synthetic merge. Audit the actual
    # submitted commits and verify that the merge did not change their metadata.
    synthetic = os.getenv("GITHUB_EVENT_NAME") == "pull_request" and \
        os.getenv("GITHUB_REF", "").endswith("/merge")
    tip = "HEAD^2" if synthetic else "HEAD"
    if synthetic:
        git("diff", "--exit-code", tip, "HEAD", "--", *FILES)
    base = os.getenv("LNB_BASE")
    if base and base.strip("0"):
        git("merge-base", "--is-ancestor", base, tip)
    commits = git("rev-list", "--reverse", "--topo-order", "--parents", tip).decode().splitlines()
    parents = {}
    for line in commits:
        sha, *ancestors = line.split()
        parents[sha] = ancestors[0] if ancestors else None
    saved = {}
    for sha, files in zip(parents, snapshots(parents), strict=True):
        try:
            parent = parents[sha]
            saved[sha] = check_step(files, saved[parent] if parent else None)
        except (ValueError, KeyError) as error:
            raise ValueError(f"{sha[:12]} {error}") from error
    return len(saved)


def check_repository():
    count = check_history()
    print(f"已核对 {count} 次历史提交", flush=True)
    if git("diff", "--name-only", "HEAD", "--"):
        patch, _, _ = check_index()
        if git("diff", "--name-only", "--", *FILES):
            raise ValueError("工作区版本文件与暂存区不同，请核对后重新暂存")
        print(f"已核对暂存版本 0.0.{patch}", flush=True)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--staged"]:
            patch, _, _ = check_index()
            print(f"暂存版本 0.0.{patch} 检查通过")
        elif not sys.argv[1:]:
            check_repository()
        else:
            raise ValueError("用法为 python tests/check_version.py [--staged]")
    except (KeyError, IndexError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"版本校验失败，禁止提交。{error}")
