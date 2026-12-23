//! Kokpit Infinite: the only process that sees an Infinite conversation in clear.
//!
//! One per open Infinite page, started by kokpit_infinite.py (`kokpit-core infinite`) and gone with it. The page and this
//! process agree on a key (ECDH P-256, HKDF, AES-256-GCM) that the Hub between them never has: it relays sealed lines.
//! Nothing is written to a disk nor logged here, and errors never quote what was said. Memory is cleared as it is given
//! back (sys::Memory), and the kernel clears the rest when the process ends.
//!
//! The model has to read the conversation, so its server holds it in clear while it answers; `forget` asks it to drop
//! what it kept. Whoever is root on this computer can read any memory, this one included.
//!
//! stdin and stdout are JSON lines.
//!   in   {op: hello, pub} | {op: ask, id, n, ct, base, upstream, engine, chars, most} | {op: file, id, n, ct}
//!        | {op: stop, id} | {op: ping} | {op: close}
//!   out  {pub, held} | {id, n, ct} | {id, end} | {forgotten}

use std::collections::{BTreeMap, HashMap, HashSet};
use std::io::Write;
use std::process::Stdio;
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::Duration;

use aes_gcm::aead::{Aead, KeyInit, Payload};
use aes_gcm::{Aes256Gcm, Nonce};
use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use hyper::body::Incoming;
use hyper::{Request, Response, StatusCode, Uri};
use hyper_util::rt::TokioIo;
use p256::ecdh::EphemeralSecret;
use p256::elliptic_curve::sec1::ToSec1Point;
use p256::elliptic_curve::Generate;
use p256::PublicKey;
use serde_json::{json, Map, Value};
use tokio::io::{AsyncBufRead, AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::process::{Child, ChildStdin, ChildStdout, Command};
use tokio::time::timeout;

use crate::front::{Failure, Line};

const IDLE: Duration = Duration::from_secs(300); // no sign of the page for this long: it is gone, so is the conversation
const LINE_MOST: u64 = 64 * 1024 * 1024;
const PAD: usize = 512; // sealed texts come in steps of this size: their length says little of the words
const ROUNDS: usize = 24; // times a model may use its tools before it has to answer
const CONNECT: Duration = Duration::from_secs(10);
const SILENT: Duration = Duration::from_secs(900); // a model that reads a long conversation says nothing meanwhile
const END: Duration = Duration::from_secs(2); // for a sandbox to end by itself
const FORGET: Duration = Duration::from_secs(15);
const CMD_TIMEOUT_S: u32 = 120;
const OUTPUT_CHARS: u32 = 12_000; // of a command, given back to the model
const SHOWN_CHARS: usize = 4000;
const FILE_MOST: u32 = 20 * 1024 * 1024;
const BOX_BYTES: &str = "2147483648"; // each of the two folders of the sandbox, in memory
const SHM_BYTES: &str = "67108864";
const HOME: &str = "/home/infinite";
const AGENT: &str = include_str!("box_agent.py");

const CHAT: &str = "You are a helpful assistant. Answer in the language of the person.";
const BOXED: &str = "You work on a real Linux computer through your tools: a sandbox made for this conversation, kept in \
    memory and erased when it closes. Your folder is /home/infinite; the files you leave there can be downloaded by the \
    person. There is no network and nothing else of the computer can be reached: never promise to go online. Do the work \
    with the tools, check the result, then say in a few words what you did. Answer in the language of the person.";
const NO_TOOLS: &str = " Your tools do not work with this model: say plainly that you could not run anything.";

fn tools() -> Value {
    json!([
        {"type": "function", "function": {"name": "run_command",
            "description": "Runs a bash command in the sandbox and returns what it prints.",
            "parameters": {"type": "object", "required": ["command"], "properties": {"command": {"type": "string"}}}}},
        {"type": "function", "function": {"name": "write_file", "description": "Writes a text file in the sandbox.",
            "parameters": {"type": "object", "required": ["path", "content"], "properties": {
                "path": {"type": "string", "description": format!("Relative to {HOME}")}, "content": {"type": "string"}}}}},
    ])
}

fn held<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

fn chars(s: &str, most: usize) -> &str {
    s.char_indices().nth(most).map_or(s, |(i, _)| &s[..i])
}

// ---- what protects this process ------------------------------------------------------------------------------------

/// Nothing of this process (nor of the sandbox, in the same group) can reach a swap file.
fn no_swap() -> bool {
    let read = |p: &str| std::fs::read_to_string(p).unwrap_or_default();
    let swaps = read("/proc/swaps");
    if !swaps.is_empty() && swaps.trim().lines().count() <= 1 {
        return true;
    }
    let group = read("/proc/self/cgroup");
    group.trim().rsplit_once("::").is_some_and(|(_, g)| read(&format!("/sys/fs/cgroup{g}/memory.swap.max")).trim() == "0")
}

// ---- the key shared with the page ----------------------------------------------------------------------------------

/// Two keys, one per direction; each message has the next number as its nonce, and an old one is refused.
struct Channel {
    public: String,
    from: Aes256Gcm,
    to: Aes256Gcm,
    seen: u64,
    sent: u64,
}

fn nonce(n: u64) -> [u8; 12] {
    let mut out = [0; 12];
    out[4..].copy_from_slice(&n.to_be_bytes());
    out
}

impl Channel {
    fn new(theirs: &[u8]) -> Option<Self> {
        let page = PublicKey::from_sec1_bytes(theirs).ok()?;
        let mine = EphemeralSecret::generate();
        let public = mine.public_key().to_sec1_point(false);
        let shared = mine.diffie_hellman(&page);
        let kdf = shared.extract::<sha2::Sha256>(Some(&[theirs, public.as_bytes()].concat()));
        let key = |way: &str| {
            let mut k = [0u8; 32];
            kdf.expand(format!("kokpit-infinite {way}").as_bytes(), &mut k).ok()?;
            Aes256Gcm::new_from_slice(&k).ok()
        };
        Some(Self { public: STANDARD.encode(public.as_bytes()), from: key("up")?, to: key("down")?, seen: 0, sent: 0 })
    }

    fn open(&mut self, op: &str, q: &Value) -> Option<Value> {
        let n = q["n"].as_u64().filter(|n| self.seen < *n && *n < 1 << 53)?;
        let sealed = STANDARD.decode(q["ct"].as_str()?).ok()?;
        let text = self.from.decrypt(&Nonce::from(nonce(n)), Payload { msg: &sealed, aad: op.as_bytes() }).ok()?;
        let data: Value = serde_json::from_slice(&text).ok()?;
        self.seen = n;
        data.is_object().then_some(data)
    }

    fn seal(&mut self, id: i64, data: &Value) -> Option<Value> {
        self.sent += 1;
        let mut text = data.to_string().into_bytes();
        text.resize(text.len().next_multiple_of(PAD), b' ');
        let sealed = self.to.encrypt(&Nonce::from(nonce(self.sent)), Payload { msg: &text, aad: id.to_string().as_bytes() }).ok()?;
        Some(json!({"id": id, "n": self.sent, "ct": STANDARD.encode(sealed)}))
    }
}

// ---- the sandbox ---------------------------------------------------------------------------------------------------

/// Bubblewrap: the programs of this computer, read-only; two folders in memory; no network, no other process, no file of
/// anyone. All of it goes when the process ends.
fn box_command() -> Command {
    let mut c = Command::new("bwrap");
    c.args(["--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv"])
        .args(["--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin", "--setenv", "HOME", HOME, "--setenv", "LANG", "C.UTF-8"])
        .args(["--hostname", "infinite", "--ro-bind", "/usr", "/usr"]);
    for d in ["/bin", "/sbin", "/lib", "/lib64"] {
        if let Ok(to) = std::fs::read_link(d) {
            c.arg("--symlink").arg(to).arg(d);
        } else if std::path::Path::new(d).is_dir() {
            c.args(["--ro-bind", d, d]);
        }
    }
    for f in ["/etc/alternatives", "/etc/ld.so.cache", "/etc/fonts"] {
        c.args(["--ro-bind-try", f, f]);
    }
    c.args(["--proc", "/proc", "--dev", "/dev", "--size", SHM_BYTES, "--tmpfs", "/dev/shm", "--remount-ro", "/dev"])
        .args(["--size", BOX_BYTES, "--tmpfs", "/tmp", "--size", BOX_BYTES, "--tmpfs", HOME, "--remount-ro", "/", "--chdir", HOME])
        .args(["--", "/usr/bin/python3", "-I", "-c", AGENT]);
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).kill_on_drop(true);
    c
}

