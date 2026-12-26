"""Single validation entry point for local work and CI. Does not test hardware."""
import os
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
    if not os.getenv("LNB_BASE") and version != "0.0.0":
        # Compare an uncommitted release with HEAD, a committed one with its parent.
        head = subprocess.check_output(["git", "show", "HEAD:Cargo.toml"], cwd=ROOT)
        old = tomllib.loads(head.decode())["package"]["version"]
        os.environ["LNB_BASE"] = "HEAD^" if old == version else "HEAD"
    print("version", version, "base", os.getenv("LNB_BASE", "initial"), flush=True)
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
