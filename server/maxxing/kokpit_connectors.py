"""Kokpit Hub connectors: a catalogue of MCP servers added in one click, and the Google account connected once.

The servers go into the MCP store every engine already reads (`maxxing.mcp`, Settings -> MCP): this module only builds
their configuration from `kokpit_connectors.json`. A key typed by the person goes to the vault (`${NAME}` in the
configuration, never the value); a service with its own sign-in page is connected afterwards with the store's OAuth
(`mcp.login_start` / `login_finish`).

Google (Gmail, Drive, Calendar...): one Google account for every Google connector. The OAuth client of the owner's
Google Cloud project (a "Desktop app" client, pasted once) stays in the vault; the sign-in happens in the browser and
lands on http://127.0.0.1:47219/google - the Windows app catches that address by itself, elsewhere the person pastes
it. The tokens are written where `workspace-mcp` reads them (~/.google_workspace_mcp/credentials, 0600), and the
server `google` (stdio, `uvx workspace-mcp --single-user --tools ...`) serves the services switched on.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import config, vault

CATALOG_FILE = Path(__file__).with_name("kokpit_connectors.json")
FIELD_RE = re.compile(r"(?<!\$)\{([A-Z][A-Z0-9_]{0,40})\}")      # {NAME}: a field; ${NAME}: a vault key, kept
VALUE_MAX = 4096

GOOGLE_ID, GOOGLE_SECRET = "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"
GOOGLE_SERVER = "google"
GOOGLE_REDIRECT = "http://127.0.0.1:47219/google"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://www.googleapis.com/oauth2/v2/userinfo"
_G = "https://www.googleapis.com/auth/"
# the scopes workspace-mcp asks for each service (auth/scopes.py of workspace-mcp 2.10): fewer and it asks again
GOOGLE_SCOPES = {
    "base": [_G + "userinfo.email", _G + "userinfo.profile", "openid"],
    "gmail": [_G + s for s in ("gmail.readonly", "gmail.send", "gmail.compose", "gmail.modify", "gmail.labels",
                               "gmail.settings.basic")],
    "drive": [_G + s for s in ("drive", "drive.readonly", "drive.file")],
    "calendar": [_G + s for s in ("calendar", "calendar.readonly", "calendar.events")],
    "docs": [_G + s for s in ("documents.readonly", "documents", "drive.readonly", "drive.file")],
    "sheets": [_G + s for s in ("spreadsheets.readonly", "spreadsheets", "drive.readonly", "drive.file")],
    "slides": [_G + s for s in ("presentations", "presentations.readonly")],
    "forms": [_G + s for s in ("forms.body", "forms.body.readonly", "forms.responses.readonly")],
    "tasks": [_G + s for s in ("tasks", "tasks.readonly")],
    "contacts": [_G + s for s in ("contacts", "contacts.readonly", "contacts.other.readonly")],
    "chat": [_G + s for s in ("chat.messages.readonly", "chat.messages", "chat.spaces", "chat.spaces.readonly",
                              "chat.memberships.readonly", "contacts.readonly")],
}
LOGIN_TTL = 15 * 60
_logins: dict[str, dict] = {}
_lock = threading.Lock()


class ConnectorError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---- the catalogue ---------------------------------------------------------------------------
def catalog() -> list[dict]:
    return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))["connectors"]


def _entry(cid: str) -> dict:
    e = next((c for c in catalog() if c["id"] == cid), None)
    if not e:
        raise ConnectorError(404, "unknown", f"no connector named {cid}")
    return e


def _mcp():
    from . import mcp
    return mcp


def _installed() -> dict[str, dict]:
    """The servers of the store, by name."""
    try:
        return {s["name"]: s for s in _mcp().servers()}
    except Exception:  # noqa: BLE001 - no store (Claude Code missing): nothing is installed
        return {}


def overview() -> dict:
    have = _installed()
    g = google_status()
    out = []
    for c in catalog():
        s = have.get(GOOGLE_SERVER if c["kind"] == "google" else c["id"])
        on = bool(s) and (c["kind"] != "google" or c["tools"] in g["tools"])
        out.append({**c, "installed": on, "state": (s or {}).get("state") if on else None,
                    "server_id": (s or {}).get("id") if on else None})
    return {"connectors": out, "google": g}


def _vault_name(cid: str, field: str) -> str:
    """The vault key of a secret field: its own name when it looks like a known variable, else KOKPIT_<ID>_<FIELD>."""
    if field.endswith(("_KEY", "_TOKEN", "_URL", "_STRING")):
        return field
    return re.sub(r"[^A-Z0-9_]", "_", f"KOKPIT_{cid.upper()}_{field}")


def _clean(v: Any) -> str:
    v = str(v or "").strip()
    if not v or len(v) > VALUE_MAX or any(ch in v for ch in "\r\n\0"):
        raise ConnectorError(400, "bad_value", "a value is missing, too long or on several lines")
    return v


def _keep(name: str, value: Any, label: str) -> None:
    """A secret typed by the person goes to the vault; left empty, the one already there is kept."""
    if value:
        vault.put(name, _clean(value), expose=True, note=f"{label} (Kokpit connector)")
    elif not vault.get(name):
        raise ConnectorError(400, "missing", f"{name} is required")


def spec_of(c: dict, values: dict[str, Any]) -> dict:
    """The store's form ({type, url | command + args, headers, env}) for one entry and the values typed."""
    plain: dict[str, str] = {}
    for f in c.get("fields", []):
        if f.get("secret"):
            ref = _vault_name(c["id"], f["name"])
            _keep(ref, values.get(f["name"]), c["name"])
            plain[f["name"]] = "${" + ref + "}"
        else:
            plain[f["name"]] = _clean(values.get(f["name"]))
    if c.get("token"):
        _keep(c["token"], values.get(c["token"]), c["name"])

    def fill(text: str) -> str:
        text = FIELD_RE.sub(lambda m: plain[m.group(1)] if m.group(1) in plain else m.group(0), text)
        # a secret field used as ${FIELD}: its vault key
        return re.sub(r"\$\{([A-Z][A-Z0-9_]*)\}", lambda m: plain.get(m.group(1), m.group(0)), text)

    if c["kind"] in ("remote", "url"):
        url = fill(c["url"])
        if not re.match(r"^https?://\S+$", url) or "{" in url:
            raise ConnectorError(400, "bad_url", "the address must start with http:// or https://")
        spec: dict = {"type": c.get("type", "http"), "url": url}
        if c.get("token"):
            spec["headers"] = {c.get("header", "Authorization"): f"{c.get('scheme', 'Bearer')} ${{{c['token']}}}"}
        return spec
    if c["kind"] == "local":
        args = [fill(a) for a in c.get("args", [])]
        args = [str(Path.home() / a[2:]) if a.startswith("~/") else (str(Path.home()) if a == "~" else a) for a in args]
        return {"type": "stdio", "command": c["command"], "args": args,
                "env": {k: fill(v) for k, v in (c.get("env") or {}).items()}}
    raise ConnectorError(400, "bad_kind", f"{c['id']} is connected from the Google card")