struct Sandbox {
    child: Child,
    to: ChildStdin,
    from: BufReader<ChildStdout>,
}

impl Sandbox {
    fn start() -> Option<Self> {
        let mut child = box_command().spawn().ok()?;
        let (to, from) = (child.stdin.take()?, BufReader::new(child.stdout.take()?));
        Some(Self { child, to, from })
    }

    /// Gone, files included, before the page is told that all is erased.
    async fn end(mut self) {
        drop(self.to); // its program ends with its stdin
        let mut rest = tokio::io::sink();
        // bwrap itself ends a moment too soon: the last process inside is the one that lets go of the output
        if timeout(END, tokio::io::copy_buf(&mut self.from, &mut rest)).await.is_err() {
            let _ = self.child.kill().await; // already ended
        }
    }

    async fn ask(&mut self, q: &Value) -> Option<Value> {
        self.to.write_all(format!("{q}\n").as_bytes()).await.ok()?;
        serde_json::from_slice(&line(&mut self.from).await?).ok()
    }
}

/// The next line; None at the end, or for one without end.
async fn line(from: &mut (impl AsyncBufRead + Unpin)) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    from.take(LINE_MOST).read_until(b'\n', &mut out).await.ok()?;
    out.ends_with(b"\n").then_some(out)
}

// ---- the model -----------------------------------------------------------------------------------------------------

