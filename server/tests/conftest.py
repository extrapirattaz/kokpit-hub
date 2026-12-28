"""Shared fixtures: isolated state dir + workspace + files root, fake `claude`, direct spawn,
and a signed-in TestClient. Nothing here touches the real system."""
from __future__ import annotations

import json
import os
import pathlib
import stat
import tempfile
import time
from pathlib import Path
from shutil import rmtree
from typing import Callable, Iterator

import pytest

# before importing maxxing: never the real state dir, even when the shell (a Harness session) exports it;
# a test without `mx` would otherwise write the server's own files (each test then gets its own, see `mx`)
os.environ["MAXXING_STATE"] = os.path.join(tempfile.gettempdir(), "mx-test-boot-state")
os.environ["MAXXING_SPAWN"] = "direct"
os.environ["MAXXING_INFINITE_UNIT"] = "0"          # Infinite: a plain process, no unit of the real systemd
# the vendors' own model lists and prices (models.dev) come from a small file, never from the network
os.environ.setdefault("MAXXING_MODELS_DEV_URL", (pathlib.Path(__file__).parent / "data" / "models-dev.json").as_uri())
os.environ["MAXXING_SYSTEM_TZ"] = "0"                # never switch the real system clock
os.environ.setdefault("MAXXING_SANDBOX_CHECK", "0")  # agents' sandbox: never depends on bubblewrap here
os.environ.setdefault("MAXXING_AUTH_CHECK", "0")     # no background `claude -p` check (tests opt in)
os.environ.setdefault("MAXXING_MODEL_CHECK", "0")    # the engines are fakes: no model of theirs is looked for (tests opt in)
os.environ["MAXXING_CLAUDE_UPDATE"] = "0"          # no background `claude update` (tests call tick())
os.environ["MAXXING_LICENSE_PING"] = "0"           # no call to the cloud (registration heartbeat) from the test servers
os.environ["MAXXING_CRON_TICK"] = "0"             # no catch-up / retry loop in the test servers (tests call tick())
os.environ["MAXXING_SESSION_MAINTENANCE"] = "0"   # no nightly session files upkeep thread (tests call run())
os.environ["MAXXING_SHORT_TITLES"] = "0"           # no background title call (tests/test_titles.py opts in)
os.environ["MAXXING_SEARCH_LOOP"] = "0"            # no background index refresh racing the tests (a query refreshes)
os.environ["MAXXING_PRWATCH_LOOP"] = "0"           # no pull request watch in the background (tests call prwatch.scan)
# run from a Claude session started by Harness: its turn variables would pass through to the fake `claude`
for _var in [v for v in os.environ if v.startswith(("CLAUDE_CODE_", "ANTHROPIC_"))] + ["MAXXING_SESSION"]:
    os.environ.pop(_var, None)                     # sub-agent model, sign-in, the session of the turn: never theirs

from fastapi.testclient import TestClient  # noqa: E402

from maxxing import config, security  # noqa: E402


@pytest.fixture(autouse=True)
def _never_the_real_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test, even without `mx`: root's crontab and the default workspace (/root/maxxing) stay
    untouched - a test creating a cron or saving a customization writes into tmp_path instead."""
    monkeypatch.setenv("MAXXING_CRONTAB_FILE", str(tmp_path / "crontab"))
    monkeypatch.setitem(config.DEFAULT_CONFIG, "workspace", str(tmp_path / "default-workspace"))

@pytest.fixture(autouse=True)
def _never_the_real_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`maxxing deps` / uninstall write commands to /usr/local/bin, remove Claude Code from root's home, a fail2ban
    jail, a swap line of /etc/fstab, the slices...: in tests every one of those paths is under tmp_path."""
    from maxxing import cleanup, cmd_core, cpu, deps
    fake = tmp_path / "_system"
    monkeypatch.setattr(cleanup, "_sh", lambda cmd, timeout=120, **_: "")    # never vacuum the real journal / apt cache
    monkeypatch.setattr(cleanup, "APT_CACHE", fake / "apt-archives")
    monkeypatch.setattr(cleanup, "JOURNAL_DIRS", (fake / "journal",))     # never read the real journal
    monkeypatch.setattr(cleanup, "_last", {"at": 0.0, "parts": None, "gen": 0})   # a scan of another test's disk
    monkeypatch.setattr(cpu, "SLICE_DIR", fake / "systemd-system")      # the CPU priority slices (uninstall removes them)
    monkeypatch.setattr(deps, "LINK_DIR", fake / "usr-local-bin")
    monkeypatch.setattr(deps, "root_home", lambda: fake / "root-home")
    monkeypatch.setattr(cmd_core, "F2B_JAIL", fake / "fail2ban" / "harness-maxxing.local")
    monkeypatch.setattr(cmd_core, "CADDY_ADMIN_DROPIN", fake / "caddy.service.d" / "harness-maxxing-admin.conf")
    monkeypatch.setattr(cmd_core, "FSTAB", fake / "fstab")
    monkeypatch.setenv("MAXXING_APPS_DIR", str(fake / "srv-apps"))             # Docker apps (infra/docker.py)
    monkeypatch.setenv("MAXXING_DOCKER_BIN", str(fake / "no-docker"))
    monkeypatch.setenv("MAXXING_DOCKER_DAEMON_JSON", str(fake / "docker-daemon.json"))
    monkeypatch.setenv("MAXXING_MAILSERVER_DIR", str(fake / "mail-server"))       # the mail server (mailserver/)
    monkeypatch.setenv("MAXXING_MAILSERVER_ETC", str(fake / "mail-etc"))
    monkeypatch.setenv("MAXXING_MAILSERVER_DRY", "1")
    # `serve` never turns the test program into the Rust front. KOKPIT_TEST_CORE=<program>: any test with it, e.g. the
    # sessions' ones, whose turns are then read by core/src/turn.rs
    monkeypatch.setenv("KOKPIT_CORE", os.environ.get("KOKPIT_TEST_CORE") or "0")
    monkeypatch.setenv("MAXXING_CADDY_CERTS", str(fake / "caddy-certs"))
    from maxxing import memory_review       # no model call for a memory review after the agent runs of other tests
    monkeypatch.setattr(memory_review, "_ask", lambda system, payload, model: ({}, 0.0, "off in tests"))


