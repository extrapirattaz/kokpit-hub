"""Installation without root (install.sh run by a normal user): everything in that user's home, a unit of their own
systemd, this machine only, nothing of the system touched; the server then talks to `systemctl --user` and runs
turns as plain processes. install.sh is sourced with MAXXING_INSTALL_LIB=1: nothing on this machine is changed."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from maxxing import cmd_core, config, deps

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "install.sh"


def sh(snippet: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", f'MAXXING_INSTALL_LIB=1 source "{INSTALL}"; set +e; {snippet}'],
                          capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "HOME": "/root", **env})


def test_user_unit_is_the_users_own():
    out = sh('BIN=/home/u/.local/bin/maxxing WORKSPACE=/home/u/maxxing STATE_DIR=/home/u/.harness-maxxing/state; user_unit_text').stdout
    assert "ExecStart=/home/u/.local/bin/maxxing serve" in out
    assert "Environment=MAXXING_STATE=/home/u/.harness-maxxing/state" in out
    assert "KillMode=process" in out            # a running turn (a plain process there) survives a restart
    assert "WantedBy=default.target" in out
    assert "User=" not in out and "MemoryMax" not in out


def test_a_domain_needs_root():
    r = sh('USERMODE=1 ACCESS=domain DOMAIN=ui.example.com; cfg_get() { :; }; choose_access')
    assert r.returncode != 0 and "ACCESS=domain needs root" in r.stdout + r.stderr
    r = sh('USERMODE=1 ACCESS=; has_tty() { false; }; cfg_get() { :; }; choose_access >/dev/null; echo "$ACCESS $BIND"')
    assert r.stdout.split() == ["local", "127.0.0.1"]


def test_the_home_network_is_an_access_of_its_own():
    route = 'has_tty() { false; }; ip() { echo "192.0.2.1 via 192.168.1.1 dev eth0 src %s uid 1000"; }; cfg_get() { :; }; '
    go = 'choose_access >/dev/null; echo "$ACCESS $BIND $PUBLIC_URL"'
    r = sh(route % "192.168.1.20" + "PORT=8787 USERMODE=1 ACCESS=lan; " + go)
    assert r.stdout.split() == ["lan", "192.168.1.20", "http://192.168.1.20:8787"]
    r = sh(route % "203.0.113.9" + "PORT=8787 ACCESS=lan; " + go)                 # a rented server: never offered to the world
    assert r.returncode != 0 and "no address of a private network" in r.stdout + r.stderr
    again = 'has_tty() { false; }; cfg_get() { [ "$1" != bind ] || echo 10.0.0.5; }; ip() { echo "x src 10.0.0.7 uid 0"; }; PORT=8787 USERMODE=1 ACCESS=; '
    assert sh(again + go).stdout.split()[:2] == ["lan", "10.0.0.7"]                # an update keeps the choice


def test_without_root_a_domain_is_not_offered():
    """A rented server: no private address, so nothing but this machine by default (a domain would never answer)."""
    menu = 'USERMODE=1 ACCESS= PORT=8787; is_wsl() { false; }; ip() { :; }; cfg_get() { :; }; has_tty() { [ -z "$ACCESS" ]; }; ask() { eval "$1=%s"; }; choose_access; echo "=$ACCESS"'
    r = sh(menu % '\\$3')
    assert r.stdout.split()[-1] == "=local" and "domain" not in r.stdout, r.stdout + r.stderr
    r = sh(menu % "1")
    assert r.returncode != 0 and "needs root" in r.stdout + r.stderr


def test_missing_packages_are_named_not_installed():
    """Without root nothing is installed: a missing base package stops with the command to type."""
    r = sh('USERMODE=1; pkg_installed() { [ "$1" != git ]; }; apt_get() { echo APT-CALLED; }; user_packages')
    out = r.stdout + r.stderr
    assert r.returncode != 0 and "sudo apt-get install -y git" in out and "APT-CALLED" not in out
    r = sh('USERMODE=1; pkg_installed() { [ "$1" != ffmpeg ]; }; systemctl() { :; }; user_packages')
    assert r.returncode == 0 and "sudo apt-get install -y ffmpeg" in r.stdout


def test_the_sandbox_packages_are_optional_without_root():
    """bubblewrap and socat only serve the Sandbox mode (agent_guard copes without them): their absence warns."""
    for pkg in ("bubblewrap", "socat"):
        r = sh(f'USERMODE=1; pkg_installed() {{ [ "$1" != {pkg} ]; }}; systemctl() {{ :; }}; user_packages')
        assert r.returncode == 0 and f"sudo apt-get install -y {pkg}" in r.stdout, r.stdout + r.stderr


def test_the_users_workspace_is_private(tmp_path):
    """A shared machine is the usual case without root: memory and attachments are not readable by the others."""
    ws = tmp_path / "maxxing"
    r = sh(f'umask 022; USERMODE=1 WORKSPACE={ws} UNIT={tmp_path}/u/harness-maxxing.service; user_unit_text() {{ :; }}; '
           'systemctl() { :; }; service_wait() { :; }; loginctl() { echo yes; }; setup_user_service')
    assert r.returncode == 0, r.stdout + r.stderr
    assert oct(ws.stat().st_mode & 0o777) == "0o700"


def test_the_security_step_is_roots():
    r = sh('USERMODE=1; main --secure')
    assert r.returncode != 0 and "run it as root" in r.stdout + r.stderr


def test_server_talks_to_the_users_systemd(monkeypatch, tmp_path):
    assert config.sd() == ["systemctl"]                       # the tests run as root
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert config.user_mode()
    assert config.sd("journalctl") == ["journalctl", "--user"]
    seen = []
    monkeypatch.setattr(cmd_core, "run", lambda cmd, **k: seen.append(cmd) or (0, "active"))
    monkeypatch.setattr(cmd_core, "SYSTEMD_DIR", tmp_path)
    cmd_core.systemctl("is-active", cmd_core.SERVICE)
    assert seen == [["systemctl", "--user", "is-active", "claude-maxxing"]]


def test_doctor_leaves_the_system_alone(monkeypatch):
    monkeypatch.setattr(cmd_core, "USER_MODE", True)
    monkeypatch.setattr(cmd_core, "_run_ok", lambda *a, **k: (_ for _ in ()).throw(AssertionError("system probed")))
    assert cmd_core.check_security()["level"] == cmd_core.INFO
    assert cmd_core.check_caddy({"public_url": "https://x.example.com"}) is None
    assert cmd_core.check_hardening() is None


def test_components_belong_to_the_user(monkeypatch, tmp_path):
    f = tmp_path / "bin"
    f.write_text("x")
    f.chmod(0o755)
    os.chown(tmp_path, 1000, 1000)
    os.chown(f, 1000, 1000)
    assert deps.foreign_owned(tmp_path) == [str(tmp_path), str(f)] or len(deps.foreign_owned(tmp_path)) == 2
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    assert deps.foreign_owned(tmp_path) == []
    f.chmod(0o775)                                            # writable by the group: still refused
    assert deps.foreign_owned(tmp_path) == [str(f)]


def test_check_mode_never_turns_on_linger(tmp_path):
    """`install.sh --check` ran `loginctl enable-linger` for a normal user: the check changed the system."""
    log = tmp_path / "loginctl.log"
    fake = f'systemctl() {{ return 1; }}; loginctl() {{ echo "$*" >> "{log}"; }}; sleep() {{ :; }}; '
    sh(fake + 'CHECK_ONLY=1; user_systemd')
    assert not log.exists()
    sh(fake + 'user_systemd')
    assert "enable-linger" in log.read_text()