#[derive(Debug)]
enum Wrong {
    /// The model server said no; its status only.
    Refused(StatusCode),
    Unreachable,
}

impl<E: Into<Failure>> From<E> for Wrong {
    fn from(_: E) -> Self {
        Self::Unreachable
    }
}

/// Only this very computer: the conversation never goes on a network.
fn local(base: &str) -> Option<(Vec<&'static str>, u16)> {
    let u: Uri = base.parse().ok()?;
    let hosts = match u.host()? {
        "127.0.0.1" => vec!["127.0.0.1"],
        "[::1]" | "::1" => vec!["::1"],
        "localhost" => vec!["127.0.0.1", "::1"], // never asked to a name server
        _ => return None,
    };
    (u.scheme_str() == Some("http") && u.path().trim_end_matches('/').is_empty()).then(|| (hosts, u.port_u16().unwrap_or(80)))
}

async fn post(base: &str, path: &str, body: &Value) -> Result<(Response<Incoming>, Line), Wrong> {
    let (hosts, port) = local(base).ok_or(Wrong::Unreachable)?;
    let mut tcp = Err(Wrong::Unreachable);
    for host in hosts {
        if let Ok(Ok(c)) = timeout(CONNECT, tokio::net::TcpStream::connect((host, port))).await {
            tcp = Ok(c);
            break;
        }
    }
    let (mut to, conn) = hyper::client::conn::http1::handshake(TokioIo::new(tcp?)).await?;
    let kept = Line::open(conn);
    let req = Request::post(path).header("host", format!("127.0.0.1:{port}")).header("content-type", "application/json")
        .body(Full::new(Bytes::from(body.to_string())))?;
    Ok((timeout(SILENT, to.send_request(req)).await??, kept))
}

/// The latest messages the model can take, from the person first, and how many older ones are left out.
fn fit(messages: &Value, most: usize) -> (Vec<Value>, usize) {
    let clean: Vec<(&str, &str)> = messages.as_array().into_iter().flatten()
        .filter_map(|m| Some((m["role"].as_str().filter(|r| matches!(*r, "user" | "assistant"))?, m["content"].as_str().filter(|c| !c.is_empty())?)))
        .collect();
    let (mut from, mut left) = (clean.len(), most);
    while from > 0 {
        let size = clean[from - 1].1.chars().count();
        if size > left && from < clean.len() {
            break;
        }
        left = left.saturating_sub(size);
        from -= 1;
    }
    while from < clean.len() && clean[from].0 != "user" {
        from += 1;
    }
    (clean[from..].iter().map(|(r, c)| json!({"role": r, "content": c})).collect(), from)
}

