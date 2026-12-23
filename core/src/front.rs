//! Every request: the page and the live updates are answered here, the rest goes to Python on its private socket.

use std::convert::Infallible;
use std::net::IpAddr;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use bytes::Bytes;
use http_body_util::combinators::UnsyncBoxBody;
use http_body_util::{BodyExt, Full, LengthLimitError, Limited, StreamBody};
use hyper::body::{Frame, Incoming};
use hyper::header::{self, HeaderMap, HeaderName, HeaderValue};
use hyper::{Method, Request, Response, StatusCode};
use hyper_util::rt::TokioIo;
use serde_json::{json, Value};
use tokio::io::{AsyncRead, AsyncWrite, AsyncWriteExt};
use tokio::net::UnixStream;
use tokio::sync::watch;

use crate::auth::{session_id, Auth, Checker, COOKIE};
use crate::journal::{is_id, Follower};
use crate::live::{Live, Slot};
use crate::page::{accepts, decode, gzip, Pages};
use crate::store::{No, Store, OWNER};
use crate::sync::{Ask, Folders, Refused};
use crate::talk::{self, Asks, Busy, Plan, Talk, PLAN};

pub type Failure = Box<dyn std::error::Error + Send + Sync>;
pub type Body = UnsyncBoxBody<Bytes, Failure>;
/// A visitor's place among the connections, given back when the last holder drops it.
pub type Seat = Arc<dyn std::any::Any + Send + Sync>;

/// The cookie of a member's device (api/kokpit.py).
const DEVICE: &str = "kk_device";
/// Headers only this program may set: Python believes them (corelink.py).
pub const OURS: &str = "x-kokpit-core";
const WAIT_READY: Duration = Duration::from_secs(20);
const GZIP_LEAST: u64 = 1024;
const GZIP_MOST: u64 = 16 * 1024 * 1024;
const GZIP_INLINE: usize = 64 * 1024;
const TUNNEL_END: Duration = Duration::from_secs(5);
const HOP: [&str; 7] = ["connection", "keep-alive", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade"];
// as app._HEADERS
const SECURITY: [(&str, &str); 4] = [
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "SAMEORIGIN"),
    ("referrer-policy", "same-origin"),
    ("permissions-policy", "camera=(), geolocation=(), payment=(), usb=(), serial=(), hid=(), bluetooth=(), midi=(), \
      magnetometer=(), gyroscope=(), accelerometer=(), display-capture=(), microphone=(self)"),
];

/// What Python says of itself on the feed, first when it starts, then when it changes.
#[derive(Clone, Default)]
pub struct Policy {
    pub dist: PathBuf,
    /// First segments of the paths outside /api/ that Python answers itself.
    pub own: Vec<String>,
    /// Paths under /api/ that need no sign-in, or check another permission.
    pub open_prefixes: Vec<String>,
    pub open_paths: Vec<String>,
}

impl Policy {
    pub fn read(v: &Value) -> Option<Self> {
        let list = |k: &str| -> Option<Vec<String>> {
            v.get(k)?.as_array()?.iter().map(|x| x.as_str().map(str::to_owned)).collect()
        };
        Some(Self { dist: v.get("dist")?.as_str()?.into(), own: list("own")?, open_prefixes: list("open_prefixes")?,
                    open_paths: list("open_paths")? })
    }

    fn is_open(&self, path: &str) -> bool {
        self.open_paths.iter().any(|p| p == path) || self.open_prefixes.iter().any(|p| path.starts_with(p.as_str()))
    }
}

/// An address this server listens on. `secret`: the one of a proxy in a container (proxylisten.py), asked of every request.
pub struct Door {
    pub secret: Option<String>,
}

/// A connection to Python, closed as soon as nobody waits for its answer: a visitor that left is known there at once,
/// not at the next thing Python would have said.
pub struct Line(Option<tokio::task::JoinHandle<()>>);

impl Line {
    pub fn open<T>(conn: T) -> Self
    where
        T: std::future::Future<Output = hyper::Result<()>> + Send + 'static,
    {
        Self(Some(tokio::spawn(async move {
            let _ = conn.await; // its errors are told to whoever waits for the answer
        })))
    }

