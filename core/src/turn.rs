//! A conversation while its agent works, or waits for the next message: what a Python process of 40 MB did.
//!
//! `server/maxxing/sessions/runner.py` prepares a turn, starts Claude Code, then BECOMES this program (`exec`: the same
//! process, so the same systemd unit, locks, child and signals). It writes the journal from what Claude Code prints
//! (translate.rs) and becomes Python again when the turn is over, and at once for anything that is not plain reading: a
//! signal (stop, steer, inject), a question before a tool, a time limit, a line it does not know. Python then goes on
//! from this very state. The rules are those of `runner.py: _read, _event, _observe, _Proc, _wait_warm`.

use std::collections::HashSet;
use std::convert::Infallible;
use std::io::{Read, Write};
use std::os::fd::{AsRawFd, OwnedFd};
use std::panic::AssertUnwindSafe;
use std::path::{Path, PathBuf};

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::front::Failure;
use crate::sys;
use crate::translate::{dumps, raw, round, strip, translate, truthy, Odd};

const STORED: [&str; 9] = ["init", "assistant", "thinking", "tool_use", "tool_result", "task", "note", "result", "usage"];
const SUB_STORED: [&str; 3] = ["usage", "tool_use", "tool_result"];
const TOKENS: [&str; 4] = ["input", "output", "cache_read", "cache_write"];
const TOUCHED_MOST: usize = 500;
const REST_MOST: usize = 8 * 1024 * 1024; // what an agent that waits may say before it is read
const TICK_MS: i32 = 500;
const WARM_TICK_MS: i32 = 2000; // for the memory of the computer only: a message wakes at once

/// What goes from Python to here and back (runner.py `_hand`): JSON in a descriptor. `keep` is Python's own.
#[derive(Serialize, Deserialize)]
struct Hand {
    keep: Value,
    back: Vec<String>,
    warm: bool,
    meta: PathBuf,
    log: PathBuf,
    raw_log: Option<PathBuf>,
    engine: String,
    /// The engine's own account, not another provider's: its limits count.
    own: bool,
    csid: String,
    hold: bool,
    warm_turn: bool,
    settle_s: f64,
    grace_s: f64,
    stderr_most: usize,
    wake_at: Option<f64>,
    min_free: f64,
    proc: Proc,
    turn: Turn,
    #[serde(default)]
    why: String,
    #[serde(default)]
    signals: Vec<i32>,
    #[serde(skip)]
    unwritten: bool,
}

/// The agent's process (runner.py `_Proc`).
#[derive(Serialize, Deserialize)]
struct Proc {
    pid: i32,
    stdin: Option<i32>,
    stdout: i32,
    stderr: i32,
    /// Still to write to it (base64).
    send: String,
    /// Read from it, not used yet (base64).
    rest: String,
    err: String,
    rc: Option<i32>,
    turn_done: bool,
    owed: bool,
    own_at: Option<f64>,
    task_at: f64,
    tasks: Vec<String>,
    agents: Vec<String>,
    inits: u32,
    seen: HashSet<String>,
}

/// What the turn gave so far (runner.py `Attempt`).
#[derive(Serialize, Deserialize)]
struct Turn {
    t0: f64,
    prev_total: f64,
    prev_est: f64,
    saw_init: bool,
    result: Option<Value>,
    usage: Option<Map<String, Value>>,
    final_text: String,
    real_model: Option<String>,
    context_tokens: Option<i64>,
    first_context: Option<i64>,
    turn_cost: Option<f64>,
    thread_total: Option<f64>,
    start_s: Option<f64>,
    first_s: Option<f64>,
    mcp_used: Vec<String>,
    connectors: Option<Value>,
    touched: Vec<String>,
    held: Vec<String>,
    warn_sent: bool,
    handover: bool,
    warm: bool,
    #[serde(default)]
    limits: Vec<Value>,
}

/// Why this program gives the process back. "exit": the agent ended; "over": it waits for the next message; "warm": the
/// wait is over; anything else: Python goes on reading.
type Why = &'static str;

fn now() -> f64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64())
}

