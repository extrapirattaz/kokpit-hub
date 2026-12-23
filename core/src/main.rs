//! kokpit-core: the front of a Kokpit Hub server. It holds the public port and keeps Python (`kokpit serve`) behind a
//! private socket: starts it, starts it again when it falls, and answers by itself what needs no Python.
//!
//! Started by `kokpit serve` (server/maxxing/corelink.py), which hands over the open ports and this spec on a pipe:
//! {"state": DIR, "backend": [ARGV...], "doors": [{"fd": N, "secret": null | TEXT}]}
//!
//! `kokpit-core infinite` is another program in the same file: the process of one Infinite conversation (infinite.rs), and
//! `kokpit-core runner <session> FD` reads the agent of a conversation while it works (turn.rs).

mod auth;
mod context;
mod front;
mod infinite;
mod journal;
mod live;
mod page;
mod store;
mod sync;
mod sys;
mod talk;
mod translate;
mod turn;

use std::collections::HashMap;
use std::net::IpAddr;
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixListener;
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use hyper::Request;
use hyper_util::rt::{TokioIo, TokioTimer};
use serde_json::{json, Value};
use tokio::net::{TcpListener, UnixStream};
use tokio::signal::unix::{signal, SignalKind};
use tokio::sync::{watch, Semaphore};

use front::{Door, Failure, Front, Line, Policy, Seat};

#[global_allocator]
static MEMORY: sys::Memory = sys::Memory;

const HEAD_TIMEOUT: Duration = Duration::from_secs(30); // also how long an idle connection is kept
const HEAD_MOST: usize = 64 * 1024;
const CONNECTIONS: usize = 1024;
const PER_SOURCE: usize = 256; // not this machine: a proxy brings everybody from one address
const STOP_PYTHON: Duration = Duration::from_secs(11); // systemd kills everything after 15 s
const STEADY: Duration = Duration::from_secs(60);
const FEED_SILENT: Duration = Duration::from_secs(60); // Python says something every 15 s
const FEED_LINE_MOST: usize = 1024 * 1024;

fn log(what: impl std::fmt::Display) {
    eprintln!("kokpit-core: {what}");
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["--version"] => {
            println!("kokpit-core {}", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        ["infinite"] => match infinite::run() {
            Ok(()) => ExitCode::SUCCESS,
            Err(_) => ExitCode::FAILURE, // not said: an error could quote the conversation
        },
        ["runner", _session, fd] => match fd.parse().map_err(Failure::from).and_then(turn::run) {
            Ok(never) => match never {},
            Err(e) => {
                log(e);
                ExitCode::FAILURE
            }
        },
        ["--spec-fd", fd] => match fd.parse().map_err(Failure::from).and_then(run) {
            Ok(()) => ExitCode::SUCCESS,
            Err(e) => {
                log(e);
                ExitCode::FAILURE
            }
        },
        _ => {
            log("started by `kokpit serve`");
            ExitCode::from(2)
        }
    }
}

/// A private folder for the socket, deleted at the end. Short: a socket path holds about 100 characters.
struct Home(PathBuf);

impl Home {
    fn new() -> std::io::Result<Self> {
        use std::os::unix::fs::DirBuilderExt;
        // /run: a service of root
        let bases = [std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from), Some("/run".into()), Some(std::env::temp_dir())];
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.subsec_nanos());
        let mut last = std::io::Error::other("no folder for the socket");
        for base in bases.into_iter().flatten() {
            // fails when it exists: never somebody else's folder
            let dir = base.join(format!("kokpit-core-{}-{nanos:x}", std::process::id()));
            match std::fs::DirBuilder::new().mode(0o700).create(&dir) {
                Ok(()) => return Ok(Self(dir)),
                Err(e) => last = e,
            }
        }
        Err(last)
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.0.join("s"));
        let _ = std::fs::remove_dir(&self.0);
    }
}

fn run(spec_fd: i32) -> Result<(), Failure> {
    let spec: Value = serde_json::from_slice(&sys::read_all(spec_fd)?)?;
    let state = spec["state"].as_str().ok_or("spec: state")?;
    let backend: Vec<String> = spec["backend"].as_array().into_iter().flatten().filter_map(|a| a.as_str().map(str::to_owned)).collect();
    let mut doors = Vec::new();
    for d in spec["doors"].as_array().into_iter().flatten() {
        let fd = d["fd"].as_i64().and_then(|n| i32::try_from(n).ok()).ok_or("spec: fd")?;
        let secret = match &d["secret"] {
            Value::Null => None,
            Value::String(s) if !s.is_empty() => Some(s.clone()),
            _ => return Err("spec: secret".into()), // never a door open to everybody by mistake
        };
        doors.push((sys::listener(fd)?, Arc::new(Door { secret })));
    }
    if backend.is_empty() || doors.is_empty() {
        return Err("spec: backend or doors missing".into());
    }
    let home = Home::new()?;
    let socket = home.0.join("s");
    // held here, not by Python: while Python starts again, connections wait in the queue instead of failing
    let inner = UnixListener::bind(&socket)?;
    let threads = std::thread::available_parallelism().map_or(2, |n| n.get().clamp(2, 4));
    let rt = tokio::runtime::Builder::new_multi_thread().worker_threads(threads).enable_all().build()?;
    let done = rt.block_on(serve(Path::new(state), &backend, doors, socket, inner));
    rt.shutdown_timeout(Duration::from_secs(1));
    done
}

