#!/usr/bin/env python3
"""Builds the two editions of the Windows program into a folder: python apps/windows/build.py [OUT] (default: dist here).
Needs Rust, and link/dist (bash link/build.sh) for the complete one. The builder's own folder never stays in the programs."""
import os, pathlib, shutil, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "dist")
out.mkdir(parents=True, exist_ok=True)
env = {**os.environ, "CARGO_ENCODED_RUSTFLAGS": f"--remap-path-prefix={pathlib.Path.home()}=~"}
for name, more in (("complet", []), ("membre", ["--features", "member"])):
    subprocess.run(["cargo", "build", "--release", "--locked", *more, "--manifest-path", str(HERE / "Cargo.toml")], check=True, env=env)
    exe = HERE / "target" / "release" / "kokpit.exe"
    assert str(pathlib.Path.home()).encode() not in exe.read_bytes(), "the builder's folder is in the program"
    print(shutil.copy2(exe, out / f"Kokpit-Hub-{name}.exe"))
