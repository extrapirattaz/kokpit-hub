"""Kokpit Mixte: a work plan drawn as a graph of steps, saved as presets, then run by one session that follows the
kokpit-advisor rules (one session per step, the review never skipped).

A graph: {"name", "ultra": bool, "nodes": [{"id", "title", "model", "kind": "session"|"local", "brief",
"readonly": bool, "review": bool, "after": [ids]}]}. Ultra: read-only steps of a same wave run at the same time; a
step that writes always runs alone. Every plan ends with a review by a model that produced none of the work it reads.
"""
from __future__ import annotations

import re
import threading
import time
import unicodedata
import uuid

from . import config

MAX_NODES, MAX_PRESETS = 30, 100
ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,119}$")
TOPIC = re.compile(r"^[A-Za-z0-9][\w.-]{0,63}/[A-Za-z0-9][\w.-]{0,63}$")
KINDS = ("session", "local")
FAMILIES = ("opus", "sonnet", "haiku", "fable")   # Claude aliases and full ids name the same model
_lock = threading.Lock()


class GraphError(ValueError):
    pass


def _text(value, label: str, cap: int, required: bool = True) -> str:
    text = " ".join(str(value or "").split()) if cap <= 120 else str(value or "").strip()
    if required and not text:
        raise GraphError(f"{label}: required")
    if len(text) > cap:
        raise GraphError(f"{label}: {cap} characters at most")
    return text


def _node(n, seen: set) -> dict:
    if not isinstance(n, dict):
        raise GraphError("a step is an object")
    nid = str(n.get("id") or "")
    if not ID.match(nid) or nid in seen:
        raise GraphError(f"step id {nid!r}: lowercase letters, digits, - or _, unique")
    seen.add(nid)
    model = str(n.get("model") or "").strip()
    if not MODEL.match(model):
        raise GraphError(f"{nid}: a model is needed")
    kind = n.get("kind") or "session"
    if kind not in KINDS:
        raise GraphError(f"{nid}: kind is session or local")
    after = n.get("after") or []
    if not isinstance(after, list) or not all(isinstance(a, str) for a in after):
        raise GraphError(f"{nid}: after is a list of step ids")
    return {"id": nid, "title": _text(n.get("title"), f"{nid} title", 80), "model": model, "kind": kind,
            "brief": _text(n.get("brief"), f"{nid} brief", 2000, required=False),
            "readonly": n.get("readonly") is True, "review": n.get("review") is True,
            "after": list(dict.fromkeys(after))}


def clean(graph) -> dict:
    """The graph checked and normalised, or GraphError saying what is wrong."""
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        raise GraphError("a graph needs a list of nodes")
    if not 1 <= len(graph["nodes"]) <= MAX_NODES:
        raise GraphError(f"1 to {MAX_NODES} steps")
    seen: set[str] = set()
    nodes = [_node(n, seen) for n in graph["nodes"]]
    for n in nodes:
        for a in n["after"]:
            if a not in seen or a == n["id"]:
                raise GraphError(f"{n['id']}: unknown step {a!r} in after")
    out = {"name": _text(graph.get("name") or "Mixte", "name", 90), "ultra": graph.get("ultra") is True,
           "nodes": nodes}
    _check_review(out)              # waves() inside refuses a cycle
    return out


def waves(graph: dict) -> list[list[str]]:
    """Steps by depth (Kahn); a cycle is refused. Not Ultra, or a step that writes: one step per wave."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    done: set[str] = set()
    out: list[list[str]] = []
    while len(done) < len(nodes):
        ready = [i for i, n in nodes.items() if i not in done and set(n["after"]) <= done]
        if not ready:
            raise GraphError("the steps loop on each other: remove a link")
        readers = [i for i in ready if nodes[i]["readonly"]]
        if graph.get("ultra") and len(readers) > 1:
            out += [readers] + [[i] for i in ready if i not in readers]
        else:
            out += [[i] for i in ready]
        done |= set(ready)
    return out


def _ancestors(nodes: dict, nid: str) -> set[str]:
    seen, todo = set(), list(nodes[nid]["after"])
    while todo:
        i = todo.pop()
        if i not in seen:
            seen.add(i)
            todo += nodes[i]["after"]
    return seen


def _family(model: str) -> str:
    """`claude-sonnet-5-5`, `sonnet`, `openrouter/anthropic/claude-sonnet` -> sonnet; `ollama/qwen3:8b` -> qwen3:8b."""
    m = model.lower().rsplit("/", 1)[-1]
    return next((f for f in FAMILIES if f in m), m)


def _check_review(graph: dict) -> None:
    nodes = {n["id"]: n for n in graph["nodes"]}
    last = waves(graph)[-1]
    reviews = [n for n in graph["nodes"] if n["review"]]
    if not reviews:
        raise GraphError("the plan needs a review step: it is never removed")
    if not any(nodes[i]["review"] for i in last):
        raise GraphError("the last step must be a review")
    read = set().union(*(_ancestors(nodes, r["id"]) for r in reviews))
    unread = sorted(n["id"] for n in graph["nodes"] if not n["review"] and n["id"] not in read)
    if unread:
        raise GraphError(f"no review reads {', '.join(unread)}: link it to a review")
    for r in reviews:
        work = [nodes[i] for i in _ancestors(nodes, r["id"]) if not nodes[i]["review"]]
        if not work:
            raise GraphError(f"{r['id']}: a review comes after the work it reads")
        same = sorted(w["id"] for w in work if _family(w["model"]) == _family(r["model"]))
        if same:
            raise GraphError(f"{r['id']}: reviewed by the model that wrote {', '.join(same)}: pick another model")


PLANNER_MAX_BYTES = 70e9            # the biggest local model up to this size drafts the plan (fits the two GPUs)


def planner(models: list[dict]) -> dict | None:
    """The model that drafts a plan: the biggest installed text model that still fits in memory."""
    fit = [m for m in models if (m.get("size") or 0) <= PLANNER_MAX_BYTES]
    return max(fit, key=lambda m: m.get("size") or 0, default=None)


def draft_prompt(task: str, models: list[dict]) -> str:
    """What the planner is asked: a plan for `task` made only of the installed models, as JSON."""
    rows = "\n".join(f"- ollama/{m['id']}: {m['kind']}, {m.get('params') or '?'} parameters, "
                     f"{round((m.get('size') or 0) / 1e9)} GB" for m in models)
    return (
        "You plan work for a team of local AI models. Task of the user:\n" + task.strip()[:4000] +
        "\n\nInstalled models (use only these exact ids):\n" + rows +
        "\n\nAnswer with one JSON object only: {\"name\": short plan name in the user's language, \"ultra\": false, "
        "\"nodes\": [{\"id\": \"s1\", \"title\": short step title, \"model\": one id above, \"kind\": \"session\", "
        "\"brief\": what this step does, in the user's language, \"readonly\": true when it only reads or searches, "
        "\"review\": false, \"after\": [ids of the steps it waits for]}]}. Rules: 2 to 8 steps; give each step the "
        "model best suited to it (coder models for code, vision models for images, the biggest for reasoning); steps "
        "may search the web; the last step is a review (\"review\": true) placed after all the others, by a model "
        "of another family than every step it reads.")


def from_answer(text: str) -> dict:
    """The planner's answer as a checked plan, or GraphError."""
    import json
    found = re.search(r"\{.*\}", text or "", re.S)
    if not found:
        raise GraphError("the planner gave no plan")
    try:
        return clean(json.loads(found.group(0)))
    except ValueError as e:                 # GraphError is a ValueError too: its message is kept
        raise GraphError(str(e) if isinstance(e, GraphError) else "the planner's plan is not valid JSON") from None