async fn serve(state: &Path, backend: &[String], doors: Vec<(std::net::TcpListener, Arc<Door>)>, socket: PathBuf, inner: UnixListener) -> Result<(), Failure> {
    let front = Arc::new(Front {
        socket,
        auth: Arc::new(auth::Checker::new(state.to_path_buf())),
        live: live::Live::new(),
        folders: Arc::new(sync::Folders::new(state)),
        sessions: state.join("sessions"),
        store: Arc::new(store::Store::new(state)),
        talk: talk::Talk::new(),
        pages: Arc::default(),
        policy: watch::Sender::new(None),
        ready: watch::Sender::new(false),
    });
    let (mut term, mut int) = (signal(SignalKind::terminate())?, signal(SignalKind::interrupt())?);
    let places = Arc::new(Semaphore::new(CONNECTIONS));
    let sources: Sources = Arc::default();
    let mut accepting = tokio::task::JoinSet::new();
    for (l, door) in doors {
        accepting.spawn(accept(TcpListener::from_std(l)?, door, front.clone(), places.clone(), sources.clone()));
    }
    accepting.spawn(feed(front.clone())); // ends with them: Python stops at once when nobody listens any more
    tokio::spawn(tell_browsers(front.clone()));
    let files = sys::raise_files()?;
    let mut wait = Duration::from_millis(500);
    // in this function, not in a task: it runs on the main thread, the one the child is tied to (sys::prepare_child)
    loop {
        let mut cmd = std::process::Command::new(&backend[0]);
        cmd.args(&backend[1..]).env("KOKPIT_CORE_SOCKET_FD", inner.as_raw_fd().to_string());
        sys::prepare_child(&mut cmd, &inner, files);
        let started = Instant::now();
        let mut child = tokio::process::Command::from(cmd).spawn()?;
        let ended = tokio::select! {
            s = child.wait() => s?,
            _ = term.recv() => return stop(&front, child, accepting).await,
            _ = int.recv() => return stop(&front, child, accepting).await,
        };
        front.ready.send_replace(false);
        if started.elapsed() > STEADY {
            wait = Duration::from_millis(500);
        }
        let why = ended.signal().map_or_else(|| format!("code {}", ended.code().unwrap_or(-1)), |s| format!("signal {s}"));
        log(format!("the server ended ({why}), started again in {:.1} s", wait.as_secs_f32()));
        tokio::select! {
            _ = tokio::time::sleep(wait) => {}
            _ = term.recv() => break,
            _ = int.recv() => break,
        }
        wait = (wait * 2).min(Duration::from_secs(10));
    }
    front.talk.close().await; // answers go on without Python
    Ok(())
}

async fn stop(front: &Front, mut child: tokio::process::Child, mut accepting: tokio::task::JoinSet<()>) -> Result<(), Failure> {
    accepting.shutdown().await; // no new visitor; the requests under way end with Python
    front.live.close_all();
    front.talk.close().await; // Python keeps a copy of each answer
    if let Some(pid) = child.id() {
        sys::terminate(pid);
    }
    if tokio::time::timeout(STOP_PYTHON, child.wait()).await.is_err() {
        log("the server did not stop in time: killed");
        child.kill().await?;
    }
    Ok(())
}

type Sources = Arc<Mutex<HashMap<IpAddr, usize>>>;

/// One connection of a visitor's address, given back when dropped.
struct Place(Sources, IpAddr);

impl Place {
    fn take(sources: &Sources, ip: IpAddr) -> Option<Self> {
        let mut open = sources.lock().unwrap_or_else(|e| e.into_inner());
        let n = open.entry(ip).or_default();
        if *n >= PER_SOURCE && !ip.is_loopback() {
            return None;
        }
        *n += 1;
        Some(Self(sources.clone(), ip))
    }
}

impl Drop for Place {
    fn drop(&mut self) {
        let mut open = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(n) = open.get_mut(&self.1) {
            *n -= 1;
            if *n == 0 {
                open.remove(&self.1);
            }
        }
    }
}