    /// The connection lives on by itself (a WebSocket).
    fn keep(mut self) {
        self.0.take();
    }
}

impl Drop for Line {
    fn drop(&mut self) {
        if let Some(task) = &self.0 {
            task.abort();
        }
    }
}

pub struct Front {
    pub socket: PathBuf,
    pub auth: Arc<Checker>,
    pub live: Arc<Live>,
    pub pages: Arc<Pages>,
    pub folders: Arc<Folders>,
    /// The folder of the conversations.
    pub sessions: PathBuf,
    pub store: Arc<Store>,
    pub talk: Arc<Talk>,
    pub policy: watch::Sender<Option<Policy>>,
    /// Python answers.
    pub ready: watch::Sender<bool>,
}

pub fn full(b: impl Into<Bytes>) -> Body {
    Full::new(b.into()).map_err(|e: Infallible| match e {}).boxed_unsync()
}

pub fn error(status: StatusCode, code: &str, message: &str) -> Response<Body> {
    let mut r = Response::new(full(json!({"error": code, "message": message}).to_string()));
    *r.status_mut() = status;
    r.headers_mut().insert(header::CONTENT_TYPE, HeaderValue::from_static("application/json"));
    r.headers_mut().insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    r
}

fn unavailable() -> Response<Body> {
    let mut r = error(StatusCode::SERVICE_UNAVAILABLE, "starting", "The server is starting, try again in a moment");
    r.headers_mut().insert(header::RETRY_AFTER, HeaderValue::from_static("3"));
    r
}

fn cookie(headers: &HeaderMap, name: &str) -> Option<String> {
    // lossy: another program of this machine may have set a cookie that is not ASCII, its own affair
    let all = String::from_utf8_lossy(headers.get(header::COOKIE)?.as_bytes());
    let found = all.split(';').filter_map(|c| c.split_once('=')).rfind(|(k, _)| k.trim() == name)?;
    Some(found.1.trim().trim_matches('"').to_owned())
}

fn values(headers: &HeaderMap, name: &str) -> Vec<String> {
    let text = |v: &HeaderValue| String::from_utf8_lossy(v.as_bytes()).into_owned();
    headers.get_all(name).iter().map(text).flat_map(|v| v.split(',').map(|p| p.trim().to_owned()).collect::<Vec<_>>()).collect()
}

/// (visitor, scheme) as uvicorn's proxy headers and proxylisten.Gate give them: believed from this machine or with the
/// secret only.
fn visitor(headers: &HeaderMap, peer: IpAddr, secret: bool) -> (String, &'static str) {
    let direct = peer.to_canonical().to_string();
    if !secret && direct != "127.0.0.1" {
        return (direct, "http");
    }
    let hops = values(headers, "x-forwarded-for");
    let client = if secret {
        hops.last().and_then(|h| h.parse::<IpAddr>().ok()).map(|i| i.to_string())
    } else {
        hops.iter().rev().find(|h| *h != "127.0.0.1").or(hops.first()).cloned()
    };
    let proto = values(headers, "x-forwarded-proto");
    let scheme = if proto.last().is_some_and(|p| p.eq_ignore_ascii_case("https")) { "https" } else { "http" };
    (client.filter(|c| !c.is_empty()).unwrap_or(direct), scheme)
}

