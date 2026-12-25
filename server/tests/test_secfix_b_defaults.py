"""Lot B: safe defaults, and what doctor says of them."""
import argparse
import json

from maxxing import cmd_core, config


def _init(monkeypatch, mx):
    for name, value in (("install_skills", lambda: []), ("claude_settings_defaults", lambda: False),
                        ("ensure_jobs_slice", lambda: ""), ("ensure_service_memory", lambda: ""),
                        ("ensure_cpu_slices", lambda *_: "")):
        monkeypatch.setattr(cmd_core, name, value)
    a = argparse.Namespace(workspace=None, files_root=None, port=None, bind=None, public_url=None, timezone=None,
                           language=None, system_clock=None, claude_dir=None, secret_from_stdin=None, no_crons=True)
    return mx["ws"], cmd_core.do_init(a)


def test_a_new_install_uses_the_harnesss_own_automatic_mode(client, monkeypatch, mx):
    _init(monkeypatch, mx)
    assert "permission_mode" not in json.loads(config.config_path().read_text())
    assert client.get("/api/claude/status").json()["permission_mode"] == "auto" and cmd_core.check_permissions()["level"] == cmd_core.OK
    config.update_config(permission_mode="sandbox")                   # a choice of before 1.0, which had no walls either
    assert client.get("/api/claude/status").json()["permission_mode"] == "auto"


def test_full_access_chosen_is_said(client):
    assert client.put("/api/claude/settings", json={"permission_mode": "bypass"}).status_code == 200
    assert client.get("/api/claude/status").json()["permission_mode"] == "bypass"
    assert cmd_core.check_permissions()["level"] == cmd_core.INFO


def test_the_memory_compaction_job_keeps_full_access():
    assert cmd_core.COMPACTION_JOB["permission_mode"] == "bypass"


def test_the_answer_given_at_the_installation_is_kept(monkeypatch, mx):
    from maxxing import register
    for name, value in (("install_skills", lambda: []), ("claude_settings_defaults", lambda: False),
                        ("ensure_jobs_slice", lambda: ""), ("ensure_service_memory", lambda: ""),
                        ("ensure_cpu_slices", lambda *_: "")):
        monkeypatch.setattr(cmd_core, name, value)
    a = argparse.Namespace(workspace=None, files_root=None, port=None, bind=None, public_url=None, timezone=None,
                           language=None, system_clock=None, claude_dir=None, secret_from_stdin=None, no_crons=True,
                           count="no")
    cmd_core.do_init(a)
    assert register.settings()["count"] is False and register.settings()["asked"] is True
    a.count = None
    cmd_core.do_init(a)                             # an update: the migration never turns it back on
    assert register.settings()["count"] is False


def test_the_installer_asks_before_the_anonymous_count():
    from pathlib import Path
    sh = (Path(__file__).resolve().parents[2] / "install.sh").read_text()
    assert "Send this anonymous daily count?" not in sh and "Which engine will run your sessions?" not in sh   # Kokpit Hub
    assert "ANON_COUNT=keep" in sh                  # an installation that exists is not asked again


def test_the_security_page_lists_what_protects_the_server(client, monkeypatch):
    monkeypatch.setattr(cmd_core, "check_security", lambda: cmd_core._c("security", cmd_core.OK, "hardening on"))
    checks = client.get("/api/system/security").json()["checks"]
    by = {c["id"]: c for c in checks}
    assert {"sign_in", "permissions", "secrets_store", "security", "listen"} <= set(by)
    assert by["sign_in"]["level"] == "warn" and "Two-step" in by["sign_in"]["fix"]
    monkeypatch.setattr(cmd_core, "check_permissions", lambda: 1 / 0)       # a check that breaks is skipped
    assert "permissions" not in {c["id"] for c in client.get("/api/system/security").json()["checks"]}