async fn accept(listener: TcpListener, door: Arc<Door>, front: Arc<Front>, places: Arc<Semaphore>, sources: Sources) {
    loop {
        let (tcp, peer) = match listener.accept().await {
            Ok(x) => x,
            Err(e) => {
                log(format!("a connection was not accepted: {e}")); // out of descriptors: some will come back
                tokio::time::sleep(Duration::from_millis(100)).await;
                continue;
            }
        };
        let ip = peer.ip().to_canonical();
        // full: closed at once, rather than a visitor that waits for ever
        let (Ok(all), Some(own)) = (places.clone().try_acquire_owned(), Place::take(&sources, ip)) else { continue };
        let _ = tcp.set_nodelay(true);
        let (front, door) = (front.clone(), door.clone());
        tokio::spawn(async move {
            // also held by a WebSocket, which outlives the HTTP connection it began on
            let seat: Seat = Arc::new((all, own));
            let service = hyper::service::service_fn(move |mut req| {
                req.extensions_mut().insert(seat.clone());
                front.clone().serve(req, ip, door.clone())
            });
            let mut http = hyper::server::conn::http1::Builder::new();
            http.timer(TokioTimer::new()).header_read_timeout(HEAD_TIMEOUT).max_buf_size(HEAD_MOST);
            // an error here is a visitor that left or did not speak HTTP: nothing to do about it
            let _ = http.serve_connection(TokioIo::new(tcp), service).with_upgrades().await;
        });
    }
}

async fn ask(socket: &Path, method: &str, path: &str, body: String) -> Result<(hyper::Response<hyper::body::Incoming>, Line), Failure> {
    let (mut to, conn) = hyper::client::conn::http1::handshake(TokioIo::new(UnixStream::connect(socket).await?)).await?;
    let line = Line::open(conn);
    let req = Request::builder().method(method).uri(path).header("host", "core").header("x-kokpit-core-call", "1")
        .body(Full::new(Bytes::from(body)))?;
    Ok((to.send_request(req).await?, line))
}

/// Python's one line of news: its policy first (it is ready), then every change the open pages must hear of.
async fn feed(front: Arc<Front>) {
    loop {
        if let Err(e) = listen(&front).await {
            if *front.ready.borrow() {
                log(format!("the server's feed stopped: {e}"));
            }
        }
        front.ready.send_replace(false);
        front.live.close_all();
        tokio::time::sleep(Duration::from_millis(200)).await;
    }
}

async fn listen(front: &Front) -> Result<(), Failure> {
    // no time limit here: the connection waits in the queue until Python has started
    let (res, _line) = ask(&front.socket, "GET", "/_core/feed", String::new()).await?;
    if res.status() != 200 {
        return Err(format!("status {}", res.status()).into());
    }
    let mut body = res.into_body();
    let mut rest: Vec<u8> = Vec::new();
    loop {
        let frame = tokio::time::timeout(FEED_SILENT, body.frame()).await.map_err(|_| "silent")?.ok_or("ended")??;
        rest.extend_from_slice(frame.data_ref().map_or(&[][..], |d| d));
        while let Some(end) = rest.iter().position(|b| *b == b'\n') {
            let line: Vec<u8> = rest.drain(..=end).collect();
            let news: Value = serde_json::from_slice(&line)?;
            if let Some(p) = news.get("policy") {
                front.policy.send_replace(Some(Policy::read(p).ok_or("a policy that is not understood")?));
                front.ready.send_replace(true);
            }
            if let Some(topics) = news.get("topics").and_then(Value::as_array) {
                front.live.publish(&topics.iter().filter_map(|t| t.as_str().map(str::to_owned)).collect::<Vec<_>>());
            }
        }
        if rest.len() > FEED_LINE_MOST {
            return Err("a line without end".into());
        }
    }
}

/// How many pages are open (Python works less when there is none), and the answers under way.
async fn tell_browsers(front: Arc<Front>) {
    let (mut count, mut ready, mut answers) = (front.live.count.subscribe(), front.ready.subscribe(), front.talk.state.subscribe());
    loop {
        let up = *ready.borrow_and_update();
        let news = json!({"open": *count.borrow_and_update(), "answers": *answers.borrow_and_update()}).to_string();
        if up {
            let told = ask(&front.socket, "POST", "/_core/browsers", news);
            let _ = tokio::time::timeout(Duration::from_secs(10), told).await;
        }
        let changed = tokio::select! { r = count.changed() => r, r = ready.changed() => r, r = answers.changed() => r };
        if changed.is_err() {
            return;
        }
    }
}