@pytest.fixture(autouse=True)
def _never_the_real_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A project made by a test never writes into the person's KNO vault (~/KNO, synced to their other
    machines): only a vault under tmp_path is seen."""
    from maxxing import kokpit_projects
    real = kokpit_projects.kno_vault

    def own(cfg: dict | None = None) -> str:
        found = real(cfg)
        return found if found.startswith(str(tmp_path.resolve())) else ""

    monkeypatch.setattr(kokpit_projects, "kno_vault", own)


@pytest.fixture(autouse=True)
def _fresh_caches() -> Iterator[None]:
    """Short-lived in-process caches (services, trash size, version) never leak between tests."""
    from maxxing import gate, health, stats, trash, widgets
    from maxxing.api import system as system_api
    drops = (health.invalidate_services, trash.invalidate_sizes, system_api.invalidate_version, widgets.invalidate_cards,
             stats.invalidate, gate.invalidate)
    for drop in drops:
        drop()
    yield
    for drop in drops:
        drop()


FAKE_CLAUDE = Path(__file__).resolve().parent / "fake_claude.py"


@pytest.fixture
def mx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    """Fresh state/workspace/files_root for one test; gives their paths."""
    state, ws, files = tmp_path / "state", tmp_path / "ws", tmp_path / "files"
    for d in (state, ws, files):
        d.mkdir()
    FAKE_CLAUDE.chmod(FAKE_CLAUDE.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setattr(config, "STATE", state)
    monkeypatch.setenv("MAXXING_STATE", str(state))
    monkeypatch.setenv("MAXXING_SPAWN", "direct")
    monkeypatch.setenv("MAXXING_CLAUDE_BIN", str(FAKE_CLAUDE))
    monkeypatch.setenv("FAKE_CLAUDE_DIR", str(tmp_path / "fake-claude"))
    monkeypatch.setenv("FAKE_CLAUDE_DELAY", "0.02")
    monkeypatch.setenv("MAXXING_TASK_SETTLE_S", "1")   # (8 s for real) the fake starts its own turn at once
    monkeypatch.setenv("MAXXING_WARM_IDLE_S", "0")     # a new Claude per message (tests/test_warm.py keeps it)
    # upload_min_free_mb 0: tmp_path often sits on a small tmpfs; tests/test_uploads.py covers the reserve
    config.save_config({"workspace": str(ws), "files_root": str(files), "upload_min_free_mb": 0})
    yield {"state": state, "ws": ws, "files": files, "tmp": tmp_path, "fake_dir": tmp_path / "fake-claude"}
    from maxxing.engines import claude_code
    rmtree(claude_code.own_tmp("").parent, ignore_errors=True)      # outside `tmp`: a socket's path must be short


@pytest.fixture(autouse=True)
def _no_real_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model servers of the computer that runs the tests are never asked anything."""
    from maxxing import providers
    for pid, (label, _) in providers.LOCAL_ENGINE_ENDPOINTS.items():
        monkeypatch.setitem(providers.LOCAL_ENGINE_ENDPOINTS, pid, (label, "http://127.0.0.1:9"))
    monkeypatch.setenv("MAXXING_ENGINE_URLS", json.dumps(dict.fromkeys(providers.LOCAL_ENGINE_ENDPOINTS, "http://127.0.0.1:9")))   # the turns' processes


