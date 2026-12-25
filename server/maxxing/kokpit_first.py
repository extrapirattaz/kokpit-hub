"""Kokpit's first start: the AI of this machine, without any AI to help.

What runs already is found and kept as it is (local_models.discover). With nothing, the Hub installs Ollama itself (the
pinned release of deps.toml, checked by its SHA-256, in <state>/tools/ollama, as a service of its own) and downloads a
model that fits the machine. The chosen model becomes the Hub's default one, with a context a harness can work in.

Long steps are jobs of this process (`_jobs`): the page polls them. A job lost to a restart is started again: Ollama goes
on with the parts of a model it has.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from . import config, deps
from . import kokpit_machines as machines
from . import kokpit_models as km
from . import local_models as lm

# The models offered: `gb` to download, `need` GB of graphics memory (of RAM without a card) to work in a harness with
# its context. All of them call tools. The last one that fits is advised.
MODELS = [
    {"name": "qwen3.5:2b", "gb": 2.7, "need": 4},
    {"name": "qwen3.5:4b", "gb": 3.3, "need": 6},
    {"name": "qwen3.5:9b", "gb": 6.6, "need": 11},
    {"name": "gpt-oss:20b", "gb": 13.8, "need": 16},
    {"name": "qwen3.5:27b", "gb": 17.5, "need": 23},
    {"name": "qwen4:35b-a3b", "gb": 37.0, "need": 46},
]
SLOW_WITHOUT_GPU = 6                 # `need` above which a model is too slow on a processor alone
CONTEXTS = ((46, 131072), (11, 65536), (0, 32768))     # GB of memory -> tokens (a harness's own prompt takes 10 to 20 k)
PORT_PROVIDER = {9940: "delta", 30000: "sglang", 8000: "vllm", 9931: "llamacpp", 9932: "dwarfstar", 1234: "lmstudio",
                 8080: "localai"}
UNIT = "kokpit-ollama"
DOWNLOAD_S = 6 * 3600
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


class FirstError(ValueError):
    """Told to the person."""


# ---- the machine ------------------------------------------------------------------------------------------------
def memory_gb(m: dict) -> tuple[float, bool]:
    """(what models can use, whether it is a graphics card's)."""
    vram = sum(g.get("total_mb") or 0 for g in m.get("gpus") or []) / 1024
    return (vram, True) if vram >= 4 else (float(m.get("ram_gb") or 0) * 0.6, False)


def advised(m: dict) -> str:
    gb, card = memory_gb(m)
    fits = [x["name"] for x in MODELS if x["need"] <= gb and (card or x["need"] <= SLOW_WITHOUT_GPU)]
    return fits[-1] if fits else MODELS[0]["name"]


def context_for(m: dict) -> int:
    gb, _ = memory_gb(m)
    return next(tokens for least, tokens in CONTEXTS if gb >= least)


def here() -> dict:
    return {**lm.machine(), "gpus": machines.gpus()}


# ---- the models found ---------------------------------------------------------------------------------------------
def _harness_id(m: dict) -> str:
    """The id harnesses use for a model of the scan (`provider/name`); "" = its server is not one they can use."""
    if m.get("server") == "ollama":
        return f"ollama/{m['id']}"
    port = str(m.get("base") or "").rsplit(":", 1)[-1].split("/")[0]
    pid = PORT_PROVIDER.get(int(port)) if port.isdigit() and "127.0.0.1" in str(m.get("base")) else None
    return f"{pid}/{m.get('upstream') or m['id']}" if pid else ""


async def found(fresh: bool = True) -> list[dict]:
    """The text models this machine serves, the best first: a context a harness can work in, then those an engine holds
    ready, then the biggest. A model that has a copy made by `choose` is that copy: the same weights, once."""
    data = await lm.discover(fresh=fresh)
    rows = [{"id": h, "name": m["id"], "engine": h.partition("/")[0], "gb": round((m.get("size") or 0) / 1e9, 1),
             "loaded": bool(m.get("loaded")), "context": m.get("context") or 0}
            for m in data["models"] if m.get("kind") in ("text", "vision") and not km.chat.CLOUD.search(str(m["id"]))
            and (h := _harness_id(m))]
    names = {r["name"].removesuffix(":latest") for r in rows}
    rows = [r for r in rows if not (r["engine"] == "ollama" and names & {km.copy_name(r["name"], c) for _, c in CONTEXTS})]
    gb, _ = memory_gb(await asyncio.to_thread(here))
    return sorted(rows, key=lambda r: (0 < r["context"] < CONTEXTS[-1][1], r["engine"] == "ollama", not r["loaded"],
                                       r["gb"] > gb, -r["gb"], r["name"]))


def choose(model: str) -> dict:
    """The model new conversations start on. An Ollama model without a context of its own gets one a harness can work
    in, as a copy that takes no disk (the model found stays as it was)."""
    pid, _, name = model.partition("/")
    if pid not in ("ollama", *PORT_PROVIDER.values()) or not name:
        raise FirstError("Not a model of this machine")
    if pid == "ollama":
        d = km.details(name, [name])
        shown = km._ollama("/api/show", {"model": name}, 15)
        if "num_ctx" not in str(shown.get("parameters") or "") and d["widest"]:
            made = km.make(name, min(context_for(here()), d["widest"]), "", False, _ollama_names())
            model = f"ollama/{made['result']}" + ("" if ":" in made["result"] else ":latest")       # as Ollama lists it
    config.update_config(default_model=model, local_models_feature=True)
    return {"default_model": model}


def _ollama_names() -> list[str]:
    r = httpx.get(f"{lm.ollama_url()}/api/tags", timeout=10)
    return [str(m.get("name")) for m in r.json().get("models") or []]


# ---- jobs ---------------------------------------------------------------------------------------------------------
def jobs() -> list[dict]:
    with _lock:
        return [dict(j) for j in _jobs.values()]


def _start(key: str, work) -> dict:
    with _lock:
        if (_jobs.get(key) or {}).get("state") == "running":
            return dict(_jobs[key])
        job = _jobs[key] = {"id": key, "state": "running", "done": 0, "total": 0, "step": "model", "error": ""}

    def run() -> None:
        try:
            work(job)
            job.update(state="done", step="")
        except Exception as e:  # noqa: BLE001 - whatever stops it is told to the person, the page offers to try again
            job.update(state="failed", error=str(e)[:400] or type(e).__name__)
    threading.Thread(target=run, daemon=True, name=f"first-{key}").start()
    return dict(job)


def running(url: str | None = None) -> bool:
    try:
        return httpx.get(f"{url or lm.ollama_url()}/api/version", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def can_install() -> str:
    """Why the Hub cannot install Ollama here ("" = it can)."""
    if sys.platform == "darwin":
        return "mac"
    if not shutil.which("zstd"):
        return "zstd"
    if not shutil.which("systemctl"):
        return "systemd"
    return ""


def unit_text(program: Path, root: bool) -> str:
    own = ("DynamicUser=yes\nStateDirectory=kokpit-ollama\n"
           "Environment=HOME=/var/lib/kokpit-ollama OLLAMA_MODELS=/var/lib/kokpit-ollama/models\n") if root else ""
    return ("[Unit]\nDescription=Ollama, installed by Kokpit Hub\nAfter=network-online.target\n\n[Service]\n"
            f"ExecStart={program} serve\nEnvironment=OLLAMA_HOST=127.0.0.1:11434 OLLAMA_FLASH_ATTENTION=1 "
            f"OLLAMA_KV_CACHE_TYPE=q8_0\n{own}Restart=always\nRestartSec=3\n\n"
            f"[Install]\nWantedBy={'multi-user.target' if root else 'default.target'}\n")


def _run(cmd: list[str], what: str, timeout: float = 600) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise FirstError(f"{what}: {(r.stderr or r.stdout).strip()[-300:]}")


def _install_ollama(job: dict) -> None:
    c = deps.get("ollama")
    base = config.state_dir("tools", "ollama")
    final = base / c["version"]
    job.update(step="engine", total=int(c["size"][deps.machine()]))
    if not (final / "bin" / "ollama").is_file():
        if shutil.disk_usage(base).free < job["total"] * 4:
            raise FirstError(f"Not enough disk space: {job['total'] * 4 // 10**9} GB needed")
        archive = base / "ollama.tar.zst"
        stop = threading.Event()

        def watch() -> None:
            part = archive.with_name(archive.name + ".part")
            while not stop.wait(0.5):
                job["done"] = part.stat().st_size if part.exists() else job["done"]
        threading.Thread(target=watch, daemon=True).start()
        try:
            deps.fetch_verified(deps.url_of(c), deps.sha_of(c), archive, DOWNLOAD_S)
        finally:
            stop.set()
        job.update(step="install", done=job["total"])
        tmp = base / f".{c['version']}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir()
        _run(["tar", "--zstd", "-xf", str(archive), "-C", str(tmp)], "The archive could not be opened")
        os.replace(tmp, final)
        archive.unlink()
    job["step"] = "start"
    link = config.state_dir("tools", "commands") / "ollama"        # on the PATH of every session (spawn.base_env)
    link.unlink(missing_ok=True)
    link.symlink_to(final / "bin" / "ollama")
    root = not config.user_mode()
    folder = Path("/etc/systemd/system") if root else Path.home() / ".config/systemd/user"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{UNIT}.service").write_text(unit_text(final / "bin" / "ollama", root))
    _run([*config.sd(), "daemon-reload"], "systemd", 60)
    _run([*config.sd(), "enable", "--now", f"{UNIT}.service"], "The service did not start", 60)
    for _ in range(60):
        if running():
            lm.forget()
            return
        time.sleep(0.5)
    raise FirstError(f"Ollama was started but does not answer (journalctl{' --user' if not root else ''} -u {UNIT})")


def pull(name: str) -> dict:
    """Download a model with Ollama, itself installed first when it does not run; the first model becomes the Hub's
    default one."""
    if not km.NAME.fullmatch(name):
        raise FirstError("Not the name of a model")
    why = "" if running() else can_install()
    if why:
        raise FirstError({"zstd": "The program zstd is missing: sudo apt install zstd",
                          "mac": "On a Mac, install Ollama from https://ollama.com/download",
                          "systemd": "This system has no systemd: install Ollama from https://ollama.com/download"}[why])
    return _start(name, lambda job: _pull(name, job))


def _pull(name: str, job: dict) -> None:
    if not running():
        _install_ollama(job)
    job.update(step="model", done=0, total=0)
    parts: dict[str, tuple[int, int]] = {}
    with httpx.stream("POST", f"{lm.ollama_url()}/api/pull", json={"model": name},
                      timeout=httpx.Timeout(600, connect=5)) as r:
        for line in r.iter_lines():
            d = json.loads(line) if line.strip() else {}
            if d.get("error"):
                raise FirstError(str(d["error"])[:300])
            if d.get("digest") and d.get("total"):
                parts[d["digest"]] = (int(d.get("completed") or 0), int(d["total"]))
                job.update(done=sum(a for a, _ in parts.values()), total=sum(b for _, b in parts.values()))
            elif d.get("status") == "success":
                break
        else:
            raise FirstError("The download stopped before its end: try again, it goes on where it was")
    lm.forget()
    job["step"] = "start"
    if not config.load_config().get("default_model"):
        choose(f"ollama/{name}")


async def state() -> dict:
    """Everything the first-start page shows about the AI of this machine."""
    m = await asyncio.to_thread(here)
    data = await lm.discover(fresh=not any(j["state"] == "running" for j in jobs()))     # (polled during a download)
    gb, card = memory_gb(m)
    best = advised(m)
    models = await found(fresh=False)
    names = {m["id"].removesuffix(":latest") for m in data["models"]}
    return {"machine": m, "memory_gb": round(gb), "card": card,
            "engines": [{"source": s.get("source"), "count": s.get("count", 0)} for s in data["servers"] if s.get("ok")],
            "cannot_install": "" if await asyncio.to_thread(running) else can_install(),
            "models": models, "default_model": str(config.load_config().get("default_model") or ""),
            "suggestions": [{**x, "fits": x["need"] <= gb, "advised": x["name"] == best, "installed": x["name"] in names}
                            for x in MODELS],
            "jobs": jobs()}