def brief(graph: dict) -> str:
    """The message of the session that runs the plan."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    lines = [f"Run the Mixte plan \"{graph['name']}\" now, with the kokpit-advisor skill's rules (its step 4): the owner "
             "already agreed to this plan. One session per step marked `session`; a `local` step is one answer from "
             "that local model through the gateway. The review is never skipped: the author fixes what it finds and "
             "it runs again. Report each step as it ends, then what was produced, found, fixed and left.", ""]
    for k, wave in enumerate(waves(graph), 1):
        lines.append(f"Wave {k}" + (" (these run at the same time, read-only):" if len(wave) > 1 else ":"))
        for i in wave:
            n = nodes[i]
            extra = [f"after {', '.join(n['after'])}"] if n["after"] else []
            extra += ["read-only"] * n["readonly"] + ["review"] * n["review"]
            lines.append(f"- [{i}] {n['title']}: model {n['model']}, {n['kind']}" + "".join(f", {x}" for x in extra))
            if n["brief"]:
                lines.append("  Brief: " + n["brief"].replace("\n", "\n  "))
    return "\n".join(lines)


# ---- presets -----------------------------------------------------------------------------------
def _path():
    return config.state_dir("kokpit") / "mixte.json"


def _load() -> dict:
    data = config.read_json(_path(), {}) or {}
    return data if isinstance(data, dict) and isinstance(data.get("items"), dict) else {"items": {}}


def presets() -> list[dict]:
    items = _load()["items"].values()
    return sorted(({"id": p["id"], "name": p["name"], "updated": p["updated"]} for p in items),
                  key=lambda p: -p["updated"])


def get(pid: str) -> dict | None:
    return next((p for p in _load()["items"].values() if p["id"] == pid), None)


def save(graph, replace: bool = False) -> dict:
    """Saved under its name; the same name again is a conflict unless `replace`."""
    g = clean(graph)
    with _lock:
        data = _load()
        key = unicodedata.normalize("NFKC", g["name"]).casefold()
        old = data["items"].get(key)
        if old and not replace:
            return {"conflict": True, "id": old["id"], "name": old["name"]}
        if not old and len(data["items"]) >= MAX_PRESETS:
            raise GraphError(f"{MAX_PRESETS} presets at most: delete one first")
        item = {"id": old["id"] if old else uuid.uuid4().hex, "name": g["name"], "graph": g, "updated": time.time()}
        data["items"][key] = item
        config.write_json(_path(), data, mode=0o600)
    return {"id": item["id"], "name": item["name"], "updated": item["updated"]}


def delete(pid: str) -> bool:
    with _lock:
        data = _load()
        keys = [k for k, p in data["items"].items() if p["id"] == pid]
        for k in keys:
            del data["items"][k]
        if keys:
            config.write_json(_path(), data, mode=0o600)
    return bool(keys)


def run(graph, topic: str) -> dict:
    """Starts the session that runs the plan, in `topic` (<project>/<topic>)."""
    g = clean(graph)
    if not TOPIC.match(topic or ""):
        raise GraphError("topic: <project>/<topic>")
    from .sessions import service
    from . import engines
    project, name = topic.split("/")
    # Kokpit: a plan whose first step is a local model (ollama/...) is led by that model, no Claude account needed
    lead = next((n["model"] for n in g["nodes"] if n["kind"] == "session"), "")
    s = service.create_session(f"projects/{project}/topics/{name}", message=brief(g), title=f"Mixte · {g['name']}",
                               source="web", model=lead if engines.is_local(lead) else None)
    return {"session": s.get("id"), "path": s.get("path")}
