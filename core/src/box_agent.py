# Inside the sandbox of an Infinite conversation, for as long as it lives (infinite.rs starts it): a JSON line per request
# on stdin, one per answer on stdout. A command writes to a file of the sandbox, never to a pipe: one that prints without
# end fills its own small disk, not this computer's memory.
import base64, json, os, signal, subprocess, sys
HOME, OUT, CMD = os.environ["HOME"], "/tmp/.out", "/tmp/.cmd"
def inside(p):
    real = os.path.realpath(os.path.join(HOME, p))
    if real != HOME and not real.startswith(HOME + "/"):
        raise ValueError("outside the folder")
    return real
def run(q):
    with open(CMD, "w", encoding="utf-8") as f:      # never an argument: those are read by every account of the computer
        f.write(q["command"])
    with open(OUT, "wb") as f:
        p = subprocess.Popen(["bash", CMD], stdin=subprocess.DEVNULL, stdout=f, stderr=f, start_new_session=True)
        try:
            code = p.wait(q["timeout"])
        except subprocess.TimeoutExpired:
            code = "stopped after %d s" % q["timeout"]
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()
    size, most = os.path.getsize(OUT), q["most"]
    with open(OUT, "rb") as f:
        head = f.read(most)
        if size > most:
            f.seek(-(most // 2), 2)
            head = head[: most // 2] + b"\n[...]\n" + f.read()
    os.unlink(OUT)
    return {"code": code, "out": head.decode("utf-8", "replace")}
def write(q):
    p = inside(q["path"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(q["content"])
    return {"code": 0, "out": "written"}
def files(q):
    out = []
    for d, dirs, names in os.walk(HOME):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__")]
        for n in names:
            p = os.path.join(d, n)
            if not n.startswith(".") and os.path.isfile(p) and not os.path.islink(p):
                out.append({"path": os.path.relpath(p, HOME), "size": os.path.getsize(p)})
    return {"files": sorted(out, key=lambda f: f["path"])[:50]}
def read(q):
    p = inside(q["path"])
    if not os.path.isfile(p) or os.path.getsize(p) > q["most"]:
        raise ValueError("no such file, or too large")
    with open(p, "rb") as f:
        return {"data": base64.b64encode(f.read()).decode()}
for line in sys.stdin:
    q = json.loads(line)
    try:
        a = {"run": run, "write": write, "files": files, "read": read}[q["do"]](q)
    except Exception as e:
        a = {"code": 1, "out": "%s: %s" % (type(e).__name__, e)}
    print(json.dumps(a), flush=True)