fn put(list: &mut Vec<String>, s: &str) {
    if !list.iter().any(|x| x == s) {
        list.push(s.to_owned());
    }
}

fn append(path: &Path, line: &str) -> std::io::Result<()> {
    use std::os::unix::fs::OpenOptionsExt;
    // opened each time: the file may have been moved or emptied
    std::fs::OpenOptions::new().append(true).create(true).mode(0o600).open(path)?.write_all(format!("{line}\n").as_bytes())
}

fn meta(path: &Path) -> Value {
    std::fs::read(path).ok().and_then(|raw| serde_json::from_slice(&raw).ok()).unwrap_or_default()
}

impl Proc {
    /// Follows the agent's turns and background tasks.
    fn track(&mut self, ev: &Value) {
        let (had, sub) = (self.tasks.len(), truthy(&ev["sub"]));
        let id = |k: &str| ev[k].as_str().unwrap_or("").to_owned();
        match ev["type"].as_str().unwrap_or("") {
            "tool_use" if ev["kind"] == "subagent" && !sub => put(&mut self.agents, &id("id")),
            "tool_result" if !sub => {
                let of = id("tool_use_id");
                self.agents.retain(|a| *a != of);
            }
            "result" => {
                self.agents.clear();
                if truthy(&ev["auto"]) {
                    // a turn the agent started by itself, not the answer to a prompt written meanwhile
                    self.task_at = sys::monotonic();
                    self.own_at = self.owed.then_some(self.task_at);
                    self.turn_done = !self.owed;
                } else {
                    (self.turn_done, self.owed, self.own_at) = (true, false, None);
                }
            }
            "init" => {
                (self.turn_done, self.own_at) = (false, None);
                self.inits += 1;
            }
            "tasks" => self.tasks = ev["running"].as_array().into_iter().flatten().filter_map(|x| x.as_str().map(str::to_owned)).collect(),
            "task" => match ev["state"].as_str() {
                Some("running") if truthy(&ev["background"]) && ev.get("kind").is_some() => put(&mut self.tasks, &id("id")),
                Some("completed" | "failed" | "stopped") => {
                    let of = id("id");
                    self.tasks.retain(|t| *t != of);
                }
                _ => {}
            },
            _ => {}
        }
        if self.tasks.len() < had {
            self.task_at = sys::monotonic();
        }
    }

    /// The agent is not about to start a turn by itself (it does, a moment after a background task ended).
    fn settle(&mut self, after: f64) -> bool {
        let t = sys::monotonic();
        if self.own_at.is_some_and(|at| t - at >= after) {
            (self.turn_done, self.owed, self.own_at) = (true, false, None);
        }
        t - self.task_at >= after
    }

    fn alive(&mut self) -> bool {
        if self.rc.is_none() {
            self.rc = sys::ended(self.pid);
        }
        self.rc.is_none()
    }
}

impl Hand {
    fn write_held(&mut self) -> std::io::Result<()> {
        while let Some(line) = self.turn.held.first() {
            append(&self.log, line)?;
            self.turn.held.remove(0);
        }
        Ok(())
    }