fn same_secret(given: &[u8], secret: &[u8]) -> bool {
    use sha2::{Digest, Sha256};
    // hashes: neither the length nor the first different byte shows in the time taken
    let (a, b) = (Sha256::digest(given), Sha256::digest(secret));
    a.iter().zip(b.iter()).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

/// A person's request on their conversations that needs nothing of Python. An id of another kind is Python's to refuse.
#[derive(Debug, PartialEq)]
enum Own {
    Ping,
    Chats,
    Read(String),
    Hide(String),
}

impl Own {
    /// `/kokpit/api/…`: a member's.
    fn member(method: &Method, path: &str) -> Option<Self> {
        match path.strip_prefix("/kokpit/api/")? {
            "ping" if method == Method::GET => Some(Self::Ping),
            "chats" if method == Method::GET => Some(Self::Chats),
            rest => Self::one(method, rest.strip_prefix("chats/")?),
        }
    }

    fn one(method: &Method, id: &str) -> Option<Self> {
        let known = !id.is_empty() && id.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
        match *method {
            Method::GET if known => Some(Self::Read(id.into())),
            Method::DELETE if known => Some(Self::Hide(id.into())),
            _ => None,
        }
    }

    /// `token`: a member's device; None: the owner, signed in.
    fn answer(&self, store: &Store, token: Option<&str>) -> Result<Value, No> {
        let member = if token.is_some() { Some(store.member_of(token)?) } else { None };
        let who = member.as_ref().map_or(OWNER, |m| m.id.as_str());
        let may = |v: &Value| member.as_ref().map_or(Ok(()), |m| m.check(v["mode"].as_str().unwrap_or("")));
        Ok(match self {
            Self::Ping => member.map_or(Value::Null, |m| json!({"minutes_today": m.minutes_today, "daily_minutes": m.daily_minutes})),
            Self::Chats => store.chats(who)?.into_iter().filter(|c| may(c).is_ok()).collect(),
            Self::Read(id) => {
                let found = store.chat(who, id)?;
                may(&found)?;
                found
            }
            Self::Hide(id) => {
                store.hide_chat(who, id)?;
                json!({"ok": true})
            }
        })
    }
}

fn answered(v: &Value, gz: bool) -> Response<Body> {
    let raw = v.to_string().into_bytes();
    let z = (gz && (GZIP_LEAST..=GZIP_MOST).contains(&(raw.len() as u64))).then(|| gzip(&raw)).flatten();
    let mut r = error(StatusCode::OK, "", "");
    if z.is_some() {
        r.headers_mut().insert(header::CONTENT_ENCODING, HeaderValue::from_static("gzip"));
        r.headers_mut().insert(header::VARY, HeaderValue::from_static("Accept-Encoding"));
    }
    *r.body_mut() = full(z.unwrap_or_else(|| raw.into()));
    r
}

fn flowing(frames: tokio::sync::mpsc::Receiver<Bytes>, kind: &'static str) -> Response<Body> {
    let mut r = Response::new(StreamBody::new(Frames(frames)).boxed_unsync());
    let h = r.headers_mut();
    h.insert(header::CONTENT_TYPE, HeaderValue::from_static(kind));
    h.insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    h.insert("x-accel-buffering", HeaderValue::from_static("no"));
    r
}

fn no(status: u16, code: &str, message: &str) -> Response<Body> {
    error(StatusCode::from_u16(status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR), code, message)
}

fn is_session_stream(path: &str) -> bool {
    path.strip_prefix("/api/sessions/").and_then(|p| p.strip_suffix("/stream")).is_some_and(|id| !id.is_empty() && !id.contains('/'))
}

impl Front {
    pub async fn serve(self: Arc<Self>, mut req: Request<Incoming>, peer: IpAddr, door: Arc<Door>) -> Result<Response<Body>, Infallible> {
        let html_csp = !req.uri().path().starts_with("/api/");
        let mut res = match self.gate(&mut req, peer, &door) {
            Ok(()) => self.route(req).await,
            Err(refused) => refused,
        };
        let h = res.headers_mut();
        for (k, v) in SECURITY {
            h.entry(HeaderName::from_static(k)).or_insert(HeaderValue::from_static(v));
        }
        if html_csp && h.get(header::CONTENT_TYPE).is_some_and(|t| t.as_bytes().starts_with(b"text/html")) {
            h.entry(header::CONTENT_SECURITY_POLICY).or_insert(HeaderValue::from_static(crate::page::SPA_CSP));
        }
        Ok(res)
    }

    /// What a visitor may not say for itself is taken out; who it is, is written instead.
    fn gate(&self, req: &mut Request<Incoming>, peer: IpAddr, door: &Door) -> Result<(), Response<Body>> {
        let h = req.headers_mut();
        let forged: Vec<HeaderName> = h.keys().filter(|k| k.as_str().starts_with(OURS)).cloned().collect();
        for k in forged {
            h.remove(k);
        }
        if let Some(secret) = &door.secret {
            let given = h.remove("x-maxxing-proxy");
            if !given.is_some_and(|g| same_secret(g.as_bytes(), secret.as_bytes())) {
                let mut r = Response::new(full("Forbidden\n"));
                *r.status_mut() = StatusCode::FORBIDDEN;
                r.headers_mut().insert(header::CONTENT_TYPE, HeaderValue::from_static("text/plain; charset=utf-8"));
                return Err(r);
            }
        }
        let (client, scheme) = visitor(h, peer, door.secret.is_some());
        if door.secret.is_some() && h.remove("x-forwarded-proto").is_some() {
            h.insert("x-forwarded-proto", HeaderValue::from_static(scheme)); // the one value the cookies' Secure reads
        }
        h.insert("x-kokpit-core-peer", HeaderValue::from_str(&client).unwrap_or(HeaderValue::from_static("?")));
        h.insert("x-kokpit-core-scheme", HeaderValue::from_static(scheme));
        Ok(())
    }

    async fn route(self: Arc<Self>, req: Request<Incoming>) -> Response<Body> {
        let policy = self.policy.borrow().clone();
        let raw = req.uri().path().to_owned();
        if !raw.starts_with("/api/") {
            if let Some(own) = Own::member(req.method(), &raw) {
                if let Some(done) = self.own(own, req.headers(), true).await {
                    return done;
                }
            }
            let plain = decode(&raw).and_then(|p| p.strip_prefix('/').map(str::to_owned));
            if let (Some(policy), Some(path)) = (policy, plain) {
                let first = path.split('/').next().unwrap_or("");
                let ours = matches!(*req.method(), Method::GET | Method::HEAD) && first != "api" && !policy.own.iter().any(|o| o == first);
                if ours && !req.headers().contains_key(header::UPGRADE) {
                    let (pages, headers) = (self.pages.clone(), req.headers().clone());
                    return tokio::task::spawn_blocking(move || pages.answer(&policy.dist, &path, &headers)).await
                        .unwrap_or_else(|_| error(StatusCode::INTERNAL_SERVER_ERROR, "internal", "The page cannot be read"));
                }
            }
            return self.forward(req, None).await;
        }
        let cookie = cookie(req.headers(), COOKIE);
        let mutating = matches!(*req.method(), Method::POST | Method::PUT | Method::PATCH | Method::DELETE);
        if mutating && policy.is_some_and(|p| !p.is_open(&raw)) && self.auth.check(cookie.as_deref()) == Auth::No {
            return sign_in(); // nothing of an unknown visitor's request is read
        }
        if let Some(ask) = Ask::of(req.method().as_str(), &raw) {
            if self.auth.check(cookie.as_deref()) == Auth::Yes {
                return self.exchange(req, ask).await;
            }
        }
        if let Some(own) = raw.strip_prefix("/api/kokpit/talk/").and_then(|id| Own::one(req.method(), id)) {
            if self.auth.check(cookie.as_deref()) == Auth::Yes {
                if let Some(done) = self.own(own, req.headers(), false).await {
                    return done;
                }
            }
        }
        if req.method() != Method::GET || (raw != "/api/stream" && !is_session_stream(&raw)) {
            return self.forward(req, None).await;
        }
        let signed = self.auth.check(cookie.as_deref());
        if signed == Auth::No {
            return sign_in();
        }
        if signed == Auth::Unknown {
            return self.forward(req, None).await; // Python checks the sign-in, then counts the place itself
        }
        let cookie = cookie.unwrap_or_default();
        let Some(slot) = self.live.slot(session_id(&cookie)) else {
            let mut r = error(StatusCode::TOO_MANY_REQUESTS, "too_many_streams", "Too many live views are open; close some tabs or panes");
            r.headers_mut().insert(header::RETRY_AFTER, HeaderValue::from_static("5"));
            return r;
        };
        let session = raw.strip_prefix("/api/sessions/").and_then(|p| p.strip_suffix("/stream"));
        let from = match req.uri().query() {
            None | Some("") => Some(0),
            Some(q) => q.strip_prefix("from=").filter(|n| n.bytes().all(|b| b.is_ascii_digit())).and_then(|n| n.parse().ok()),
        };
        if session.is_some_and(|id| !is_id(id) || from.is_none()) {
            return self.forward(req, Some(slot)).await; // Python says what is wrong with it
        }
        if !self.wait_ready().await {
            return unavailable();
        }
        let frames = if let (Some(id), Some(from)) = (session, from) {
            let mut asker = HeaderMap::new();
            for k in ["cookie", "x-kokpit-core-peer", "x-kokpit-core-scheme"] {
                for v in req.headers().get_all(k) {
                    asker.append(k, v.clone());
                }
            }
            let mut page = Follower::new(self.clone(), &self.sessions, id, from, asker, cookie, slot);
            let state = match page.look().await {
                Ok(s) => s.unwrap_or_default(),
                Err(StatusCode::NOT_FOUND) => return error(StatusCode::NOT_FOUND, "not_found", "Session not found"),
                Err(_) => return unavailable(),
            };
            let (tx, rx) = tokio::sync::mpsc::channel(1);
            tokio::spawn(page.run(state, tx));
            rx
        } else {
            self.live.open(self.auth.clone(), cookie, slot)
        };
        flowing(frames, "text/event-stream; charset=utf-8")
    }

    /// A step of a folder's exchange with a computer (sync.rs), without Python.
    async fn exchange(&self, req: Request<Incoming>, ask: Ask) -> Response<Body> {
        if req.method() != Method::GET && req.headers().get("x-maxxing").is_none_or(|v| v != "1") {
            return error(StatusCode::FORBIDDEN, "csrf", "Missing X-Maxxing header");
        }
        let gz = accepts(req.headers(), "gzip");
        let query = req.uri().query().unwrap_or("").to_owned();
        let body = match Limited::new(req.into_body(), ask.most()).collect().await {
            Ok(b) => b.to_bytes(),
            Err(e) if e.is::<LengthLimitError>() => return error(StatusCode::PAYLOAD_TOO_LARGE, "too_large", "Request body too large"),
            Err(_) => return error(StatusCode::BAD_REQUEST, "invalid", "The request was cut short"),
        };
        let folders = self.folders.clone();
        let done = tokio::task::spawn_blocking(move || match folders.answer(&ask, &query, &body, &crate::sys::stamp()) {
            Ok(v) => answered(&v, gz),
            Err(Refused(status, code, message)) => no(status, code, &message),
        });
        done.await.unwrap_or_else(|_| error(StatusCode::INTERNAL_SERVER_ERROR, "internal", "The exchange failed"))
    }

    /// A person's own conversations. None: only Python can answer.
    async fn own(&self, own: Own, headers: &HeaderMap, member: bool) -> Option<Response<Body>> {
        let (csrf, missing) = if member { ("x-kokpit", "Missing X-Kokpit header") } else { ("x-maxxing", "Missing X-Maxxing header") };
        if matches!(own, Own::Hide(_)) && headers.get(csrf).is_none_or(|v| v != "1") {
            return Some(error(StatusCode::FORBIDDEN, "csrf", missing));
        }
        let (store, gz) = (self.store.clone(), accepts(headers, "gzip"));
        let token = member.then(|| cookie(headers, DEVICE).unwrap_or_default());
        tokio::task::spawn_blocking(move || match own.answer(&store, token.as_deref()) {
            Ok(v) => Some(answered(&v, gz)),
            Err(No::Refused(status, code, message)) => Some(no(status, code, &message)),
            Err(No::Python(_)) => None,
        }).await.ok().flatten()
    }

    pub async fn wait_ready(&self) -> bool {
        let mut ready = self.ready.subscribe();
        let up = tokio::time::timeout(WAIT_READY, ready.wait_for(|r| *r)).await;
        matches!(up, Ok(Ok(_)))
    }

    /// What Python answers to a small question of this visitor.
    pub async fn python(&self, path: &str, asker: &HeaderMap) -> Result<(StatusCode, Bytes), Failure> {
        let mut req = Request::get(path).header(header::HOST, "core").body(Full::new(Bytes::new()))?;
        req.headers_mut().extend(asker.clone());
        let asked = async {
            let (mut to, conn) = hyper::client::conn::http1::handshake(TokioIo::new(UnixStream::connect(&self.socket).await?)).await?;
            let _line = Line::open(conn);
            let res = to.send_request(req).await?;
            Ok((res.status(), res.into_body().collect().await?.to_bytes()))
        };
        tokio::time::timeout(WAIT_READY, asked).await?
    }

    /// To Python, on a connection of its own: there is none kept open that Python could be closing meanwhile.
    async fn forward(self: &Arc<Self>, mut req: Request<Incoming>, slot: Option<Slot>) -> Response<Body> {
        if !self.wait_ready().await {
            return unavailable();
        }
        let api = req.uri().path().starts_with("/api/");
        let gz = api && req.method() != Method::HEAD && accepts(req.headers(), "gzip");
        let seat = req.extensions().get::<Seat>().cloned();
        let upgrade = req.headers().get(header::UPGRADE).cloned();
        let browser = upgrade.is_some().then(|| hyper::upgrade::on(&mut req));
        let device = cookie(req.headers(), DEVICE);
        let who = match decode(req.uri().path()).and_then(|p| talk::asks(req.method(), &p)) {
            None => None,
            Some(asks) => {
                let (store, token) = (self.store.clone(), device.clone().unwrap_or_default());
                tokio::task::spawn_blocking(move || match asks {
                    _ if !store.usable() => None,
                    Asks::Owner(chat) => Some(format!("{OWNER}/{chat}")),
                    Asks::Member => store.owner_of(&token).ok().flatten(),
                }).await.ok().flatten()
            }
        };
        // before Python counts what is left today: an answer that ends meanwhile is counted
        let busy = who.as_deref().map(|w| self.talk.claim(w));
        let h = req.headers_mut();
        let named: Vec<HeaderName> = values(h, "connection").iter().filter_map(|n| n.parse().ok()).collect();
        for k in named.iter().filter(|k| !k.as_str().starts_with(OURS)) {
            h.remove(k);
        }
        for k in HOP {
            h.remove(k);
        }
        if api {
            h.remove(header::ACCEPT_ENCODING); // compressed here
        }
        if let Some(free) = &busy {
            h.insert(PLAN, HeaderValue::from_static(if free.is_some() { "1" } else { "busy" }));
        }
        let mut busy = busy.flatten();
        if let Some(u) = upgrade {
            h.insert(header::UPGRADE, u);
            h.insert(header::CONNECTION, HeaderValue::from_static("upgrade"));
        }
        let sent = async {
            let io = TokioIo::new(UnixStream::connect(&self.socket).await?);
            let (mut to, conn) = hyper::client::conn::http1::handshake(io).await?;
            let line = Line::open(conn.with_upgrades());
            Ok::<_, Failure>((to.send_request(req).await?, line))
        };
        let (mut res, line) = match sent.await {
            Ok(r) => r,
            Err(e) => {
                eprintln!("kokpit-core: no answer from the server: {e}");
                return error(StatusCode::BAD_GATEWAY, "bad_gateway", "The server did not answer, try again");
            }
        };
        if res.status() == StatusCode::SWITCHING_PROTOCOLS {
            let Some(browser) = browser else {
                return error(StatusCode::BAD_GATEWAY, "bad_gateway", "Unexpected answer");
            };
            let python = hyper::upgrade::on(&mut res);
            line.keep();
            tokio::spawn(async move {
                let _seat = seat;
                if let (Ok(a), Ok(b)) = tokio::join!(browser, python) {
                    tunnel(TokioIo::new(a), TokioIo::new(b)).await;
                }
            });
            return res.map(|_| full(Bytes::new()));
        }
        if let Some(busy) = busy.take_if(|_| res.headers().contains_key(PLAN)) {
            let plan = res.into_body().collect().await.ok().and_then(|b| serde_json::from_slice::<Plan>(&b.to_bytes()).ok());
            let Some(plan) = plan else {
                eprintln!("kokpit-core: the plan of an answer is not understood");
                return error(StatusCode::BAD_GATEWAY, "bad_gateway", "The server did not answer, try again");
            };
            return flowing(talk::start(self.clone(), plan, device, busy), "application/x-ndjson");
        }
        for k in HOP {
            res.headers_mut().remove(k);
        }
        if gz && worth_gzip(res.headers()) {
            return compress(res, line).await;
        }
        res.map(|b| Held { body: b, _slot: slot, _busy: busy, _line: line }.boxed_unsync())
    }
}

/// Both ways until one side ends; the other then has a moment to say its last word, not for ever.
async fn tunnel(a: impl AsyncRead + AsyncWrite, b: impl AsyncRead + AsyncWrite) {
    let ((mut ar, mut aw), (mut br, mut bw)) = (tokio::io::split(a), tokio::io::split(b));
    let up = async {
        let _ = tokio::io::copy(&mut ar, &mut bw).await;
        let _ = bw.shutdown().await;
    };
    let down = async {
        let _ = tokio::io::copy(&mut br, &mut aw).await;
        let _ = aw.shutdown().await;
    };
    tokio::pin!(up, down);
    let _ = tokio::select! {
        () = &mut up => tokio::time::timeout(TUNNEL_END, down).await,
        () = &mut down => tokio::time::timeout(TUNNEL_END, up).await,
    };
}

fn sign_in() -> Response<Body> {
    error(StatusCode::UNAUTHORIZED, "auth_required", "Sign in required")
}

fn worth_gzip(h: &HeaderMap) -> bool {
    let len = h.get(header::CONTENT_LENGTH).and_then(|v| v.to_str().ok()).and_then(|v| v.parse::<u64>().ok());
    h.get(header::CONTENT_TYPE).is_some_and(|t| t.as_bytes().starts_with(b"application/json"))
        && !h.contains_key(header::CONTENT_ENCODING)
        && len.is_some_and(|n| (GZIP_LEAST..=GZIP_MOST).contains(&n))
}

async fn compress(res: Response<Incoming>, _line: Line) -> Response<Body> {
    let (mut parts, body) = res.into_parts();
    let raw = match body.collect().await {
        Ok(b) => b.to_bytes(),
        Err(_) => return error(StatusCode::BAD_GATEWAY, "bad_gateway", "The answer was cut short, try again"),
    };
    let copy = raw.clone();
    let z = if raw.len() <= GZIP_INLINE { gzip(&raw) } else { tokio::task::spawn_blocking(move || gzip(&copy)).await.ok().flatten() };
    let Some(z) = z else { return Response::from_parts(parts, full(raw)) };
    parts.headers.insert(header::CONTENT_ENCODING, HeaderValue::from_static("gzip"));
    parts.headers.insert(header::CONTENT_LENGTH, HeaderValue::from(z.len()));
    parts.headers.append(header::VARY, HeaderValue::from_static("Accept-Encoding"));
    Response::from_parts(parts, full(z))
}

/// The body of an answer, and the stream place it takes until it ends.
struct Held {
    body: Incoming,
    _slot: Option<Slot>,
    _busy: Option<Busy>, // an answer Python carries
    _line: Line,
}

impl hyper::body::Body for Held {
    type Data = Bytes;
    type Error = Failure;

    fn poll_frame(mut self: std::pin::Pin<&mut Self>, cx: &mut std::task::Context<'_>) -> std::task::Poll<Option<Result<Frame<Bytes>, Failure>>> {
        std::pin::Pin::new(&mut self.body).poll_frame(cx).map_err(Into::into)
    }

    fn is_end_stream(&self) -> bool {
        self.body.is_end_stream()
    }

    fn size_hint(&self) -> hyper::body::SizeHint {
        self.body.size_hint()
    }
}

struct Frames(tokio::sync::mpsc::Receiver<Bytes>);

impl futures_core::Stream for Frames {
    type Item = Result<Frame<Bytes>, Failure>;

    fn poll_next(mut self: std::pin::Pin<&mut Self>, cx: &mut std::task::Context<'_>) -> std::task::Poll<Option<Self::Item>> {
        self.0.poll_recv(cx).map(|b| b.map(|b| Ok(Frame::data(b))))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn headers(list: &[(&'static str, &'static str)]) -> HeaderMap {
        let mut h = HeaderMap::new();
        for (k, v) in list {
            h.append(*k, HeaderValue::from_static(v));
        }
        h
    }

    #[test]
    fn only_a_proxy_of_this_machine_says_who_the_visitor_is() {
        let h = headers(&[("x-forwarded-for", "6.6.6.6, 9.9.9.9"), ("x-forwarded-proto", "https")]);
        let who = |ip: &str, secret| visitor(&h, ip.parse().unwrap(), secret);
        assert_eq!(who("192.168.1.9", false), ("192.168.1.9".into(), "http"));
        assert_eq!(who("::ffff:192.168.1.9", false), ("192.168.1.9".into(), "http"));
        assert_eq!(who("127.0.0.1", false), ("9.9.9.9".into(), "https"));
        assert_eq!(who("172.17.0.5", true), ("9.9.9.9".into(), "https"));
        assert_eq!(visitor(&HeaderMap::new(), "127.0.0.1".parse().unwrap(), false), ("127.0.0.1".into(), "http"));
        assert_eq!(visitor(&headers(&[("x-forwarded-for", "junk")]), "172.17.0.5".parse().unwrap(), true).0, "172.17.0.5");
    }

    #[test]
    fn the_last_cookie_of_the_name_counts() {
        assert_eq!(cookie(&headers(&[("cookie", "a=1; mx_session=x; mx_session=\"y.z\"")]), COOKIE).as_deref(), Some("y.z"));
        assert_eq!(cookie(&headers(&[("cookie", "xmx_session=1")]), COOKIE), None);
        let mut h = HeaderMap::new();
        h.insert("cookie", HeaderValue::from_bytes(b"other=\xe9; mx_session=y").unwrap());
        assert_eq!(cookie(&h, COOKIE).as_deref(), Some("y"));
    }

    #[test]
    fn a_persons_own_conversations_and_nothing_else() {
        let (get, del) = (Method::GET, Method::DELETE);
        assert_eq!(Own::member(&get, "/kokpit/api/ping"), Some(Own::Ping));
        assert_eq!(Own::member(&get, "/kokpit/api/chats"), Some(Own::Chats));
        assert_eq!(Own::member(&get, "/kokpit/api/chats/0a"), Some(Own::Read("0a".into())));
        assert_eq!(Own::member(&del, "/kokpit/api/chats/0a"), Some(Own::Hide("0a".into())));
        for p in ["/kokpit/api/me", "/kokpit/api/chats/", "/kokpit/api/chats/0a/messages", "/kokpit/api/chats/%30", "/kokpit/ping", "/ping"] {
            assert_eq!(Own::member(&get, p), None, "{p}");
        }
        assert_eq!(Own::member(&Method::POST, "/kokpit/api/chats"), None);
        assert_eq!(Own::member(&Method::HEAD, "/kokpit/api/ping"), None);
    }

    #[test]
    fn only_the_stream_of_one_conversation_takes_a_place() {
        assert!(is_session_stream("/api/sessions/abc/stream"));
        for p in ["/api/sessions//stream", "/api/sessions/stream", "/api/sessions/a/b/stream", "/api/stream"] {
            assert!(!is_session_stream(p), "{p}");
        }
    }

    #[test]
    fn a_policy_with_a_field_missing_is_refused() {
        assert!(Policy::read(&json!({"dist": "/d", "own": [], "open_prefixes": [], "open_paths": []})).is_some());
        assert!(Policy::read(&json!({"dist": "/d", "own": [], "open_prefixes": []})).is_none());
    }
}