/// Asks a model server to drop what it kept of the conversation (its cache of the text already read).
async fn forget(engine: &str, base: &str, upstream: &str) -> bool {
    let (path, body) = match engine {
        "ollama" => ("/api/generate", json!({"model": upstream, "keep_alive": 0})),
        "sglang" => ("/flush_cache", json!({})),
        "vllm" => ("/reset_prefix_cache", json!({})),
        _ => return false,
    };
    matches!(timeout(FORGET, post(base, path, &body)).await, Ok(Ok((r, _))) if r.status() == 200)
}

#[derive(Default, Clone)]
struct Call {
    id: String,
    name: String,
    arguments: String,
}

/// The tool calls of an answer arrive in fragments, by index.
fn collect(calls: &mut BTreeMap<u64, Call>, pieces: &Value) {
    for p in pieces.as_array().into_iter().flatten() {
        let call = calls.entry(p["index"].as_u64().unwrap_or(0)).or_default();
        let f = &p["function"];
        for (to, from) in [(&mut call.id, &p["id"]), (&mut call.name, &f["name"])] {
            if let Some(s) = from.as_str().filter(|s| !s.is_empty()) {
                *to = s.to_owned();
            }
        }
        match &f["arguments"] {
            Value::Null => {}
            Value::String(s) => call.arguments += s,
            other => call.arguments += &other.to_string(),
        }
    }
}

struct Ask {
    id: i64,
    base: String,
    upstream: String,
    engine: String,
    chars: usize,
    most: u64,
}

impl Ask {
    fn read(id: i64, q: &Value) -> Option<Self> {
        let text = |k: &str| q[k].as_str().map(str::to_owned);
        Some(Self { id, base: text("base")?, upstream: text("upstream")?, engine: text("engine")?,
                    chars: q["chars"].as_u64()?.try_into().ok()?, most: q["most"].as_u64()? })
    }
}

// ---- the line with the Hub -----------------------------------------------------------------------------------------

#[derive(Default)]
struct Worker {
    channel: Mutex<Option<Channel>>,
    sandbox: tokio::sync::Mutex<Option<Sandbox>>,
    tasks: Mutex<HashMap<i64, tokio::task::AbortHandle>>,
    /// (engine, base, upstream) of every model that read something.
    used: Mutex<HashSet<(String, String, String)>>,
}

fn say(line: &Value) {
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "{line}").and_then(|()| out.flush()); // the Hub is gone: its closed stdin ends this process
}

impl Worker {
    fn seal(&self, id: i64, data: Value) {
        // sealed and said under one lock: the page takes the numbers in order
        let mut channel = held(&self.channel);
        if let Some(line) = channel.as_mut().and_then(|c| c.seal(id, &data)) {
            say(&line);
        }
    }

    /// Stop leaves the command under way to end by itself: its answer is read, so the next one gets its own.
    async fn sandbox(self: &Arc<Self>, q: Value) -> Value {
        let me = self.clone();
        let run = tokio::spawn(async move {
            let mut at = me.sandbox.lock().await;
            if at.as_mut().is_none_or(|b| !matches!(b.child.try_wait(), Ok(None))) {
                *at = Sandbox::start();
            }
            let Some(b) = at.as_mut() else { return json!({"code": 1, "out": "The sandbox cannot run on this server"}) };
            let got = b.ask(&q).await;
            if got.is_none() {
                *at = None;
            }
            got.unwrap_or_else(|| json!({"code": 1, "out": "The sandbox stopped: its files are gone"}))
        });
        run.await.unwrap_or(Value::Null)
    }