    /// What the conversation's file keeps of a turn, read on its events.
    fn observe(&mut self, ev: &Value) {
        let (a, kind, sub) = (&mut self.turn, ev["type"].as_str().unwrap_or(""), truthy(&ev["sub"]));
        if kind == "tool_use" {
            if let Some(s) = ev["server"].as_str().filter(|s| !s.is_empty()) {
                put(&mut a.mcp_used, &s.to_lowercase());
            }
            for p in ev["paths"].as_array().into_iter().flatten().filter_map(Value::as_str) {
                if a.touched.len() < TOUCHED_MOST {
                    put(&mut a.touched, p);
                }
            }
        }
        if sub {
            return;
        }
        match kind {
            "init" => {
                a.saw_init = true;
                a.connectors = ev.get("_connectors").cloned();
            }
            "assistant" | "thinking" | "tool_use" | "usage" => {
                if a.first_s.is_none() && a.t0 > 0.0 {
                    a.first_s = Some(round(now() - a.t0, 3));
                }
                if let ("assistant", Some(t)) = (kind, ev["text"].as_str().filter(|t| !strip(t).is_empty())) {
                    a.final_text = t.to_owned();
                } else if kind == "usage" {
                    a.real_model = ev["model"].as_str().map(str::to_owned).or(a.real_model.take());
                    let size = ["input", "cache_read", "cache_write"].iter().filter_map(|k| ev[*k].as_i64()).sum();
                    a.context_tokens = Some(size);
                    a.first_context = a.first_context.or(Some(size));
                }
            }
            "limits" if self.own => a.limits.push(ev["info"].clone()),
            "result" => {
                let had = a.usage.take().unwrap_or_default(); // a steered turn ends more than once: each counts its part
                let n = |v: Option<&Value>| v.and_then(Value::as_i64).unwrap_or(0);
                a.usage = Some(TOKENS.iter().map(|k| ((*k).to_owned(), (n(had.get(*k)) + n(ev["usage"].get(*k))).into())).collect());
                if let Some(total) = ev["thread_cost_total"].as_f64() {
                    a.thread_total = Some(total);
                    a.turn_cost = Some(turn_cost(total, a.prev_total, a.prev_est));
                }
                if let Some(t) = ev["final_text"].as_str().filter(|t| !strip(t).is_empty()) {
                    a.final_text = t.to_owned();
                }
                if let (None, Some(m)) = (&a.real_model, ev["model"].as_str().filter(|m| !m.is_empty())) {
                    a.real_model = Some(m.to_owned());
                }
            }
            _ => {}
        }
    }

    /// The end of a turn, with its own figures instead of its thread's.
    fn price(&mut self, ev: &mut Map<String, Value>) {
        let a = &mut self.turn;
        if let Some(total) = a.thread_total {
            // a lost turn's estimate may be written after this turn started: read now
            let known = &meta(&self.meta)["thread_cost"];
            let est = if known["csid"] == self.csid.as_str() { known["estimated"].as_f64().unwrap_or(0.0) } else { 0.0 };
            if est > a.prev_est {
                a.prev_est = est;
                a.turn_cost = Some(turn_cost(total, a.prev_total, est));
            }
        }
        if let Some(m) = a.real_model.as_ref().filter(|m| ev.get("model").and_then(Value::as_str) != Some(m.as_str())) {
            // the costliest model may be a sub-agent's: the turn's is the one its main thread answered with
            ev.insert("model".into(), m.as_str().into());
            match ev.get("windows").and_then(|w| w.get(m.as_str())).filter(|w| truthy(w)).cloned() {
                Some(w) => drop(ev.insert("context_window".into(), w)),
                None => drop(ev.shift_remove("context_window")),
            }
        }
        if let Some(c) = a.turn_cost {
            ev.insert("cost_usd".into(), c.into());
        }
        if let Some(t) = a.context_tokens {
            ev.insert("context_tokens".into(), t.into());
        }
        ev.insert("engine".into(), self.engine.as_str().into());
    }

    fn event(&mut self, ev: Value) {
        self.observe(&ev);
        self.proc.track(&ev);
        let Value::Object(mut e) = ev else { return };
        let kind = e.get("type").and_then(Value::as_str).unwrap_or("").to_owned();
        let sub = e.contains_key("sub");
        if kind == "result" {
            self.price(&mut e);
            // as Python, which writes on the very object it keeps
            self.turn.result = Some(Value::Object(e.clone()));
        }
        if !STORED.contains(&kind.as_str()) || (sub && !SUB_STORED.contains(&kind.as_str())) {
            return;
        }
        if kind == "init" && self.proc.inits > 1 {
            e.insert("same".into(), true.into()); // not a new process: what its earlier turns left running still runs
        }
        e.insert("at".into(), now().into());
        if sub && kind == "tool_result" {
            e.insert("text".into(), "".into()); // the trace needs that it ended, not what it said
        }
        e.retain(|k, _| !k.starts_with('_'));
        self.turn.held.push(dumps(&Value::Object(e)));
        // a full disk: what is not written stays there, Python tries again and says it
        self.unwritten = !(self.hold && !self.turn.saw_init) && self.write_held().is_err();
    }

