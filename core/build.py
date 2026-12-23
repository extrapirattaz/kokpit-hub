"""Builds the front for Linux, for both processors, into core/bin (committed: a server needs no Rust to install it).

    rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl
    python core/build.py
"""
import os
import pathlib
import shutil
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
(HERE / "bin").mkdir(exist_ok=True)
# the messages of a crash name source files: not with the home folder of whoever built it
env = {**os.environ, "CARGO_ENCODED_RUSTFLAGS": f"--remap-path-prefix={pathlib.Path.home()}=~"}
for cpu in ("x86_64", "aarch64"):
    target = f"{cpu}-unknown-linux-musl"
    subprocess.run(["cargo", "build", "--release", "--locked", "--target", target], cwd=HERE, env=env, check=True)
    out = HERE / "bin" / f"kokpit-core-{cpu}"
    shutil.copyfile(HERE / "target" / target / "release" / "kokpit-core", out)
    out.chmod(0o755)
    assert os.fsencode(pathlib.Path.home()) not in out.read_bytes()
    print(out, out.stat().st_size)
