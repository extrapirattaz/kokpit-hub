//! A model's answer in a conversation, as `kokpit_chat.answer`: its place in the queue, the notes on a long thread, the
//! words as they come, the tools, what it cost and what is kept. Python decides everything first (who may ask what, the
//! instructions, the model's server) and sends it as a `Plan`; it also runs the tools (`corelink.py`). It may fall and
//! start again meanwhile: the answer goes on.

use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use hyper::header::{ACCEPT, CONTENT_TYPE, HOST};
use hyper::{Method, Request};
use hyper_util::rt::TokioIo;
use serde::Deserialize;
use serde_json::{json, Map, Value};
use tokio::net::TcpStream;
use tokio::sync::{mpsc, oneshot, watch};

use crate::context::{self, LOOKUPS};
use crate::front::{Front, Line};
use crate::store::{Message, No, Notes, Store, OWNER};
use crate::translate::{dumps, strip, truthy};

/// On a request: this program can carry the answer. On what Python says to it: this is the plan, not the answer.
pub const PLAN: &str = "x-kokpit-core-plan";

// as kokpit_chat.py
const SLOTS: usize = 2;
// as kokpit_queue.py
const PASSED_MOST: u32 = 3;
const ROUNDS: usize = 8;
const RECHECK: Duration = Duration::from_secs(2);
const CONNECT: Duration = Duration::from_secs(10);
const SILENT: Duration = Duration::from_secs(600);
const LINE_MOST: usize = 16 * 1024 * 1024;
const SAVED: Duration = Duration::from_secs(30);
/// A sign of life for the proxies and phones between the page and here, while a model thinks or reads a long thread.
const ALIVE: Duration = Duration::from_secs(15);
const CLOSE: Duration = Duration::from_secs(5);

#[derive(Deserialize)]
pub struct Plan {
    pub member: String,
    chat: String,
    priority: i64,
    /// The model's server, whatever relay stands before it: one queue each.
    #[serde(default)]
    engine: String,
    #[serde(default)]
    loaded: bool,
    /// None: only gets the thread ready for this model, before the next question.
    content: Option<String>,
    title: String,
    model: String,
    host: String,
    port: u16,
    path: String,
    upstream: String,
    system: String,
    /// Characters of conversation this model can take.
    chars: usize,
    most: i64,
    /// Tokens left today.
    left: Option<i64>,
    /// A part of `chars` is kept for what the tools bring back.
    lookups: bool,
    thread_tools: Vec<Value>,
    tools: Vec<Value>,
    names: Vec<String>,
    project: String,
    notes_prompt: String,
    condense_prompt: String,
    no_tools: String,
}

/// A request that asks a model for an answer.
#[derive(Debug, PartialEq)]
pub enum Asks {
    Member,
    /// The conversation.
    Owner(String),
}

/// `path` as Python will read it: decoded.
pub fn asks(method: &Method, path: &str) -> Option<Asks> {
    let (member, rest) = match path.strip_prefix("/kokpit/api/chats/") {
        Some(rest) => (true, rest),
        None => (false, path.strip_prefix("/api/kokpit/talk/")?),
    };
    let (id, what) = rest.split_once('/')?;
    let is = method == Method::POST && !id.is_empty() && matches!(what, "messages" | "prepare");
    is.then(|| if member { Asks::Member } else { Asks::Owner(id.into()) })
}

fn line(v: &Value) -> Bytes {
    format!("{v}\n").into()
}

fn failure(code: &str, message: &str) -> Bytes {
    line(&json!({"error": code, "message": message}))
}

// ---- the queue ------------------------------------------------------------------------------------
/// What decides whose turn it is.
#[derive(Clone, Copy)]
struct Asked<'a> {
    who: &'a str,
    priority: i64,
    engine: &'a str,
    model: &'a str,
    /// The engine said it has this model in memory.
    loaded: bool,
}

struct Waiting {
    who: String,
    priority: i64,
    engine: String,
    model: String,
    loaded: bool,
    arrival: u64,
    passed: u32,
    go: oneshot::Sender<()>,
}

/// One queue per engine, as `kokpit_queue.Queue`: the priority the owner gave, then the model already in memory, then the
/// person served longest ago, then arrival; nobody of the same priority is overtaken more than `PASSED_MOST` times.
#[derive(Default)]
struct Queue {
    busy: BTreeSet<String>,
    writing: BTreeMap<String, String>, // {who: engine}
    waiting: Vec<Waiting>,
    last_model: BTreeMap<String, String>, // {engine: the last model started there}
    served: BTreeMap<String, u64>,        // {person: when, as a count of turns}
    count: u64,
}