def install(cid: str, values: dict[str, Any], where: str | None = None) -> dict:
    c = _entry(cid)
    if c["kind"] == "google":
        return {"google": google_enable(c["tools"], True)}
    if cid in _installed():
        raise ConnectorError(409, "exists", f"{c['name']} is already added")
    out = _mcp().add(cid, spec_of(c, values or {}), where)
    return {**out, "auth": c.get("auth", "none")}


def remove(cid: str) -> dict:
    c = _entry(cid)
    if c["kind"] == "google":
        return {"google": google_enable(c["tools"], False)}
    s = _installed().get(cid)
    if not s:
        raise ConnectorError(404, "absent", f"{c['name']} is not added")
    _mcp().remove(s["id"])
    return {"ok": True}


# ---- Google ----------------------------------------------------------------------------------
def _creds_dir() -> Path:
    return Path(os.environ.get("WORKSPACE_MCP_CREDENTIALS_DIR") or Path.home() / ".google_workspace_mcp" / "credentials")


def _google_cfg() -> dict:
    g = config.load_config().get("kokpit_google")
    return g if isinstance(g, dict) else {}


def google_status() -> dict:
    g = _google_cfg()
    return {"client": bool(vault.get(GOOGLE_ID) and vault.get(GOOGLE_SECRET)), "account": g.get("account"),
            "tools": list(g.get("tools") or []), "redirect": GOOGLE_REDIRECT}


