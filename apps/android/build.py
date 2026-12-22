#!/usr/bin/env python3
"""Builds Kokpit.apk with the Android SDK tools only (no Gradle, no library).

Needs ANDROID_HOME (platform + build-tools) and a JDK 11 or later (JAVA_HOME or PATH).
With --member it builds the member edition (Kokpit-Membre.apk, app.kokpithub.member): it opens only the
member page, and installs beside the complete one.
A build for one person of the house (app.kokpithub.<name>.member, installs beside the others) already knows the server:
  build.py --member --person papa --label "Kokpit Papa" --server https://<server> --pin <SHA-256 of its certificate> OUT
The APK is signed with a key created on first use in ~/.kokpit-hub/ : keep it, updates must use the same one.
"""
from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

HERE = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"


def newest(folder: Path) -> Path:
    def key(p: Path):
        return [int(n) if n.isdigit() else 0 for n in p.name.replace("android-", "").split(".")]
    found = sorted((p for p in folder.glob("*") if p.is_dir()), key=key)
    if not found:
        sys.exit(f"Nothing installed in {folder}")
    return found[-1]


def run(*command, **env) -> None:
    subprocess.run([str(c) for c in command], check=True, env={**os.environ, **env})


def main() -> None:
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if not sdk:
        sys.exit("Set ANDROID_HOME to your Android SDK folder.")
    tools = newest(Path(sdk) / "build-tools")
    platform = Path(sdk) / "platforms" / "android-35"
    jar = (platform if platform.is_dir() else newest(Path(sdk) / "platforms")) / "android.jar"
    java = Path(os.environ["JAVA_HOME"]) / "bin" if os.environ.get("JAVA_HOME") else None

    def jdk(name: str) -> str:
        return str(java / name) if java else (shutil.which(name) or sys.exit(f"{name} not found"))

    def tool(name: str, script: bool = False) -> Path:
        return tools / (name + ((".bat" if script else ".exe") if WINDOWS else ""))

    ask = argparse.ArgumentParser()
    ask.add_argument("--member", action="store_true")
    ask.add_argument("--person", default="")
    ask.add_argument("--label", default="Kokpit")
    ask.add_argument("--server", default="")
    ask.add_argument("--pin", default="")
    ask.add_argument("out", nargs="?")
    args = ask.parse_args()
    member = args.member
    if (args.person or args.server or args.pin) and not (member and re.fullmatch(r"[a-z][a-z0-9]{0,20}", args.person)
                                                         and re.fullmatch(r"https://[\w.:-]+", args.server)
                                                         and re.fullmatch(r"([0-9A-F]{2}:){31}[0-9A-F]{2}", args.pin)):
        sys.exit("--person NAME needs --member, --server https://... and --pin AA:BB:... (32 bytes)")
    out = Path(args.out if args.out else HERE / "dist" / ("Kokpit-Membre.apk" if member else "Kokpit.apk")).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    keys = Path.home() / ".kokpit-hub"
    store, password = keys / "android.p12", keys / "android.pass"
    if not password.exists():
        keys.mkdir(mode=0o700, exist_ok=True)
        with os.fdopen(os.open(password, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(24))
    env = {"KOKPIT_STORE_PASS": password.read_text().strip()}
    if not store.exists():
        run(jdk("keytool"), "-genkeypair", "-keystore", store, "-storetype", "PKCS12", "-storepass:env",
            "KOKPIT_STORE_PASS", "-alias", "kokpit", "-keyalg", "RSA", "-keysize", "3072", "-validity", "10000",
            "-dname", "CN=Kokpit Hub", **env)

    with tempfile.TemporaryDirectory() as tmp:
        build = Path(tmp)
        raw, aligned, classes, dex = build / "raw.apk", build / "aligned.apk", build / "classes", build / "dex"
        classes.mkdir()
        dex.mkdir()
        run(tool("aapt2"), "compile", "--dir", HERE / "res", "-o", build / "res.zip")
        manifest = build / "AndroidManifest.xml"
        text = (HERE / "AndroidManifest.xml").read_text(encoding="utf-8")
        if member:
            known = "".join(f'<meta-data android:name="kokpit.{k}" android:value={quoteattr(v)}/>'
                            for k, v in (("server", args.server), ("pin", args.pin)) if v)
            text = text.replace('android:label="Kokpit Hub"', f"android:label={quoteattr(args.label)}")
            text = text.replace("    </application>", f"        {known}\n    </application>")
        manifest.write_text(text, encoding="utf-8")
        package = f"app.kokpithub.{args.person}.member" if args.person else "app.kokpithub.member"
        rename = ["--rename-manifest-package", package] if member else []
        run(tool("aapt2"), "link", "--manifest", manifest, *rename, "-I", jar, "-o", raw, build / "res.zip")
        run(jdk("javac"), "--release", "11", "-encoding", "UTF-8", "-classpath", jar, "-d", classes,
            HERE / "MainActivity.java")
        run(tool("d8", script=True), "--min-api", "30", "--lib", jar, "--output", dex, *classes.rglob("*.class"))
        with zipfile.ZipFile(raw, "a", compression=zipfile.ZIP_DEFLATED) as apk:
            apk.write(dex / "classes.dex", "classes.dex")
        run(tool("zipalign"), "-f", "4", raw, aligned)
        run(tool("apksigner", script=True), "sign", "--ks", store, "--ks-key-alias", "kokpit", "--ks-pass",
            "env:KOKPIT_STORE_PASS", "--v4-signing-enabled", "false", "--out", out, aligned, **env)
    run(tool("apksigner", script=True), "verify", out)
    print(out)


if __name__ == "__main__":
    main()