/// "owner/<conversation>" is the owner, whichever the conversation.
fn person(who: &str) -> &str {
    who.split('/').next().unwrap_or(who)
}

impl Queue {
    fn rank(&self, w: &Waiting) -> (i64, bool, bool, u64, u64) {
        let hot = self.last_model.get(&w.engine).map_or(w.loaded, |m| *m == w.model);
        (w.priority, w.passed < PASSED_MOST, !hot, self.served.get(person(&w.who)).copied().unwrap_or(0), w.arrival)
    }

    fn tick(&mut self) -> u64 {
        self.count += 1;
        self.count
    }

    /// The free places of this engine go to the first ones still waiting for it.
    fn serve(&mut self, engine: &str) {
        while self.writing.values().filter(|e| *e == engine).count() < SLOTS {
            let line = self.waiting.iter().enumerate().filter(|(_, w)| w.engine == engine);
            let Some(at) = line.min_by_key(|(_, w)| self.rank(w)).map(|(i, _)| i) else { return };
            let first = self.waiting.remove(at);
            if first.go.send(()).is_err() {
                continue;
            }
            for w in self.waiting.iter_mut().filter(|w| w.engine == engine && w.arrival < first.arrival) {
                w.passed += 1;
            }
            let now = self.tick();
            self.served.insert(person(&first.who).into(), now);
            self.last_model.insert(first.engine.clone(), first.model);
            self.writing.insert(first.who, first.engine);
        }
    }

    fn place(&self, who: &str) -> usize {
        let Some(mine) = self.waiting.iter().find(|w| w.who == who) else { return 0 };
        let rank = self.rank(mine);
        1 + self.waiting.iter().filter(|w| w.engine == mine.engine && self.rank(w) < rank).count()
    }
}

/// The answers under way.
pub struct Talk {
    queue: Mutex<Queue>,
    /// {who: "writing", "waiting N" or ""}, what the owner sees (`kokpit_chat.activity`).
    pub state: watch::Sender<BTreeMap<String, String>>,
    /// How many are carried here; Python carries the others (a device's model...).
    // shortcut: those wait in Python's own queue, two more may be written then; one queue the day both serve the same GPUs
    here: watch::Sender<usize>,
    closing: watch::Sender<bool>,
}

/// Who has one answer at a time: a member, or a conversation of the owner. Held from before the plan until the end.
pub struct Busy(Arc<Talk>, String);
/// A place among the ones being written, or in the queue for it.
struct Turn {
    talk: Arc<Talk>,
    who: String,
    engine: String,
    go: oneshot::Receiver<()>,
}

impl Drop for Busy {
    fn drop(&mut self) {
        self.0.change(|q| q.busy.remove(&self.1));
    }
}

impl Drop for Turn {
    fn drop(&mut self) {
        self.talk.change(|q| {
            q.waiting.retain(|w| w.who != self.who);
            q.writing.remove(&self.who);
            q.serve(&self.engine);
        });
    }
}

impl Talk {
    pub fn new() -> Arc<Self> {
        Arc::new(Self { queue: Mutex::default(), state: watch::Sender::default(), here: watch::Sender::new(0), closing: watch::Sender::new(false) })
    }

    fn change<T>(&self, f: impl FnOnce(&mut Queue) -> T) -> T {
        let mut q: MutexGuard<Queue> = self.queue.lock().unwrap_or_else(|e| e.into_inner());
        let done = f(&mut q);
        let now = q.busy.iter().map(|who| {
            let what = match q.place(who) {
                _ if q.writing.contains_key(who) => "writing".into(),
                0 => String::new(),
                n => format!("waiting {n}"),
            };
            (who.clone(), what)
        }).collect();
        self.state.send_if_modified(|s| if *s == now { false } else { *s = now; true });
        done
    }

    pub fn claim(self: &Arc<Self>, who: &str) -> Option<Busy> {
        self.change(|q| q.busy.insert(who.into())).then(|| Busy(self.clone(), who.into()))
    }

    fn enter(self: &Arc<Self>, a: Asked) -> Turn {
        let (tx, go) = oneshot::channel();
        self.change(|q| {
            let arrival = q.tick();
            q.waiting.push(Waiting { who: a.who.into(), priority: a.priority, engine: a.engine.into(), model: a.model.into(), loaded: a.loaded, arrival, passed: 0, go: tx });
            q.serve(a.engine);
        });
        Turn { talk: self.clone(), who: a.who.into(), engine: a.engine.into(), go }
    }

