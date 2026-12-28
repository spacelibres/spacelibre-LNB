"""Single validation entry point for local work and CI. Does not test hardware."""
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def run(*cmd):
    print("+", *cmd, flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


if __name__ == "__main__":
    version = tomllib.loads((ROOT / "Cargo.toml").read_text("utf8"))["package"]["version"]
    print("version", version, flush=True)
    run(sys.executable, "tests/check_version.py")
    run("rustc", "--version")
    run(sys.executable, "--version")
    run("cargo", "build", "--locked", "--bin", "plan")
    run("cargo", "build", "--locked", "--lib", "--target", "thumbv6m-none-eabi")
    run("cargo", "build", "--locked", "--lib", "--target", "thumbv8m.main-none-eabihf")
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
    run("git", "diff", "--check", "HEAD")
    # Do not accept a stale binary, missing prover or unchecked proof as a pass.
    subprocess.run(["lake", "env", "lean", "-DwarningAsError=true", "LNB.lean"],
                   cwd=ROOT / "proofs", check=True)
    print("Lean LNB.lean OK", flush=True)