    /// (what the person sees of the call, what it gave).
    async fn tool(self: &Arc<Self>, call: &Call) -> (String, String) {
        let args: Value = serde_json::from_str(if call.arguments.is_empty() { "{}" } else { &call.arguments }).unwrap_or_default();
        let text = |k: &str| match &args[k] {
            Value::Null => None,
            Value::String(s) => Some(s.clone()),
            other => Some(other.to_string()),
        };
        let (shown, q) = match (call.name.as_str(), text("command"), text("path"), text("content")) {
            ("run_command", Some(c), ..) => (c.clone(), json!({"do": "run", "command": c, "timeout": CMD_TIMEOUT_S, "most": OUTPUT_CHARS})),
            ("write_file", _, Some(p), Some(c)) => (format!("write {p}"), json!({"do": "write", "path": p, "content": c})),
            ("run_command" | "write_file", ..) => return (call.name.clone(), "Unreadable arguments: send them again as JSON".into()),
            _ => return (call.name.clone(), "Unknown tool".into()),
        };
        let got = self.sandbox(q).await;
        let out = got["out"].as_str().unwrap_or("");
        let code = got["code"].as_str().map_or_else(|| got["code"].to_string(), str::to_owned);
        (shown, if got["code"] == 0 { out.to_owned() } else { format!("{out}\n[exit: {code}]") })
    }

    /// {delta} as it is written, {thinking}, {command, output} for each command, {files}, {older: n} messages left out.
    async fn answer(self: &Arc<Self>, q: &Ask, data: &Value) -> Result<(), Wrong> {
        let boxed = data["box"] == true;
        let (mut messages, older) = fit(&data["messages"], q.chars);
        if messages.is_empty() {
            self.seal(q.id, json!({"error": "empty"}));
            return Ok(());
        }
        if older > 0 {
            self.seal(q.id, json!({ "older": older }));
        }
        let system = if boxed { BOXED } else { CHAT };
        messages.insert(0, json!({"role": "system", "content": system}));
        let (mut offer, mut wrote) = (boxed, false);
        for turn in 0..=ROUNDS {
            let mut body = json!({"model": q.upstream, "stream": true, "messages": messages, "max_tokens": q.most});
            if offer {
                body["tools"] = tools();
                if turn == ROUNDS {
                    body["tool_choice"] = "none".into();
                }
            }
            let (said, calls) = match self.stream(q, &body, &mut wrote).await {
                // a model without tools
                Err(Wrong::Refused(s)) if offer && turn == 0 && matches!(s.as_u16(), 400 | 422) => {
                    offer = false;
                    messages[0]["content"] = format!("{system}{NO_TOOLS}").into();
                    continue;
                }
                got => got?,
            };
            if calls.is_empty() || !offer || turn == ROUNDS {
                break;
            }
            let mut wanted: Vec<Call> = calls.into_values().collect();
            for (n, c) in wanted.iter_mut().enumerate() {
                if c.id.is_empty() {
                    c.id = format!("call_{turn}_{n}");
                }
            }
            let asked: Vec<Value> = wanted.iter().map(|c| {
                let arguments = if c.arguments.is_empty() { "{}" } else { &c.arguments };
                json!({"id": c.id, "type": "function", "function": {"name": c.name, "arguments": arguments}})
            }).collect();
            messages.push(json!({"role": "assistant", "content": said, "tool_calls": asked}));
            for c in &wanted {
                let (shown, out) = self.tool(c).await;
                self.seal(q.id, json!({"command": chars(&shown, SHOWN_CHARS), "output": chars(&out, SHOWN_CHARS)}));
                messages.push(json!({"role": "tool", "tool_call_id": c.id, "content": out}));
            }
        }
        if self.sandbox.lock().await.is_some() {
            let got = self.sandbox(json!({"do": "files"})).await;
            self.seal(q.id, json!({"files": got.get("files").cloned().unwrap_or_else(|| json!([]))}));
        }
        if !wrote {
            self.seal(q.id, json!({"error": "empty"}));
        }
        Ok(())
    }