    /// The server stops: what was written so far is kept, as when the person presses Stop.
    pub async fn close(&self) {
        self.closing.send_replace(true);
        let _ = tokio::time::timeout(CLOSE, self.here.subscribe().wait_for(|n| *n == 0)).await;
    }
}

// ---- the model's server ---------------------------------------------------------------------------
enum End {
    Refused(String, String),
    /// The model's server said no.
    Model(u16),
    /// It does not answer; `true`: it was never reached.
    Unreachable(bool),
    Left,
}

struct Events {
    body: hyper::body::Incoming,
    _line: Line,
    held: Vec<u8>,
    ended: bool,
}

impl Events {
    async fn open(plan: &Plan, body: &Value) -> Result<Self, End> {
        let tcp = tokio::time::timeout(CONNECT, TcpStream::connect((plan.host.as_str(), plan.port))).await;
        let tcp = tcp.ok().and_then(Result::ok).ok_or(End::Unreachable(true))?;
        let _ = tcp.set_nodelay(true);
        let sent = async {
            let (mut to, conn) = hyper::client::conn::http1::handshake(TokioIo::new(tcp)).await?;
            let _line = Line::open(conn);
            let host = if plan.host.contains(':') { format!("[{}]:{}", plan.host, plan.port) } else { format!("{}:{}", plan.host, plan.port) };
            let req = Request::post(format!("{}/v1/chat/completions", plan.path)).header(HOST, host).header(ACCEPT, "*/*")
                .header(CONTENT_TYPE, "application/json").body(Full::new(Bytes::from(body.to_string())))?;
            Ok::<_, crate::front::Failure>((to.send_request(req).await?, _line))
        };
        let (res, _line) = tokio::time::timeout(SILENT, sent).await.ok().and_then(Result::ok).ok_or(End::Unreachable(false))?;
        if res.status() != 200 {
            return Err(End::Model(res.status().as_u16()));
        }
        Ok(Self { body: res.into_body(), _line, held: Vec::new(), ended: false })
    }

    /// The next event; anything else on the stream ("[DONE]", a comment) is passed over.
    async fn next(&mut self) -> Result<Option<Map<String, Value>>, End> {
        loop {
            let end = self.held.iter().position(|b| *b == b'\n').map(|i| i + 1);
            if let Some(end) = end.or((self.ended && !self.held.is_empty()).then_some(self.held.len())) {
                let raw: Vec<u8> = self.held.drain(..end).collect();
                if let Some(Ok(Value::Object(event))) = raw.strip_prefix(b"data:").map(serde_json::from_slice) {
                    return Ok(Some(event));
                }
                continue;
            }
            if self.ended {
                return Ok(None);
            }
            match tokio::time::timeout(SILENT, self.body.frame()).await {
                Ok(None) => self.ended = true,
                Ok(Some(Ok(f))) if self.held.len() < LINE_MOST => self.held.extend_from_slice(f.data_ref().map_or(&[][..], |d| d)),
                _ => return Err(End::Unreachable(false)),
            }
        }
    }
}

fn total(event: &Map<String, Value>) -> i64 {
    event.get("usage").and_then(|u| u.get("total_tokens")).and_then(Value::as_f64).unwrap_or(0.0).clamp(0.0, 1e12) as i64
}

fn delta(event: &mut Map<String, Value>) -> Map<String, Value> {
    match event.get_mut("choices").and_then(|c| c.get_mut(0)).and_then(|c| c.get_mut("delta")).map(Value::take) {
        Some(Value::Object(d)) => d,
        _ => Map::new(),
    }
}

/// A tool the model calls; it arrives in fragments, by index.
#[derive(Debug, Default, PartialEq)]
struct Call {
    id: String,
    name: String,
    arguments: String,
}

fn collect(calls: &mut BTreeMap<i64, Call>, pieces: Option<&Value>) {
    for p in pieces.and_then(Value::as_array).into_iter().flatten() {
        let call = calls.entry(p["index"].as_i64().unwrap_or(0)).or_default();
        for (field, v) in [(&mut call.id, &p["id"]), (&mut call.name, &p["function"]["name"])] {
            if let Some(s) = v.as_str().filter(|s| !s.is_empty()) {
                *field = s.into();
            }
        }
        match &p["function"]["arguments"] {
            Value::String(s) => call.arguments.push_str(s),
            v if truthy(v) => call.arguments.push_str(&dumps(v)),
            _ => {}
        }
    }
}