@pytest.fixture
def cloud_accounts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sign-in code kept from upstream (Kokpit Hub shuts it: providers.CLOUD_ACCOUNTS), for its own tests."""
    from maxxing import providers
    monkeypatch.setattr(providers, "CLOUD_ACCOUNTS", True)


@pytest.fixture
def client(mx: dict) -> Iterator[TestClient]:
    """Signed-in client (cookie + CSRF header), app lifespan running (session watcher)."""
    from maxxing.app import create_app
    security.set_password("correct horse battery")
    with TestClient(create_app()) as c:
        c.cookies.set(security.COOKIE, security.make_cookie())
        c.headers["X-Maxxing"] = "1"
        yield c
        _stop_all(c)


def _stop_all(c: TestClient) -> None:
    try:
        for s in c.get("/api/sessions").json():
            if s["state"] == "running":
                c.post(f"/api/sessions/{s['id']}/stop")
    except Exception:
        pass


@pytest.fixture
def topic(client: TestClient) -> str:
    """Creates project `acme` with topic `blog`; returns the topic path."""
    assert client.post("/api/workspace/projects", json={"name": "acme"}).status_code == 200
    r = client.post("/api/workspace/projects/acme/topics", json={"name": "blog", "description": "The blog"})
    assert r.status_code == 200, r.text
    return r.json()["path"]


def wait_for(pred: Callable[[], object], timeout: float = 20.0, every: float = 0.1) -> object:
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = pred()
        if v:
            return v
        time.sleep(every)
    raise AssertionError("condition not met in time")


def wait_idle(client: TestClient, sid: str, timeout: float = 20.0) -> dict:
    def done():
        s = client.get(f"/api/sessions/{sid}").json()
        return s if s["state"] != "running" and s["queue"] == 0 else None
    return wait_for(done, timeout)  # type: ignore[return-value]


def all_events(client: TestClient, sid: str) -> list[dict]:
    out, frm = [], 0
    while True:
        r = client.get(f"/api/sessions/{sid}/events", params={"from": frm}).json()
        out += r["events"]
        if r["next"] == frm or not r.get("more"):
            return out
        frm = r["next"]



# Kokpit Hub is 100 % local (engines.local_only): these upstream tests check turns on cloud models (OpenRouter, an
# OpenAI key, Claude's own models) that Kokpit replaces by the local model on purpose.
KOKPIT_CLOUD_ONLY = {
    "test_an_opencode_session_runs_through_its_helper_and_resumes_its_thread",
    "test_memory_imports_and_the_levels_above_are_given_as_instructions",
    "test_a_model_belongs_to_its_engine",
    "test_claude_code_on_an_openrouter_model_uses_the_selected_key",
    "test_engines_api_and_cli",
    "test_nothing_calls_claude_code_behind_the_active_engine",
    "test_codex_runs_through_its_helper_with_the_openai_key",
    "test_codex_without_a_model_is_priced_at_its_default",
    "test_quick_calls_of_claude_code_on_openrouter_go_through_openrouter",
    "test_impact_says_what_the_turns_refuse",
    # voice calls through OpenAI / Gemini realtime (voicecall.MODES is local only)
    "test_keys_are_detected_and_chosen",
    "test_gemini_token_locks_the_setup",
    "test_openai_token",
    "test_provider_error_is_explained",
    "test_a_provider_that_answers_badly_gives_a_clear_error",
    "test_a_provider_error_that_echoes_the_key_never_shows_it",
    # cloud key providers (api/providers.py lists the local ones only)
    "test_providers_api_lists_the_vault_and_selects_a_key",
    "test_a_key_limited_to_some_topics_is_not_suggested",
    "test_a_providers_entry_edited_into_a_string_is_no_key_and_no_error",
    # agent sandboxes (Kokpit: an agent works on the computer, agents.clean sets sandbox False)
    "test_new_agents_are_free_unless_they_read_outside_text",
    "test_sandboxed_agents_never_bypass",
    "test_agents_made_before_the_sandbox_stay_without",
    "test_sandbox_missing_stops_the_turn",
    "test_maxxing_cli_in_a_sandboxed_turn",
    "test_an_agent_never_changes_its_own_settings",
    "test_writable_topic_never_opens_the_agents_or_the_topic_files",
    "test_writable_topic_never_opens_the_topics_permission_file",
    "test_writable_dot_keeps_other_engines_instruction_files_locked",
    "test_topic_mcp_json_write_is_denied_even_when_the_file_does_not_exist",
    "test_sandbox_hides_transcripts_logins_and_the_rest_of_the_workspace",
    "test_the_apparmor_profile_waits_for_a_sandboxed_agent",
    "test_an_agent_without_its_sandbox_runs_in_its_sandboxed_topics_one",
    "test_check_cli_reads_the_turn_session_once",
}


def pytest_collection_modifyitems(config, items):
    known = {ln for ln in (pathlib.Path(__file__).parent / "kokpit_differences.txt").read_text(encoding="utf-8").splitlines()
             if ln and not ln.startswith("#")}
    skip = pytest.mark.skip(reason="Kokpit Hub: 100 % local, and agents without a sandbox (KOKPIT_CLOUD_ONLY)")
    for item in items:
        if item.originalname in KOKPIT_CLOUD_ONLY:
            item.add_marker(skip)
        elif f"{item.path.name}::{item.name}" in known:
            item.add_marker(pytest.mark.xfail(reason="Kokpit Hub differs on purpose", strict=False))
