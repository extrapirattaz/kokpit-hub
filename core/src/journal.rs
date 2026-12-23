//! A conversation's live stream (`/api/sessions/<id>/stream`): what its journal says, as it is written, and its state.
//!
//! The rules are those of `api/sessions.py: _sse` and `sessions/normalize.py`, which stay the reference. The journal is
//! read here; the state of the conversation is Python's to tell, asked again when its file changes. Lines this program
//! does not know well (`Odd`: a journal of before, a picture to prepare) are read by Python too, from the same place.
//! While Python starts again the stream stays open, and the journal goes on.

use std::io::{Read, Seek, SeekFrom};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::pin::Pin;
use std::sync::Arc;
use std::time::Duration;

use bytes::Bytes;
use hyper::header::HeaderMap;
use hyper::StatusCode;
use serde_json::{json, Map, Value};
use tokio::sync::mpsc::Sender;
use tokio::time::Instant;

use crate::auth::Auth;
use crate::front::{Failure, Front};
use crate::live::Slot;
use crate::translate::{strip, truthy, Odd};

const PING: Duration = Duration::from_secs(15);
const STATE_AGAIN: Duration = Duration::from_secs(1); // of a conversation at work: a runner that died is seen there
const LATER: Duration = Duration::from_secs(3);
const TICK: Duration = Duration::from_millis(100);
const TICK_QUIET: Duration = Duration::from_millis(250);
const QUIET_AFTER: Duration = Duration::from_secs(3);
const CHUNK: u64 = 4 * 1024 * 1024;
const SERVED: [&str; 8] = ["init", "assistant", "thinking", "tool_use", "tool_result", "task", "note", "result"];
const RESULT_ONLY_STORED: [&str; 7] = ["final_text", "windows", "thread_cost_total", "expires_at", "auto", "ttft_ms", "num_turns"];
const PICTURES: [&str; 14] = [".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".heic", ".tif", ".mp4", ".m4v", ".mov", ".webm", ".mkv"];

/// `store.ID_RE`.
pub fn is_id(s: &str) -> bool {
    s.len() == 36 && s.bytes().enumerate().all(|(i, b)| if matches!(i, 8 | 13 | 18 | 23) { b == b'-' } else { matches!(b, b'0'..=b'9' | b'a'..=b'f') })
}

// ---- a line of the journal -> an event of the API ------------------------------------------------------------------

fn text(v: &Value) -> Result<&str, Odd> {
    match v {
        Value::String(s) => Ok(s),
        v if !truthy(v) => Ok(""),
        _ => Err(Odd),
    }
}

fn or<'a>(s: &'a str, other: &'a str) -> &'a str {
    if s.is_empty() { other } else { s }
}

fn list(v: &Value) -> Result<&[Value], Odd> {
    match v {
        Value::Array(a) => Ok(a),
        v if !truthy(v) => Ok(&[]),
        _ => Err(Odd),
    }
}

fn at(ev: &Value) -> Result<Value, Odd> {
    for k in ["at", "mx_at"] {
        match &ev[k] {
            Value::Number(n) => return Ok(n.as_f64().ok_or(Odd)?.into()),
            Value::Bool(_) => return Err(Odd),
            _ => {}
        }
    }
    if ev["timestamp"].is_string() { Err(Odd) } else { Ok(Value::Null) }
}

/// Who sent a message that the owner did not type.
fn sender(f: &Value) -> Result<Option<Value>, Odd> {
    if !f.is_object() || !(truthy(&f["kind"]) || truthy(&f["session"])) {
        return Ok(None);
    }
    let mut out = json!({"kind": or(text(&f["kind"])?, "session")});
    for k in ["title", "path", "session"] {
        if truthy(&f[k]) {
            out[k] = text(&f[k])?.into();
        }
    }
    let mut reports = Vec::new();
    for r in list(&f["reports"])? {
        match &r["id"] {
            Value::Bool(_) => return Err(Odd),
            id if id.is_i64() => reports.push(json!({"id": id, "outcome": or(text(&r["outcome"])?, "done")})),
            _ => {}
        }
    }
    if !reports.is_empty() {
        out["reports"] = reports.into();
    }
    Ok(Some(out))
}

fn user(ev: &Value) -> Result<Value, Odd> {
    let mut out = json!({"type": "user", "text": text(&ev["text"])?, "attachments": list(&ev["attachments"])?, "at": at(ev)?,
                         "source": or(text(&ev["source"])?, "web")});
    let strings = |v: &Value| list(v)?.iter().map(|x| x.as_str().map(str::to_owned).ok_or(Odd)).collect::<Result<Vec<_>, _>>();
    if truthy(&ev["voice"]) {
        out["voice"] = strings(&ev["voice"])?.into();
    }
    if ev["client_ids"].is_array() {
        out["client_ids"] = strings(&ev["client_ids"])?.into();
    }
    if truthy(&ev["injected"]) {
        out["injected"] = true.into();
    }
    if matches!(ev["kind"].as_str(), Some("compact" | "handoff" | "seed")) {
        out["kind"] = ev["kind"].clone();
    }
    if let Some(m) = ev["mentions"].as_array() {
        out["mentions"] = m.iter().filter(|m| m.is_object() && truthy(&m["label"])).cloned().collect();
    }
    if let Some(from) = sender(&ev["from"])? {
        out["from"] = from;
        if let Some(s) = ev["shown"].as_str().filter(|s| !strip(s).is_empty()) {
            out["shown"] = s.into();
        }
    }
    Ok(out)
}

/// One line of Harness itself.
fn own(kind: &str, ev: &Value) -> Result<Option<Value>, Odd> {
    Ok(match kind {
        "mx_user" => Some(user(ev)?),
        "mx_voice" => {
            let error = Some(text(&ev["error"])?).filter(|e| !e.is_empty());
            let mut out = json!({"type": "voice_text", "text": text(&ev["text"])?, "error": error, "at": at(ev)?});
            if truthy(&ev["stopped"]) {
                out["stopped"] = true.into();
            }
            Some(out)
        }
        "mx_hide" => match &ev["ref"] {
            Value::Bool(_) => return Err(Odd),
            r if r.is_number() => Some(json!({"type": "hide", "ref": r, "hidden": ev["hidden"] != false, "at": at(ev)?})),
            _ => None,
        },
        "mx_changes" => {
            let kept = |r: &Value| ["root", "name", "branch", "approx", "add", "del", "files", "more"].iter()
                .map(|k| ((*k).to_owned(), r[*k].clone())).collect::<Map<_, _>>();
            let repos: Vec<_> = list(&ev["repos"])?.iter().filter(|r| r.is_object() && truthy(&r["root"])).map(kept).collect();
            if repos.is_empty() { None } else { Some(json!({"type": "changes", "n": ev["n"], "repos": repos, "at": at(ev)?})) }
        }
        "mx_note" => {
            let (said, level) = (text(&ev["text"])?, or(text(&ev["level"])?, "info"));
            let mut out = json!({"type": "note", "text": said, "level": level, "at": at(ev)?});
            if ev["stopped"] == true || (level == "warn" && (said == "Stopped." || said.starts_with("Turn stopped after "))) {
                out["stopped"] = true.into();
            }
            Some(out)
        }
        "mx_done" => {
            let code = &ev["code"];
            if code.is_null() || *code == 0 || truthy(&ev["stopped"]) || truthy(&ev["timed_out"]) {
                return Ok(None);
            }
            let tail = strip(text(&ev["stderr"])?);
            let end = tail.char_indices().rev().nth(499).map_or(tail, |(i, _)| &tail[i..]);
            let said = if end.is_empty() { format!("Turn failed (exit code {}).", code.as_i64().ok_or(Odd)?) } else { format!("Turn failed: {end}") };
            Some(json!({"type": "note", "text": said, "level": "error", "failed": true, "at": at(ev)?}))
        }
        _ => None,
    })
}

/// One line as the API serves it, None when it is not.
fn served(line: &str) -> Result<Option<Value>, Odd> {
    let ev: Value = serde_json::from_str(line).map_err(|_| Odd)?;
    let kind = ev["type"].as_str().ok_or(Odd)?;
    let out = if kind.starts_with("mx_") {
        own(kind, &ev)?
    } else if ev["v"].as_i64() != Some(2) {
        return Err(Odd); // a journal of before the contract, or of a later version
    } else if !SERVED.contains(&kind) || truthy(&ev["sub"]) {
        None
    } else {
        let mut out: Map<String, Value> = ev.as_object().into_iter().flatten().filter(|(k, _)| *k != "v" && !k.starts_with('_'))
            .map(|(k, v)| (k.clone(), v.clone())).collect();
        out.insert("at".into(), at(&ev)?);
        if kind == "result" {
            if !out.contains_key("cost_usd") {
                out.insert("cost_usd".into(), ev["thread_cost_total"].as_f64().unwrap_or(0.0).into());
            }
            RESULT_ONLY_STORED.iter().for_each(|k| drop(out.shift_remove(*k)));
        }
        Some(out.into())
    };
    if let Some(e) = out.as_ref().filter(|e| e["type"] == "assistant" || e["type"] == "user") {
        let picture = |s: &str| s.contains('.') && { let s = s.to_ascii_lowercase(); PICTURES.iter().any(|p| s.contains(p)) };
        if picture(text(&e["text"])?) || e["attachments"].as_array().into_iter().flatten().any(|a| a.as_str().is_none_or(picture)) {
            return Err(Odd); // Python makes its thumbnails as soon as it hears of it
        }
    }
    Ok(out)
}

/// The events from `offset`, where the next ones start, and whether some are waiting.
type News = (Vec<Value>, u64, bool);

/// The whole lines from `offset`, 4 MB at most.
fn read(log: &Path, offset: u64) -> Result<News, Odd> {
    let mut f = std::fs::File::open(log).map_err(|_| Odd)?;
    let mut raw = Vec::new();
    f.seek(SeekFrom::Start(offset)).and_then(|_| f.by_ref().take(CHUNK).read_to_end(&mut raw)).map_err(|_| Odd)?;
    let Some(end) = raw.iter().rposition(|b| *b == b'\n') else {
        // a line still being written, or a huge one
        return if (raw.len() as u64) < CHUNK { Ok((vec![], offset, false)) } else { Err(Odd) };
    };
    let mut events = Vec::new();
    for line in raw[..end].split(|b| *b == b'\n') {
        let line = String::from_utf8_lossy(line);
        let line = strip(&line);
        if !line.is_empty() {
            events.extend(served(line)?);
        }
    }
    let next = offset + end as u64 + 1;
    let more = !events.is_empty() && f.metadata().is_ok_and(|m| m.len() > next);
    Ok((events, next, more))
}

/// `service.offset_valid`: the start of a line of this journal.
fn starts_a_line(log: &Path, offset: u64) -> bool {
    let mut b = [0u8];
    offset == 0 || std::fs::File::open(log).is_ok_and(|mut f| {
        f.metadata().is_ok_and(|m| offset <= m.len()) && f.seek(SeekFrom::Start(offset - 1)).is_ok() && f.read_exact(&mut b).is_ok() && b[0] == b'\n'
    })
}

// ---- the stream ----------------------------------------------------------------------------------------------------

type Ident = (u64, i64, i64, u64);

fn ident(p: &Path) -> Option<Ident> {
    std::fs::metadata(p).ok().map(|m| (m.ino(), m.mtime(), m.mtime_nsec(), m.size()))
}

fn frame(event: &str, data: &str) -> Bytes {
    format!("event: {event}\ndata: {data}\n\n").into()
}

/// One page that looks at one conversation.
pub struct Follower {
    front: Arc<Front>,
    id: String,
    offset: u64,
    /// Whose questions to Python these are.
    asker: HeaderMap,
    cookie: String,
    _slot: Slot,
    log: PathBuf,
    meta: PathBuf,
    seen: Option<Ident>,
    read_at: Instant,
    state: Bytes,
    running: bool,
    /// The last question got an answer: a new one need not wait.
    told: bool,
    /// Python could not read the journal either: not asked again before then.
    later: Option<Instant>,
}

/// The stream is over: nothing more, or a last word.
type End = Option<Bytes>;

/// Python's answer about the conversation, and what its file was before the question.
type Look = (Option<Ident>, Result<(StatusCode, Bytes), Failure>);

impl Follower {
    pub fn new(front: Arc<Front>, sessions: &Path, id: &str, offset: u64, asker: HeaderMap, cookie: String, slot: Slot) -> Self {
        let (log, meta) = (sessions.join(format!("{id}.log")), sessions.join(format!("{id}.json")));
        Self { front, id: id.to_owned(), offset, asker, cookie, _slot: slot, log, meta, seen: None, read_at: Instant::now(), state: Bytes::new(), running: false, told: true, later: None }
    }

    /// The conversation as Python describes it now: Some when it says something new. The status, when it is not there.
    pub async fn look(&mut self) -> Result<Option<Bytes>, StatusCode> {
        let answer = self.ask().await;
        self.learn(answer)
    }

    fn ask(&mut self) -> Pin<Box<dyn std::future::Future<Output = Look> + Send>> {
        self.read_at = Instant::now();
        let seen = ident(&self.meta); // before the question: a change meanwhile is asked about again
        let (front, path, asker) = (self.front.clone(), format!("/api/sessions/{}", self.id), self.asker.clone());
        Box::pin(async move { (seen, front.python(&path, &asker).await) })
    }

    fn learn(&mut self, (seen, answer): Look) -> Result<Option<Bytes>, StatusCode> {
        self.told = matches!(answer, Ok((StatusCode::OK, _)));
        match answer {
            Ok((StatusCode::OK, body)) => {
                self.seen = seen;
                if body == self.state {
                    return Ok(None);
                }
                self.running = serde_json::from_slice::<Value>(&body).is_ok_and(|s| s["state"] == "running");
                self.state = body.clone();
                Ok(Some(body))
            }
            Ok((status, _)) => Err(status),
            Err(_) => Err(StatusCode::BAD_GATEWAY),
        }
    }

    async fn news(&mut self) -> Result<Option<News>, End> {
        if self.later.is_some_and(|t| t > Instant::now()) {
            return Ok(None);
        }
        let (log, offset) = (self.log.clone(), self.offset);
        if let Ok(Ok(news)) = tokio::task::spawn_blocking(move || read(&log, offset)).await {
            return Ok(Some(news));
        }
        if !*self.front.ready.borrow() {
            return Ok(None);
        }
        self.later = Some(Instant::now() + LATER);
        let (status, body) = match self.front.python(&format!("/api/sessions/{}/events?from={offset}", self.id), &self.asker).await {
            Ok(r) => r,
            Err(_) => return Ok(None), // it will be asked again
        };
        match (status, serde_json::from_slice::<Value>(&body)) {
            (StatusCode::NOT_FOUND, _) => Err(Some(frame("state", "null"))),
            (StatusCode::OK, Ok(mut v)) => match (v["reset"] == true, v["next"].as_u64(), v["events"].take()) {
                (false, Some(next), Value::Array(events)) => {
                    self.later = None;
                    Ok(Some((events, next, v["more"] == true)))
                }
                _ => Err(Some(frame("reset", "{}"))),
            },
            _ => Ok(None),
        }
    }

    pub async fn run(mut self, first: Bytes, out: Sender<Bytes>) {
        if out.send(Bytes::from_static(b"retry: 3000\n\n")).await.is_err() {
            return;
        }
        if let Err(Some(last)) = self.follow(first, &out).await {
            let _ = out.send(last).await;
        }
    }

    async fn follow(&mut self, first: Bytes, out: &Sender<Bytes>) -> Result<std::convert::Infallible, End> {
        if !starts_a_line(&self.log, self.offset) {
            return Err(Some(frame("reset", "{}"))); // the page's place belongs to an older journal
        }
        let mut inode = ident(&self.log).map(|i| i.0);
        let mut first = Some(first);
        let (mut said, mut changed) = (Instant::now(), Instant::now());
        // the question under way and its answer: the journal never waits for them
        let (mut asked, mut answer) = (None, None);
        loop {
            if self.front.auth.check(Some(&self.cookie)) != Auth::Yes {
                return Err(None);
            }
            let (log, meta) = (ident(&self.log), ident(&self.meta));
            if let Some((ino, .., size)) = log {
                if inode.is_some_and(|i| i != ino) || size < self.offset {
                    return Err(Some(frame("reset", "{}"))); // written again (compaction), or shrunk
                }
                inode = Some(ino);
            }
            if meta.is_none() {
                return Err(Some(frame("state", "null"))); // deleted
            }
            let mut more = false;
            let mut frames = Vec::new();
            if log.is_some_and(|l| l.3 > self.offset) {
                if let Some((events, next, waiting)) = self.news().await? {
                    (self.offset, more) = (next, waiting);
                    if !events.is_empty() {
                        frames.push(frame("events", &json!({"events": events, "next": next}).to_string()));
                    }
                }
            }
            if let Some(s) = first.take() {
                frames.push(frame("state", &String::from_utf8_lossy(&s)));
            }
            match answer.take().map(|a| self.learn(a)) {
                Some(Ok(Some(s))) => frames.push(frame("state", &String::from_utf8_lossy(&s))),
                Some(Err(StatusCode::NOT_FOUND)) => return Err(Some(frame("state", "null"))),
                Some(Err(StatusCode::UNAUTHORIZED)) => return Err(None),
                _ => {}
            }
            let again = self.read_at.elapsed() >= STATE_AGAIN;
            if asked.is_none() && *self.front.ready.borrow() && ((meta != self.seen && (again || self.told)) || (self.running && again)) {
                asked = Some(self.ask());
            }
            if !frames.is_empty() {
                (said, changed) = (Instant::now(), Instant::now());
            } else if said.elapsed() >= PING {
                said = Instant::now();
                frames.push(Bytes::from_static(b": ping\n\n"));
            }
            for f in frames {
                out.send(f).await.map_err(|_| None)?;
            }
            if more {
                continue; // a long backlog
            }
            let tick = if self.running && changed.elapsed() < QUIET_AFTER { TICK } else { TICK_QUIET };
            tokio::select! {
                () = tokio::time::sleep(tick) => {}
                a = async { match asked.as_mut() { Some(q) => q.await, None => std::future::pending().await } } => (asked, answer) = (None, Some(a)),
                () = out.closed() => return Err(None),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_id_of_a_conversation_is_a_file_name() {
        assert!(is_id("0a1b2c3d-0000-4000-8000-0123456789ab"));
        for s in ["", "0A1b2c3d-0000-4000-8000-0123456789ab", "../../../../etc/passwd/xxxxxxxxxxxxxxx", "0a1b2c3d-0000-4000-8000-0123456789a/"] {
            assert!(!is_id(s), "{s}");
        }
    }

    #[test]
    fn a_line_being_written_waits_and_a_picture_goes_to_python() {
        let dir = tempfile::tempdir().unwrap();
        let f = dir.path().join("x.log");
        std::fs::write(&f, "{\"v\": 2, \"type\": \"thinking\", \"text\": \"a\", \"_x\": 1, \"at\": 5}\n{\"v\": 2, \"ty").unwrap();
        let (events, next, more) = read(&f, 0).unwrap();
        assert_eq!((events, more), (vec![json!({"type": "thinking", "text": "a", "at": 5.0})], true));
        assert!(starts_a_line(&f, next) && !starts_a_line(&f, next + 1) && !starts_a_line(&f, 9999));
        assert_eq!(read(&f, next).unwrap(), (vec![], next, false));
        assert_eq!(served(r#"{"type": "mx_user", "text": "see /a/B.PNG"}"#), Err(Odd));
    }
}