// ---- the answer -----------------------------------------------------------------------------------
/// An empty line now and then: the page skips it.
async fn alive(out: &mpsc::Sender<Bytes>) -> std::convert::Infallible {
    loop {
        tokio::time::sleep(ALIVE).await;
        let _ = out.try_send(Bytes::from_static(b"\n")); // full: the page has enough to read
    }
}

struct Here(Arc<Talk>);

impl Drop for Here {
    fn drop(&mut self) {
        self.0.here.send_modify(|n| *n -= 1);
    }
}

struct Answer {
    front: Arc<Front>,
    who: String,
    plan: Plan,
    /// The member's device, looked at again as the answer goes; None: the owner.
    token: Option<String>,
    out: mpsc::Sender<Bytes>,
    said: String,
    used: i64,
    /// Characters given to the model; 0: nothing left this server.
    sent: usize,
    /// Characters of reasoning the person does not see.
    hidden: usize,
    stored: bool,
    acted: bool,
}

/// Starts the answer; the lines of the page come out of the channel. The page leaving stops it.
pub fn start(front: Arc<Front>, plan: Plan, token: Option<String>, busy: Busy) -> mpsc::Receiver<Bytes> {
    let (out, rx) = mpsc::channel(32);
    let token = if plan.member == OWNER { None } else { Some(token.unwrap_or_default()) };
    let answer = Answer { front, who: busy.1.clone(), plan, token, out, said: String::new(), used: 0, sent: 0, hidden: 0, stored: false, acted: false };
    tokio::spawn(answer.run(busy));
    rx
}

impl Answer {
    async fn run(mut self, busy: Busy) {
        let (talk, out) = (self.front.talk.clone(), self.out.clone());
        talk.here.send_modify(|n| *n += 1);
        let _here = Here(talk.clone());
        let mut closing = talk.closing.subscribe();
        let end = tokio::select! {
            end = self.write() => end,
            () = out.closed() => Err(End::Left),
            _ = closing.wait_for(|c| *c) => Err(End::Left),
            never = alive(&out) => match never {},
        };
        let last = self.last(end);
        self.keep().await; // before the last line: the page reads the conversation again as soon as it has it
        if let Some(last) = last {
            drop(busy);
            let _ = out.send(last).await;
            self.copy().await;
        } else {
            self.copy().await; // the server may be stopping: it waits for this
            drop(busy);
        }
    }

    fn last(&mut self, end: Result<bool, End>) -> Option<Bytes> {
        let nothing = self.used == 0 && self.said.is_empty();
        Some(match end {
            Ok(true) => line(&json!({"done": true, "tokens": self.cost()})),
            // never a silent end: cut off, or everything spent on reasoning
            Ok(false) => failure("empty", "The model wrote nothing. Ask again, or pick another model"),
            Err(End::Refused(code, message)) => failure(&code, &message),
            Err(End::Model(status)) => {
                if nothing {
                    self.sent = 0;
                }
                eprintln!("kokpit-core: model {} answered {status}", self.plan.model);
                failure("model_error", "The model server refused the request")
            }
            Err(End::Unreachable(never)) => {
                if never && nothing {
                    self.sent = 0;
                }
                failure("server_unreachable", "The model server is not answering")
            }
            Err(End::Left) => return None,
        })
    }

    fn cost(&self) -> i64 {
        if self.used > 0 { self.used } else { ((self.sent + self.hidden + self.said.chars().count()) / 4) as i64 }
    }

    /// What was generated counts and stays, however it ended.
    async fn keep(&mut self) {
        let (member, chat, model) = (self.plan.member.clone(), self.plan.chat.clone(), self.plan.model.clone());
        let (cost, said) = ((self.sent > 0).then(|| self.cost()), std::mem::take(&mut self.said));
        let kept = self.db(move |s| {
            let usage = cost.map_or(Ok(()), |n| s.add_usage(&member, n));
            if !said.is_empty() {
                s.add_message(&chat, "assistant", &said, &model, "")?;
            }
            usage
        });
        let _ = kept.await; // said in the log
    }

    /// The copy in the person's folder. Python away: it is made at the next answer.
    async fn copy(&self) {
        if (self.stored || self.sent > 0) && *self.front.ready.borrow() {
            let what = json!({"member": self.plan.member, "chat": self.plan.chat}).to_string();
            let _ = tokio::time::timeout(SAVED, crate::ask(&self.front.socket, "POST", "/_core/saved", what)).await;
        }
    }