    fn line(&mut self, line: &[u8]) -> Result<(), Odd> {
        let text = String::from_utf8_lossy(line);
        let text = strip(&text);
        if text.is_empty() {
            return Ok(());
        }
        let ev: Value = match serde_json::from_str(text) {
            Ok(v) => v,
            Err(_) if text.starts_with('{') => return Err(Odd), // Python reads more than strict JSON
            Err(_) => Value::Null,
        };
        let events = if ev.is_object() { translate(&ev, &mut self.proc.seen)? } else { vec![] };
        if self.turn.start_s.is_none() && self.turn.t0 > 0.0 {
            self.turn.start_s = Some(round(now() - self.turn.t0, 3));
        }
        if let Some((f, l)) = self.raw_log.as_ref().zip(raw(text, &ev)) {
            let _ = append(f, &l); // for debugging only: never stops a turn
        }
        events.into_iter().for_each(|e| self.event(e));
        Ok(())
    }
}

fn turn_cost(total: f64, prev: f64, estimated: f64) -> f64 {
    let cost = if total >= prev { total - prev } else { total };
    round((cost - estimated.max(0.0)).max(0.0), 6)
}

/// The descriptors, and what was read from the agent.
struct Pipes {
    stdin: Option<std::fs::File>,
    stdout: Option<std::fs::File>,
    stderr: Option<std::fs::File>,
    ended: Option<OwnedFd>,
    signals: sys::Signals,
    send: Vec<u8>,
    buf: Vec<u8>,
    /// Where the next line starts in `buf`, and how far its end was looked for.
    at: usize,
    seen: usize,
    looked: f64,
    gone: Option<f64>,
}

impl Pipes {
    fn open(p: &Proc) -> Result<Self, Failure> {
        let file = |fd| sys::adopt(fd).map(std::fs::File::from);
        let stdin = p.stdin.map(file).transpose()?;
        if let Some(f) = &stdin {
            sys::nonblocking(f, true)?;
        }
        Ok(Self {
            stdin,
            stdout: Some(file(p.stdout)?),
            stderr: Some(file(p.stderr)?),
            ended: sys::pidfd(p.pid),
            signals: sys::Signals::new(&[libc::SIGTERM, libc::SIGINT, libc::SIGUSR1, libc::SIGUSR2])?,
            send: STANDARD.decode(&p.send)?,
            buf: STANDARD.decode(&p.rest)?,
            at: 0,
            seen: 0,
            looked: 0.0,
            gone: None,
        })
    }

    fn next_line(&mut self) -> Option<std::ops::Range<usize>> {
        let from = self.at.max(self.seen);
        let Some(end) = self.buf[from..].iter().position(|b| *b == b'\n') else {
            self.seen = self.buf.len();
            // the end of the agent's output: what it wrote without an end of line is one too
            return (self.stdout.is_none() && self.at < self.buf.len()).then_some(self.at..self.buf.len());
        };
        Some(self.at..from + end)
    }

    fn used(&mut self, line: &std::ops::Range<usize>) {
        self.at = (line.end + 1).min(self.buf.len());
        if self.at == self.buf.len() || self.at > REST_MOST {
            self.buf.drain(..self.at);
            (self.at, self.seen) = (0, 0);
        }
    }