    /// One answer of the model, sealed for the page as it comes: (what it said, the tools it asks for).
    async fn stream(&self, q: &Ask, body: &Value, wrote: &mut bool) -> Result<(String, BTreeMap<u64, Call>), Wrong> {
        let (res, _line) = post(&q.base, "/v1/chat/completions", body).await?;
        if res.status() != 200 {
            return Err(Wrong::Refused(res.status()));
        }
        let (mut from, mut rest) = (res.into_body(), Vec::new());
        let (mut said, mut calls, mut thinking) = (String::new(), BTreeMap::new(), false);
        while let Some(frame) = timeout(SILENT, from.frame()).await? {
            if let Some(d) = frame?.data_ref() {
                rest.extend_from_slice(d);
            }
            while let Some(end) = rest.iter().position(|b| *b == b'\n') {
                let line: Vec<u8> = rest.drain(..=end).collect();
                // "[DONE]", and what is not an event, is not JSON
                let Some(event) = line.strip_prefix(b"data:").and_then(|l| serde_json::from_slice::<Value>(l).ok()) else { continue };
                let delta = &event["choices"][0]["delta"];
                collect(&mut calls, &delta["tool_calls"]);
                let reasons = |k: &str| delta[k].as_str().is_some_and(|s| !s.is_empty());
                if !thinking && (reasons("reasoning") || reasons("reasoning_content")) {
                    thinking = true;
                    self.seal(q.id, json!({"thinking": true}));
                }
                if let Some(text) = delta["content"].as_str().filter(|t| !t.is_empty()) {
                    let text = if said.is_empty() && *wrote { format!("\n\n{text}") } else { text.to_owned() };
                    said += &text;
                    *wrote = true;
                    self.seal(q.id, json!({ "delta": text }));
                }
            }
            if rest.len() as u64 > LINE_MOST {
                return Err(Wrong::Unreachable);
            }
        }
        Ok((said, calls))
    }

    async fn ask(self: Arc<Self>, q: Option<Ask>, id: i64, data: Value) {
        let done = match &q {
            Some(q) if local(&q.base).is_some() => {
                held(&self.used).insert((q.engine.clone(), q.base.clone(), q.upstream.clone()));
                self.answer(q, &data).await
            }
            _ => Err(Wrong::Unreachable),
        };
        match done {
            Ok(()) => {}
            Err(Wrong::Refused(_)) => self.seal(id, json!({"error": "model_error"})),
            Err(Wrong::Unreachable) => self.seal(id, json!({"error": "server_unreachable"})),
        }
    }

    async fn file(self: Arc<Self>, id: i64, data: Value) {
        let mut got = Value::Null;
        if self.sandbox.lock().await.is_some() {
            got = self.sandbox(json!({"do": "read", "path": data["path"].as_str().unwrap_or(""), "most": FILE_MOST})).await;
        }
        self.seal(id, got.get("data").map_or_else(|| json!({"error": "not_found"}), |d| json!({ "data": d })));
    }

    fn take(self: &Arc<Self>, op: &str, q: &Value) {
        let id = q["id"].as_i64().unwrap_or(0);
        if op == "stop" {
            if let Some(t) = held(&self.tasks).get(&id) {
                t.abort();
            }
            return;
        }
        if !matches!(op, "ask" | "file") {
            return;
        }
        let data = match held(&self.channel).as_mut() {
            None => return,
            Some(c) => c.open(op, q),
        };
        let Some(data) = data else {
            say(&json!({"id": id, "end": true, "error": "sealed"}));
            return;
        };
        let me = self.clone();
        let task = if op == "ask" { tokio::spawn(me.ask(Ask::read(id, q), id, data)) } else { tokio::spawn(me.file(id, data)) };
        held(&self.tasks).insert(id, task.abort_handle());
        let me = self.clone();
        tokio::spawn(async move {
            let _ = task.await; // ended, or stopped
            held(&me.tasks).remove(&id);
            say(&json!({"id": id, "end": true}));
        });
    }