    async fn say(&self, v: Value) -> Result<(), End> {
        self.out.send(line(&v)).await.map_err(|_| End::Left)
    }

    async fn db<T: Send + 'static>(&self, f: impl FnOnce(&Store) -> Result<T, No> + Send + 'static) -> Result<T, End> {
        let store = self.front.store.clone();
        let done = tokio::task::spawn_blocking(move || f(&store)).await.unwrap_or_else(|e| Err(No::Python(e.to_string())));
        done.map_err(|e| match e {
            No::Refused(_, code, message) => End::Refused(code.into(), message),
            No::Python(why) => {
                eprintln!("kokpit-core: the conversations cannot be read or written: {why}");
                End::Refused("internal".into(), "The conversations cannot be read or written right now".into())
            }
        })
    }

    /// Refused as soon as the member is paused, revoked or removed.
    async fn current(&self) -> Result<(), End> {
        let Some(token) = self.token.clone() else { return Ok(()) };
        self.db(move |s| s.member_of(Some(&token)).map(|_| ())).await
    }

    /// Waits for a place, telling the person where they are.
    async fn turn(&self) -> Result<Turn, End> {
        let mut turn = self.front.talk.enter(Asked { who: &self.who, priority: self.plan.priority, engine: &self.plan.engine, model: &self.plan.model, loaded: self.plan.loaded });
        loop {
            if turn.go.try_recv().is_ok() {
                return Ok(turn);
            }
            let place = self.front.talk.change(|q| q.place(&self.who));
            if place > 0 {
                self.say(json!({"queued": place})).await?;
            }
            match tokio::time::timeout(RECHECK, &mut turn.go).await {
                Ok(_) => return Ok(turn),
                Err(_) => self.current().await?,
            }
        }
    }

    fn body(&self, messages: &[Value], max_tokens: i64) -> Value {
        json!({"model": self.plan.upstream, "stream": true, "stream_options": {"include_usage": true}, "messages": messages,
               "max_tokens": max_tokens})
    }

    /// true: something was said or done.
    async fn write(&mut self) -> Result<bool, End> {
        let _turn = self.turn().await?;
        let chat = self.plan.chat.clone();
        if let Some(content) = self.plan.content.clone() {
            let (chat, title) = (chat.clone(), self.plan.title.clone());
            self.stored = true;
            self.db(move |s| s.add_message(&chat, "user", &content, "", &title)).await?;
        }
        let (thread, notes) = self.db(move |s| Ok((s.thread(&chat)?, s.notes(&chat)?))).await?;
        let chars = self.plan.chars;
        let mut lookups = chars / LOOKUPS;
        let given = if self.plan.lookups { chars - lookups } else { chars };
        let split = context::split(&thread, notes.as_ref(), given);
        let (mut text, kept) = (split.notes, split.kept);
        if !split.older.is_empty() || text.chars().count() + context::size(kept) > given {
            text = self.convert(notes, text, split.older, chars).await?;
        } else if self.plan.content.is_none() {
            self.say(json!({"converting": [0, 1]})).await?;
        }
        let about = context::note(&text, &thread, kept.len());
        let mut system = [self.plan.system.as_str(), about.as_str()].into_iter().filter(|x| !x.is_empty()).collect::<Vec<_>>().join("\n\n");
        let mut size = 0; // of `messages`, in characters
        let mut messages = vec![Value::Null];
        for (role, content) in context::given(kept) {
            size += content.chars().count();
            messages.push(json!({"role": role, "content": content}));
        }
        let mut offer = if kept.len() < thread.len() { self.plan.thread_tools.clone() } else { Vec::new() };
        offer.extend(self.plan.tools.iter().cloned());
        messages[0] = json!({"role": "system", "content": system});
        if self.plan.content.is_none() {
            return self.warm(messages, &offer).await;
        }
        let mut checked = Instant::now();
        for round in 0..=ROUNDS {
            let most = self.plan.left.map_or(self.plan.most, |left| (left - self.used).min(self.plan.most));
            if most <= 0 {
                return Err(End::Refused("limit".into(), "Today's token limit is reached".into()));
            }
            let mut body = self.body(&messages, most);
            let last = round == ROUNDS || lookups == 0;
            if !offer.is_empty() {
                body["tools"] = json!(offer);
                if last {
                    body["tool_choice"] = "none".into();
                }
            }
            // counted from here: stopping before the first word must not be free
            self.sent += size + system.chars().count();
            let mut events = match Events::open(&self.plan, &body).await {
                Err(End::Model(400 | 422)) if round == 0 && !offer.is_empty() => {
                    offer.clear(); // a model without tools: it answers with what it is given
                    system = format!("{system}\n\n{}", self.plan.no_tools);
                    messages[0]["content"] = system.clone().into();
                    continue;
                }
                opened => opened?,
            };
            let (mut calls, mut said, mut tokens) = (BTreeMap::new(), String::new(), 0);
            while let Some(mut event) = events.next().await? {
                tokens = match total(&event) {
                    0 => tokens,
                    n => n,
                };
                let piece = delta(&mut event);
                let thought = ["reasoning", "reasoning_content"].iter().find_map(|k| piece.get(*k)?.as_str().filter(|s| !s.is_empty()));
                self.hidden += thought.map_or(0, |s| s.chars().count());
                collect(&mut calls, piece.get("tool_calls"));
                if let Some(word) = piece.get("content").and_then(Value::as_str).filter(|s| !s.is_empty()) {
                    let word = if said.is_empty() && !self.said.is_empty() { format!("\n\n{word}") } else { word.into() };
                    said.push_str(&word);
                    self.said.push_str(&word);
                    self.say(json!({"delta": word})).await?;
                }
                if checked.elapsed() > RECHECK {
                    self.current().await?;
                    checked = Instant::now();
                }
            }
            drop(events);
            self.used += tokens;
            if calls.is_empty() || offer.is_empty() || last {
                break;
            }
            for (n, call) in calls.values_mut().enumerate() {
                if call.id.is_empty() {
                    call.id = format!("call_{round}_{n}");
                }
            }
            size += said.chars().count();
            messages.push(json!({"role": "assistant", "content": said, "tool_calls": calls.values().map(|c| {
                let arguments = if c.arguments.is_empty() { "{}" } else { &c.arguments };
                json!({"id": c.id, "type": "function", "function": {"name": c.name, "arguments": arguments}})
            }).collect::<Vec<_>>()}));
            let mut asked = false;
            for call in calls.values() {
                self.say(json!({"tool": call.name, "about": context::head(&call.arguments, 200)})).await?;
                let (result, question) = self.tool(call, &offer).await?;
                asked |= question;
                let shown = match context::head(&result, lookups) {
                    "" => "No room left: answer with what you have.",
                    some => some,
                };
                size += shown.chars().count();
                lookups = lookups.saturating_sub(result.chars().count());
                messages.push(json!({"role": "tool", "tool_call_id": call.id, "content": shown}));
            }
            if asked {
                break; // the person's turn to speak
            }
            self.current().await?;
        }
        Ok(!self.said.is_empty() || self.acted)
    }

    /// Reads the thread once now: the next question finds it in the model's memory.
    async fn warm(&mut self, mut messages: Vec<Value>, offer: &[Value]) -> Result<bool, End> {
        messages.pop_if(|m| m["role"] == "assistant");
        self.sent += messages.iter().map(|m| m["content"].as_str().map_or(0, |c| c.chars().count())).sum::<usize>();
        let mut body = self.body(&messages, 1);
        if !offer.is_empty() {
            body["tools"] = json!(offer);
        }
        let mut events = Events::open(&self.plan, &body).await?;
        while let Some(event) = events.next().await? {
            self.used += total(&event);
        }
        self.say(json!({"converting": [1, 1]})).await?;
        Ok(true)
    }

    /// (what the model reads, whether the person is asked something). Whatever fails is told to the model.
    async fn tool(&mut self, call: &Call, offer: &[Value]) -> Result<(String, bool), End> {
        let allowed: Vec<&Value> = offer.iter().map(|t| &t["function"]["name"]).collect();
        let what = json!({"name": call.name, "arguments": call.arguments, "allowed": allowed, "chat": self.plan.chat,
                          "names": self.plan.names, "project": self.plan.project});
        let done = async {
            if !self.front.wait_ready().await {
                return None;
            }
            let (res, _line) = crate::ask(&self.front.socket, "POST", "/_core/tool", what.to_string()).await.ok()?;
            let ok = res.status() == 200;
            let body = res.into_body().collect().await.ok()?.to_bytes();
            serde_json::from_slice::<Value>(&body).ok().filter(|_| ok)
        };
        let Some(done) = done.await else { return Ok(("Failed: this tool did not answer".into(), false)) };
        let result = done["result"].as_str().unwrap_or("").to_owned();
        if let Some(card) = done["question"].as_str() {
            let block = if self.said.is_empty() { card.to_owned() } else { format!("\n\n{card}") };
            self.said.push_str(&block);
            self.say(json!({"delta": block})).await?;
            return Ok((result, true));
        }
        if done["action"].is_object() {
            self.acted = true;
            let mut action = done["action"].clone();
            if !self.plan.project.is_empty() {
                action["project"] = self.plan.project.clone().into();
            }
            self.say(json!({"action": action})).await?;
        }
        Ok((result, false))
    }

    // ---- the notes on the older part
    async fn asked(&mut self, instructions: &str, text: &str) -> Result<String, End> {
        self.current().await?;
        self.sent += text.chars().count();
        let messages = [json!({"role": "system", "content": instructions}), json!({"role": "user", "content": text})];
        let mut events = Events::open(&self.plan, &self.body(&messages, self.plan.most)).await?;
        let mut got = String::new();
        while let Some(mut event) = events.next().await? {
            self.used += total(&event);
            got.push_str(delta(&mut event).get("content").and_then(Value::as_str).unwrap_or(""));
        }
        Ok(got)
    }

    /// Notes brought down to `most` characters, read in parts this model can take; each part keeps its share, so that the
    /// latest facts are never the ones cut off.
    async fn shorter(&mut self, text: &str, most: usize, chars: usize) -> Result<String, End> {
        let parts = context::parts(text, chars / 2);
        let share = (most / parts.len().max(1)).saturating_sub(2);
        let mut out = Vec::new();
        for part in &parts {
            let got = self.asked(&format!("{} At most {share} characters.", self.plan.condense_prompt), part).await?;
            let got = if strip(&got).is_empty() { part } else { strip(&got) };
            out.push(context::head(got, share).to_owned());
        }
        Ok(out.join("\n\n"))
    }

    /// Reads `older` piece by piece and adds to the notes, kept after each piece: a conversion cut short goes on from there.
    async fn convert(&mut self, last: Option<Notes>, mut text: String, older: &[Arc<Message>], chars: usize) -> Result<String, End> {
        let (most, at_once) = (chars / 4, context::piece_chars(chars));
        let pieces = context::pieces(older, at_once);
        let of = pieces.len().max(1);
        if let Some(last) = last.filter(|_| text.chars().count() > most) {
            self.say(json!({"converting": [0, of]})).await?; // written for a model with a larger context
            text = self.shorter(&text, most, chars).await?;
            self.note(last.upto, &text).await?;
        }
        for (i, piece) in pieces.iter().enumerate() {
            self.say(json!({"converting": [i, of]})).await?;
            // one message longer than a piece is cut: its full text can still be searched
            let read = context::written(piece);
            let got = self.asked(&self.plan.notes_prompt.clone(), context::head(&read, at_once + 2_000)).await?;
            if strip(&got).is_empty() {
                return Err(End::Refused("convert_failed".into(), "The model wrote no notes: try again or pick another model".into()));
            }
            text = strip(&format!("{text}\n\n{}", strip(&got))).to_owned();
            if text.chars().count() > most {
                text = self.shorter(&text, most, chars).await?;
            }
            self.note(piece[piece.len() - 1].id, &text).await?;
        }
        self.say(json!({"converting": [of, of]})).await?;
        Ok(text)
    }

    async fn note(&self, upto: i64, text: &str) -> Result<(), End> {
        let (chat, model, notes) = (self.plan.chat.clone(), self.plan.model.clone(), Notes { upto, text: text.into() });
        self.db(move |s| s.save_notes(&chat, &notes, &model)).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_message_or_a_model_picked_asks_for_an_answer() {
        for p in ["/kokpit/api/chats/ab/messages", "/api/kokpit/talk/ab/prepare"] {
            assert!(asks(&Method::POST, p).is_some() && asks(&Method::GET, p).is_none(), "{p}");
        }
        assert_eq!(asks(&Method::POST, "/api/kokpit/talk/ab/messages"), Some(Asks::Owner("ab".into())));
        for p in ["/kokpit/api/chats", "/kokpit/api/chats//messages", "/api/kokpit/talk/ab", "/api/kokpit/talk/ab/c/messages"] {
            assert!(asks(&Method::POST, p).is_none(), "{p}");
        }
    }

    #[tokio::test]
    async fn the_queue_serves_by_priority_then_arrival() {
        let talk = Talk::new();
        let names = ["a", "b", "late", "kid", "dad", "mum"];
        let busy: Vec<_> = names.iter().map(|w| talk.claim(w).unwrap()).collect();
        assert!(talk.claim("kid").is_none());
        let mut turns: Vec<_> = names.iter().zip([3, 3, 3, 5, 1, 3]).map(|(w, p)| Some(talk.enter(Asked { who: w, priority: p, engine: "gpu", model: "m", loaded: false }))).collect();
        let state = |who: &str| talk.state.borrow().get(who).cloned();
        assert_eq!(names.map(|w| state(w).unwrap()), ["writing", "writing", "waiting 2", "waiting 4", "waiting 1", "waiting 3"]);
        turns[5] = None; // mum leaves the queue
        assert_eq!((state("kid").as_deref(), state("mum").as_deref()), (Some("waiting 3"), Some("")));
        turns[0] = None;
        assert_eq!(state("dad").as_deref(), Some("writing"));
        assert!(turns[4].as_mut().unwrap().go.try_recv().is_ok() && turns[2].as_mut().unwrap().go.try_recv().is_err());
        turns[4] = None;
        turns[1] = None;
        assert_eq!((state("late").as_deref(), state("kid").as_deref()), (Some("writing"), Some("writing")));
        drop((turns, busy));
        talk.close().await;
        let q = talk.queue.lock().unwrap();
        assert!(q.busy.is_empty() && q.writing.is_empty() && q.waiting.is_empty());
    }

    /// Who is served, in order, one place being free at a time (the scenarios of test_kokpit_queue.py).
    fn served(asked: &[(&str, i64, &str)]) -> Vec<String> {
        let talk = Talk::new();
        let enter = |(who, priority, model): (&str, i64, &str)| talk.enter(Asked { who, priority, engine: "gpu", model, loaded: false });
        let mut now = Some(enter(("first", 3, "big")));
        let _long = enter(("long", 3, "big"));
        let mut turns: Vec<Turn> = asked.iter().map(|a| enter(*a)).collect();
        let mut order = Vec::new();
        while now.is_some() {
            drop(now.take());
            if let Some(at) = turns.iter_mut().position(|t| t.go.try_recv().is_ok()) {
                let turn = turns.remove(at);
                order.push(turn.who.clone());
                now = Some(turn);
            }
        }
        order
    }

    #[test]
    fn everyone_in_turn_the_model_in_memory_first_and_nobody_starved() {
        let mine = [("owner/0", 3, "big"), ("owner/1", 3, "big"), ("owner/2", 3, "big"), ("mum", 3, "big"), ("kid", 3, "big")];
        assert_eq!(served(&mine), ["owner/0", "mum", "kid", "owner/1", "owner/2"]);
        let small = [("dad", 3, "small"), ("p0", 3, "big"), ("p1", 3, "big"), ("p2", 3, "big"), ("p3", 3, "big"), ("p4", 3, "big")];
        assert_eq!(served(&small), ["p0", "p1", "p2", "dad", "p3", "p4"]);
        assert_eq!(served(&[("mum", 3, "big"), ("dad", 1, "small")]), ["dad", "mum"]);
    }

    #[test]
    fn an_engine_does_not_wait_for_another() {
        let talk = Talk::new();
        let ask = |who, engine| talk.enter(Asked { who, priority: 3, engine, model: "m", loaded: false });
        let (_a, _b, mut c, mut d) = (ask("a", "gpu"), ask("b", "gpu"), ask("c", "gpu"), ask("d", "laptop"));
        assert!(c.go.try_recv().is_err() && d.go.try_recv().is_ok());
    }

    #[test]
    fn a_call_in_fragments_is_put_together() {
        let mut calls = BTreeMap::new();
        collect(&mut calls, Some(&json!([{"index": 0, "id": "c1", "function": {"name": "search", "arguments": "{\"q\":"}}])));
        collect(&mut calls, Some(&json!([{"index": 0, "function": {"arguments": " 1}"}}, {"index": 1, "function": {"name": "open", "arguments": {"u": 2}}}])));
        collect(&mut calls, Some(&json!("junk")));
        assert_eq!(calls[&0], Call { id: "c1".into(), name: "search".into(), arguments: "{\"q\": 1}".into() });
        assert_eq!(calls[&1].arguments, "{\"u\": 2}");
    }
}