    /// Waits for something to happen, and takes it in. A signal ends the reading.
    fn wait(&mut self, p: &mut Proc, extra: Option<&OwnedFd>, most: usize, ms: i32) -> Option<Why> {
        let fd = |f: &Option<std::fs::File>| f.as_ref().map_or(-1, AsRawFd::as_raw_fd); // -1: not looked at
        let full = self.buf.len() > REST_MOST && extra.is_some();
        let ready = sys::poll(&[
            (self.signals.fd(), false),
            (if full { -1 } else { fd(&self.stdout) }, false),
            (fd(&self.stderr), false),
            (if self.send.is_empty() { -1 } else { fd(&self.stdin) }, true),
            (if p.rc.is_some() { -1 } else { self.ended.as_ref().map_or(-1, AsRawFd::as_raw_fd) }, false),
            (extra.map_or(-1, AsRawFd::as_raw_fd), false),
        ], ms);
        let mut chunk = [0u8; 65536];
        if ready[1] {
            match self.stdout.as_mut().map(|f| f.read(&mut chunk)) {
                Some(Ok(n)) if n > 0 => self.buf.extend_from_slice(&chunk[..n]),
                _ => self.stdout = None,
            }
        }
        if ready[2] {
            self.stderr_tail(p, &mut chunk, most);
        }
        if ready[3] {
            match self.stdin.as_mut().map(|f| f.write(&self.send)) {
                Some(Ok(n)) => drop(self.send.drain(..n)),
                Some(Err(e)) if e.kind() == std::io::ErrorKind::WouldBlock => {}
                _ => {
                    self.send.clear(); // the agent is gone, or takes no more
                    self.stdin = None;
                }
            }
        }
        if let (true, Some(f)) = (ready[5], extra) {
            // what changed is looked at whatever it was: only emptied here
            while sys::drain(f, &mut chunk) > 0 {}
        }
        if ready[0] { Some("signal") } else { None }
    }

    fn stderr_tail(&mut self, p: &mut Proc, chunk: &mut [u8], most: usize) {
        match self.stderr.as_mut().map(|f| f.read(chunk)) {
            Some(Ok(n)) if n > 0 => {
                p.err += &String::from_utf8_lossy(&chunk[..n]);
                if p.err.len() > most * 4 {
                    p.err.drain(..p.err.ceil_char_boundary(p.err.len() - most * 2));
                }
            }
            _ => self.stderr = None,
        }
    }
}

/// After each line, and when nothing comes: is the turn over?
fn over(h: &mut Hand, io: &mut Pipes) -> Option<Why> {
    let settled = h.proc.settle(h.settle_s);
    if !h.proc.turn_done || io.stdin.is_none() {
        return None;
    }
    if h.proc.tasks.is_empty() && settled {
        if h.warm_turn && !h.turn.warn_sent && h.proc.alive() {
            (h.turn.handover, h.turn.warm) = (true, true);
            return Some("over");
        }
        if io.send.is_empty() {
            io.stdin = None; // the agent ends
        }
        return None;
    }
    if h.proc.alive() && sys::monotonic() - io.looked >= 1.0 {
        // only background tasks run (a server may never end): a message sent meanwhile goes to this process at once
        io.looked = sys::monotonic();
        let head = &meta(&h.meta)["queue"][0];
        if head.is_object() && !truthy(&head["held"]) {
            h.turn.handover = true;
            return Some("over");
        }
    }
    None
}

/// The agent's output into the journal, until the turn is over or Python is needed.
fn read(h: &mut Hand, io: &mut Pipes) -> Why {
    loop {
        while let Some(at) = io.next_line() {
            let line = io.buf[at.clone()].to_vec();
            if h.line(&line).is_err() {
                return "odd";
            }
            io.used(&at);
            if h.unwritten {
                return "write";
            }
            if let Some(why) = over(h, io) {
                return why;
            }
        }
        if let Some(why) = over(h, io) {
            return why;
        }
        let t = sys::monotonic();
        if h.wake_at.is_some_and(|at| t >= at) {
            return "time";
        }
        let alive = h.proc.alive();
        if !alive {
            // a program it started can keep its output open for ever
            let gone = *io.gone.get_or_insert(t);
            if io.stdout.is_none() || t - gone >= h.grace_s {
                if io.stdout.is_some() {
                    eprintln!("claude exited but its output stayed open (a background program): turn ended");
                }
                return "exit";
            }
        }
        let quiet = alive && !h.proc.turn_done && h.proc.own_at.is_none() && io.ended.is_some();
        let next = h.wake_at.map_or(f64::MAX, |at| (at - t).max(0.0) * 1000.0 + 1.0);
        let ms = if quiet { next.min(60_000.0) as i32 } else { next.min(TICK_MS.into()) as i32 };
        if let Some(why) = io.wait(&mut h.proc, None, h.stderr_most, ms) {
            return why;
        }
    }
}

