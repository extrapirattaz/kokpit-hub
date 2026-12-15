"""`maxxing kokpit memory [files|kno|off]` - choose where sessions keep their memory (see kokpit_memory)."""
from __future__ import annotations

import shlex
import sys

from . import cli


def _configure(p) -> None:
    sub = p.add_subparsers(dest="what", required=True)
    m = sub.add_parser("memory", help="show or choose the memory provider")
    m.add_argument("provider", nargs="?", choices=("files", "kno", "off"))
    m.add_argument("--vault", help="KNO vault folder (required with kno)")
    m.add_argument("--kno-bin", default="kno", help="the kno program (default: kno on the PATH)")
    n = sub.add_parser("machine", help="name a machine and give it a role (the dashboard's Machines)")
    n.add_argument("key", help="here, a device id or name, or the host of a server added in Local models")
    n.add_argument("--label")
    n.add_argument("--role", choices=("server", "storage", "center", "phone", "other"))
    s = sub.add_parser("sync", help="show or set the user systemd units shown as synchronisations")
    s.add_argument("units", nargs="*")


def _machines(a) -> int:
    from . import kokpit_machines
    try:
        if a.what == "sync":
            print(" ".join(kokpit_machines.set_sync_units(a.units) if a.units else kokpit_machines.sync_units()))
        else:
            print(kokpit_machines.set_label(a.key, a.label, a.role))
    except ValueError as e:
        print(f"kokpit {a.what}: {e}", file=sys.stderr)
        return 2
    return 0


def _handler(a) -> int:
    from pathlib import Path

    from . import config, kokpit_memory, mcp
    if a.what in ("machine", "sync"):
        return _machines(a)
    if not a.provider:
        print(kokpit_memory.provider())
        return 0
    if a.provider == "kno":
        if not a.vault or not Path(a.vault).expanduser().is_dir():
            print("kokpit memory kno: --vault must be an existing folder", file=sys.stderr)
            return 2
        command = shlex.join([a.kno_bin, "mcp", "--vault", str(Path(a.vault).expanduser().resolve()),
                              "--agent", "kokpit"])
        try:
            # registered first: if it fails, the memory.md files stay in use
            for old in [s for s in mcp.servers() if s["name"] == "kno" and not s["where"]["path"]]:
                mcp.remove(old["id"])
            mcp.add("kno", {"type": "stdio", "command": command, "env": {}}, None)
        except Exception as e:  # noqa: BLE001 - whatever failed, the memory.md files stay in use
            print(f"kokpit memory kno: {e}", file=sys.stderr)
            return 1
    config.update_config(memory_provider=a.provider)
    changed = kokpit_memory.sync(config.workspace(), a.provider)
    print(f"memory provider: {a.provider} ({changed} CLAUDE.md updated)")
    return 0


cli.register("kokpit", "Kokpit additions: memory provider, machines, synchronisations", _configure, _handler)
