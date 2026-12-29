"""Build and test in a disposable directory. Keep one successful set of outputs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
HOST = ("plan", "iq", "lnb-mcp", "ifd-boot", "ifd-sdr")
ARM = ("thumbv6m-none-eabi", "thumbv8m.main-none-eabihf")
LIB = "libspacelibre_lnb.rlib"
OUTPUTS = (
    *(Path("release") / (tool + (".exe" if os.name == "nt" else "")) for tool in HOST),
    Path("release") / LIB,
    *(Path(triple) / "release" / LIB for triple in ARM),
    Path(ARM[1]) / "release" / "v1-clock",
)
MANIFEST = Path("verified.json")


def run(*cmd):
    print("+", *cmd, flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def require_local(path):
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f"拒绝重定向路径 {path}")


def retain(target, work, version):
    """Replace only named test outputs. The previous manifest is replaced last."""
    hashes = {}
    previous = work / "previous"
    require_local(target)
    require_local(work)
    if work.parent != target:
        raise ValueError("验证目录必须位于本项目 target 下")
    for rel in (*OUTPUTS, MANIFEST):
        src, dest = work / rel, target / rel
        require_local(src)
        require_local(dest)
        if rel != MANIFEST:
            if not src.is_file() or src.stat().st_size == 0:
                raise ValueError(f"缺少构建成果 {rel}")
            with src.open("rb") as stream:
                hashes[rel.as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
        if dest.exists():
            (previous / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, previous / rel)
    (work / MANIFEST).write_text(json.dumps({"version": version, "sha256": hashes},
                                            indent=2) + "\n", encoding="utf8")
    replaced = []
    try:
        for rel in (*OUTPUTS, MANIFEST):
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            os.replace(work / rel, target / rel)
            replaced.append(rel)
    except BaseException:
        for rel in reversed(replaced):
            if (previous / rel).exists():
                os.replace(previous / rel, target / rel)
            else:
                (target / rel).unlink()
        raise


def validate():
    run("rustc", "--version")
    run(sys.executable, "--version")
    run("cargo", "build", "--locked", "--bin", "plan")
    for triple in ARM:
        run("cargo", "build", "--locked", "--lib", "--target", triple)
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
    run("git", "diff", "--check", "HEAD")
    # Do not accept a stale binary, missing prover or unchecked proof as a pass.
    subprocess.run(["lake", "env", "lean", "-DwarningAsError=true", "LNB.lean"],
                   cwd=ROOT / "proofs", check=True)
    print("Lean LNB.lean OK", flush=True)
    run("cargo", "build", "--locked", "--release", "--lib")
    for triple in ARM:
        run("cargo", "build", "--locked", "--release", "--lib", "--target", triple)
    # test_u585 has already linked and checked the actual release ELF in this same tree.
    run("cargo", "build", "--locked", "--release", "--features", "mcp,sdr",
        *(arg for tool in HOST for arg in ("--bin", tool)))


def verify(target, version):
    require_local(target)
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target, prefix=".verify-") as folder:
        # Only this run owns this directory. Never clean a shared Cargo target.
        settings = {"CARGO_TARGET_DIR": folder, "CARGO_INCREMENTAL": "0",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        original = {key: os.environ.get(key) for key in settings}
        try:
            os.environ.update(settings)
            validate()
        finally:
            # Restoring the whole environment can drop empty Git variables on Windows.
            for key, value in original.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        retain(target, Path(folder), version)
    print(f"已保留 {version} 的 {len(OUTPUTS)} 项成果，临时目录已清理", flush=True)


if __name__ == "__main__":
    version = tomllib.loads((ROOT / "Cargo.toml").read_text("utf8"))["package"]["version"]
    print("version", version, flush=True)
    run(sys.executable, "tests/check_version.py")
    verify(ROOT / "target", version)