def google_client(raw: str) -> dict:
    """The OAuth client JSON downloaded from Google Cloud ("Desktop app"), or `client_id client_secret`."""
    raw = (raw or "").strip()[:20000]
    try:
        d = json.loads(raw)
        d = d.get("installed") or d.get("web") or d
        cid, sec = str(d["client_id"]), str(d["client_secret"])
    except (ValueError, KeyError, TypeError, AttributeError):
        parts = raw.split()
        if len(parts) != 2:
            raise ConnectorError(400, "bad_client", "paste the JSON file Google gave, or its id and secret") from None
        cid, sec = parts
    if not cid.endswith(".apps.googleusercontent.com"):
        raise ConnectorError(400, "bad_client", "this is not a Google OAuth client id")
    vault.put(GOOGLE_ID, _clean(cid), expose=True, note="Google account (Kokpit connectors)")
    vault.put(GOOGLE_SECRET, _clean(sec), expose=True, note="Google account (Kokpit connectors)")
    return google_status()


def _scopes(tools: list[str]) -> list[str]:
    out = list(GOOGLE_SCOPES["base"])
    for t in tools:
        out += [s for s in GOOGLE_SCOPES.get(t, []) if s not in out]
    return out


def _all_tools() -> list[str]:
    return [c["tools"] for c in catalog() if c["kind"] == "google"]


def google_start(tools: list[str] | None = None) -> dict:
    """The Google sign-in address, for the services asked (default every one: one consent, then each card is a
    switch)."""
    if not google_status()["client"]:
        raise ConnectorError(409, "no_client", "add the Google OAuth client first")
    tools = [t for t in (tools or _all_tools()) if t in GOOGLE_SCOPES and t != "base"]
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    q = {"client_id": vault.get(GOOGLE_ID), "redirect_uri": GOOGLE_REDIRECT, "response_type": "code",
         "scope": " ".join(_scopes(tools)), "access_type": "offline", "prompt": "consent", "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256", "include_granted_scopes": "true"}
    with _lock:
        now = time.time()
        for k in [k for k, v in _logins.items() if v["at"] < now - LOGIN_TTL]:
            _logins.pop(k, None)
        _logins[state] = {"verifier": verifier, "tools": tools, "at": now}
    return {"url": f"{GOOGLE_AUTH}?{urllib.parse.urlencode(q)}", "key": state, "redirect": GOOGLE_REDIRECT}