/// The agent kept between two messages: until there is one, or a reason to end it (Python looks at which).
fn wait_warm(h: &mut Hand, io: &mut Pipes) -> Why {
    let changes = h.meta.parent().and_then(sys::watch);
    loop {
        let m = meta(&h.meta);
        let left = h.wake_at.map_or(0.0, |at| at - sys::monotonic());
        if left <= 0.0 || truthy(&m["queue"]) || !truthy(&m["warm_until"]) || truthy(&m["archived"]) || !h.proc.alive() || low_memory(h.min_free) {
            return "warm";
        }
        let tick = if changes.is_some() { WARM_TICK_MS } else { 250 };
        if let Some(why) = io.wait(&mut h.proc, changes.as_ref(), h.stderr_most, tick.min((left * 1000.0) as i32 + 1)) {
            return why;
        }
    }
}

/// The computer is short of memory: an agent kept for nothing gives it back.
fn low_memory(share: f64) -> bool {
    let info = std::fs::read_to_string("/proc/meminfo").unwrap_or_default();
    let of = |name: &str| info.lines().find_map(|l| l.strip_prefix(name)?.split_whitespace().next()?.parse::<f64>().ok());
    of("MemAvailable:").zip(of("MemTotal:")).is_some_and(|(free, all)| free < share * all)
}

/// The state is another version's (an update while the conversation ran): given back as it came, Python goes on.
fn refuse(mut state: Value, why: &str) -> Failure {
    eprintln!("kokpit-core: the state of this turn is not understood ({why}): read by Python");
    let back: Vec<String> = Vec::deserialize(&state["back"]).unwrap_or_default();
    let fds: Vec<i32> = ["stdin", "stdout", "stderr"].iter().filter_map(|k| state["proc"][*k].as_i64()?.try_into().ok()).collect();
    state["why"] = "refused".into();
    state["signals"] = Value::Array(vec![]);
    sys::turn_into(&back, state.to_string().as_bytes(), &fds).into()
}

pub fn run(fd: i32) -> Result<Infallible, Failure> {
    let state: Value = serde_json::from_slice(&sys::read_all(fd)?)?;
    let mut h = match Hand::deserialize(&state) {
        Ok(h) => h,
        Err(e) => return Err(refuse(state, &e.to_string())),
    };
    let mut io = Pipes::open(&h.proc)?;
    let work = AssertUnwindSafe(|| if h.warm { wait_warm(&mut h, &mut io) } else { read(&mut h, &mut io) });
    // a fault here is not the end of the conversation: Python goes on from the line it happened on
    let why = std::panic::catch_unwind(work).unwrap_or("fault");
    if why == "exit" {
        let end = sys::monotonic() + 5.0;
        while io.stderr.is_some() && sys::monotonic() < end {
            io.wait(&mut h.proc, None, h.stderr_most, 200);
        }
    }
    if why == "over" {
        let _ = h.write_held(); // else Python's to judge: what a failed start printed
    }
    while let Some(s) = io.signals.next() {
        h.signals.push(s);
    }
    h.why = why.to_owned();
    h.proc.rest = STANDARD.encode(&io.buf[io.at..]);
    h.proc.send = STANDARD.encode(&io.send);
    let mut keep = Vec::new();
    if let Some(f) = &io.stdin {
        sys::nonblocking(f, false)?;
        keep.push(f.as_raw_fd());
    } else {
        h.proc.stdin = None;
    }
    keep.extend(io.stdout.iter().chain(&io.stderr).map(AsRawFd::as_raw_fd));
    if io.stdout.is_none() {
        h.proc.stdout = -1;
    }
    if io.stderr.is_none() {
        h.proc.stderr = -1;
    }
    Err(sys::turn_into(&h.back, &serde_json::to_vec(&h)?, &keep).into())
}