    async fn run(self: Arc<Self>, protects: Value) {
        let mut from = BufReader::new(tokio::io::stdin());
        while let Ok(Some(raw)) = timeout(IDLE, line(&mut from)).await {
            let Ok(q) = serde_json::from_slice::<Map<String, Value>>(&raw).map(Value::Object) else { break };
            match q["op"].as_str().unwrap_or("") {
                "hello" if held(&self.channel).is_none() => {
                    let made = q["pub"].as_str().and_then(|p| STANDARD.decode(p).ok()).and_then(|p| Channel::new(&p));
                    let Some(c) = made else { break };
                    say(&json!({"pub": c.public, "held": protects}));
                    *held(&self.channel) = Some(c);
                }
                "close" => break,
                op => self.take(op, &q),
            }
        }
        held(&self.tasks).values().for_each(tokio::task::AbortHandle::abort);
        // a command under way holds the sandbox: it goes with this process (--die-with-parent)
        if let Some(b) = self.sandbox.try_lock().ok().and_then(|mut at| at.take()) {
            b.end().await;
        }
        let used: Vec<_> = held(&self.used).drain().collect();
        let asks: Vec<_> = used.into_iter().map(|(e, b, u)| tokio::spawn(async move { forget(&e, &b, &u).await })).collect();
        let mut forgotten = true;
        for a in asks {
            forgotten &= a.await.unwrap_or(false);
        }
        say(&json!({ "forgotten": forgotten }));
    }
}

pub fn run() -> Result<(), Failure> {
    crate::sys::wipe();
    let (dump, locked) = crate::sys::close_memory();
    let swap = no_swap();
    // dump: no core dump, no debugger of the same account; swap: never on a disk (box_swap: the sandbox neither)
    let protects = json!({"dump": dump, "swap": swap || locked, "box_swap": swap});
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().max_blocking_threads(2).thread_stack_size(256 * 1024).build()?;
    rt.block_on(Arc::new(Worker::default()).run(protects));
    std::process::exit(0) // a thread still waits on stdin: not for it
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_this_computer_is_ever_reached() {
        assert_eq!(local("http://127.0.0.1:11434"), Some((vec!["127.0.0.1"], 11434)));
        assert_eq!(local("http://[::1]:80/"), Some((vec!["::1"], 80)));
        for bad in ["http://192.168.1.9:1234", "https://127.0.0.1", "http://127.0.0.1.example.com", "http://localhost.evil:1", "127.0.0.1:1", "http://user@evil:1", ""] {
            assert_eq!(local(bad), None, "{bad}");
        }
    }

    #[test]
    fn the_latest_messages_that_fit_are_kept_from_a_person_first() {
        let m = json!([{"role": "user", "content": "aaaa"}, {"role": "assistant", "content": "bb"}, {"role": "system", "content": "x"},
                       {"role": "user", "content": "éé"}, {"role": "user", "content": ""}]);
        let sizes = |most| { let (k, older) = fit(&m, most); (k.len(), older) };
        assert_eq!(sizes(100), (3, 0));
        assert_eq!(sizes(4), (1, 2)); // the answer would fit, but nothing starts with one
        assert_eq!(sizes(1), (1, 2)); // the last one always goes
        assert_eq!(fit(&json!("x"), 9), (vec![], 0));
    }

    #[test]
    fn the_pieces_of_a_tool_call_are_put_together() {
        let mut calls = BTreeMap::new();
        collect(&mut calls, &json!([{"index": 1, "id": "b", "function": {"name": "run_command", "arguments": "{\"com"}}]));
        collect(&mut calls, &json!([{"index": 1, "function": {"arguments": "mand\": \"ls\"}"}}, {"index": 0, "function": {"name": "x", "arguments": {"a": 1}}}]));
        collect(&mut calls, &Value::Null);
        assert_eq!((calls[&1].id.as_str(), calls[&1].arguments.as_str()), ("b", "{\"command\": \"ls\"}"));
        assert_eq!(calls[&0].arguments, "{\"a\":1}");
    }

    #[test]
    fn a_line_is_opened_once_and_only_as_what_it_is() {
        let mine = EphemeralSecret::generate();
        let mut c = Channel::new(mine.public_key().to_sec1_point(false).as_bytes()).unwrap();
        c.from = c.to.clone(); // both ends in one: what it seals, it opens
        let sealed = c.seal(7, &json!({"a": "é"})).unwrap();
        assert_eq!((STANDARD.decode(sealed["ct"].as_str().unwrap()).unwrap().len() - 16) % PAD, 0);
        assert_eq!(c.open("ask", &sealed), None);
        assert_eq!(c.open("7", &sealed), Some(json!({"a": "é"})));
        assert_eq!(c.open("7", &sealed), None);
        assert!(Channel::new(b"no point").is_none());
    }
}