def _post_form(url: str, data: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"content-type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read(1 << 20) or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read(1 << 16) or b"{}").get("error_description") or f"HTTP {e.code}"
        except ValueError:
            msg = f"HTTP {e.code}"
        raise ConnectorError(400, "google_refused", f"Google refused the sign-in: {msg}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ConnectorError(502, "google_unreachable", f"Google cannot be reached: {e}") from None


def _email(token: str) -> str:
    req = urllib.request.Request(GOOGLE_USERINFO, headers={"authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            email = str(json.loads(r.read(1 << 16)).get("email") or "")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ConnectorError(502, "google_unreachable", f"Google cannot be reached: {e}") from None
    if not re.fullmatch(r"[^@\s/\\]{1,64}@[^@\s/\\]{1,190}", email):
        raise ConnectorError(502, "google_email", "Google did not say which account signed in")
    return email


def google_finish(key: str, redirect: str) -> dict:
    """The address the browser landed on after the sign-in (http://127.0.0.1:47219/google?state=...&code=...)."""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit((redirect or "").strip()[:8192]).query)
    state = (q.get("state") or [""])[0]
    if q.get("error"):
        raise ConnectorError(400, "google_refused", f"Google said: {q['error'][0][:200]}")
    with _lock:
        login = _logins.pop(state, None) if state and secrets.compare_digest(state, key or "") else None
    if not login:
        raise ConnectorError(400, "bad_state", "this address is not the one of this sign-in: start again")
    code = (q.get("code") or [""])[0]
    tok = _post_form(GOOGLE_TOKEN, {"code": code, "client_id": vault.get(GOOGLE_ID),
                                    "client_secret": vault.get(GOOGLE_SECRET), "redirect_uri": GOOGLE_REDIRECT,
                                    "grant_type": "authorization_code", "code_verifier": login["verifier"]})
    if not tok.get("refresh_token") or not tok.get("access_token"):
        raise ConnectorError(400, "google_refused", "Google gave no lasting access: start again")
    email = _email(tok["access_token"])
    expiry = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + int(tok.get("expires_in") or 3000)))
    creds = {"token": tok["access_token"], "refresh_token": tok["refresh_token"], "token_uri": GOOGLE_TOKEN,
             "client_id": vault.get(GOOGLE_ID), "client_secret": vault.get(GOOGLE_SECRET),
             "scopes": str(tok.get("scope") or " ".join(_scopes(login["tools"]))).split(), "expiry": expiry}
    d = _creds_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    d.chmod(0o700)
    fd = os.open(d / f"{urllib.parse.quote(email, safe='@._-')}.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)                                 # a file of before keeps no looser mode
    with os.fdopen(fd, "w") as fh:
        json.dump(creds, fh, indent=2)
    tools = list(_google_cfg().get("tools") or []) or [t for t in _all_tools() if t in login["tools"]]
    config.replace_config(kokpit_google={"account": email, "tools": tools})
    _register_google(tools, email)
    return google_status()


def _register_google(tools: list[str], email: str | None) -> None:
    """(Re)writes the `google` server with the services switched on; none: the server goes."""
    mcp = _mcp()
    have = _installed().get(GOOGLE_SERVER)
    if have:
        mcp.remove(have["id"])
    if not tools or not email:
        return
    spec = {"type": "stdio", "command": "uvx", "args": ["workspace-mcp", "--single-user", "--tools", *tools],
            "env": {GOOGLE_ID: "${" + GOOGLE_ID + "}", GOOGLE_SECRET: "${" + GOOGLE_SECRET + "}",
                    "USER_GOOGLE_EMAIL": email, "WORKSPACE_MCP_CREDENTIALS_DIR": str(_creds_dir())}}
    mcp.add(GOOGLE_SERVER, spec, None)


def google_enable(tool: str, on: bool) -> dict:
    g = _google_cfg()
    if on and not g.get("account"):
        raise ConnectorError(409, "no_account", "connect the Google account first")
    tools = [t for t in (g.get("tools") or []) if t != tool] + ([tool] if on else [])
    tools = [t for t in _all_tools() if t in tools]
    config.replace_config(kokpit_google={**g, "tools": tools})
    _register_google(tools, g.get("account"))
    return google_status()


def google_forget() -> dict:
    """Disconnects the account: its token file and the `google` server go; the OAuth client stays."""
    g = _google_cfg()
    if g.get("account"):
        (_creds_dir() / f"{urllib.parse.quote(g['account'], safe='@._-')}.json").unlink(missing_ok=True)
    _register_google([], None)
    config.replace_config(kokpit_google={"tools": []})
    return google_status()
