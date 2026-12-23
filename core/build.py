"""Builds the front for Linux, for both processors, into core/bin (committed: a server needs no Rust to install it).

    rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl
    pip install ziglang                  # the C compiler of SQLite, the one part that is not Rust; any system
    python core/build.py                 # `--sqlite`: only what `cargo test`, `cargo clippy` need (.cargo/config.toml)
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
TARGETS = {cpu: f"{cpu}-unknown-linux-musl" for cpu in ("x86_64", "aarch64")}
SQLITE = HERE / "target" / "sqlite"
# one thread per connection, no extension to load
FLAGS = ["-O2", "-g0", "-fPIC", "-fno-sanitize=undefined", "-DNDEBUG", "-DSQLITE_THREADSAFE=2", "-DSQLITE_OMIT_LOAD_EXTENSION",
         "-DSQLITE_DQS=0", "-DHAVE_USLEEP=1", "-DSQLITE_DEFAULT_MEMSTATUS=0"]


def sqlite() -> None:
    """SQLite as a library for each processor, from the source its Rust package holds."""
    meta = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked"], cwd=HERE, check=True,
                                     capture_output=True).stdout)
    found = next(p for p in meta["packages"] if p["name"] == "libsqlite3-sys")
    made, source = f"{found['version']} {FLAGS}", pathlib.Path(found["manifest_path"]).parent / "sqlite3" / "sqlite3.c"
    for cpu in TARGETS:
        out = SQLITE / cpu
        if (out / "made").is_file() and (out / "made").read_text() == made:
            continue
        out.mkdir(parents=True, exist_ok=True)
        zig = [sys.executable, "-m", "ziglang"]
        subprocess.run([*zig, "cc", "-target", f"{cpu}-linux-musl", *FLAGS, "-c", str(source), "-o", str(out / "sqlite3.o")], check=True)
        (out / "libsqlite3.a").unlink(missing_ok=True)
        subprocess.run([*zig, "ar", "rcs", str(out / "libsqlite3.a"), str(out / "sqlite3.o")], check=True)
        # cargo does not see that the library changed
        subprocess.run(["cargo", "clean", "-p", "libsqlite3-sys", "--target", TARGETS[cpu]], cwd=HERE, check=True)
        subprocess.run(["cargo", "clean", "--release", "-p", "libsqlite3-sys", "--target", TARGETS[cpu]], cwd=HERE, check=True)
        (out / "made").write_text(made)


def programs() -> None:
    (HERE / "bin").mkdir(exist_ok=True)
    for cpu, target in TARGETS.items():
        # the messages of a crash name source files: not with the home folder of whoever built it
        env = {**os.environ, "CARGO_ENCODED_RUSTFLAGS": f"--remap-path-prefix={pathlib.Path.home()}=~",
               "SQLITE3_STATIC": "1", "SQLITE3_LIB_DIR": str(SQLITE / cpu)}
        subprocess.run(["cargo", "build", "--release", "--locked", "--target", target], cwd=HERE, env=env, check=True)
        out = HERE / "bin" / f"kokpit-core-{cpu}"
        shutil.copyfile(HERE / "target" / target / "release" / "kokpit-core", out)
        out.chmod(0o755)
        assert os.fsencode(pathlib.Path.home()) not in out.read_bytes()
        print(out, out.stat().st_size)


sqlite()
if "--sqlite" not in sys.argv:
    programs()
