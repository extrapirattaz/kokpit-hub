"""Builds `kokpit` for Linux, for both processors, into cli/bin (committed, like core/bin: a server needs no Rust).

    rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl
    python cli/build.py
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
    out = HERE / "bin" / f"kokpit-{cpu}"
    shutil.copyfile(HERE / "target" / target / "release" / "kokpit", out)
    out.chmod(0o755)
    assert os.fsencode(pathlib.Path.home()) not in out.read_bytes()
    print(out, out.stat().st_size)
