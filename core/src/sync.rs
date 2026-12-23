//! A folder of a computer kept the same as a folder of this server, both ways: what to carry which way, and the
//! server's side of it. The same rules and files as `kokpit_sync.py`, which makes the pairs and does all of it where
//! this program does not run (server/tests/test_kokpit_sync.py holds the two to the same answers).
//!
//! STATE/kokpit-sync/<id>.json holds a pair and what both sides looked like after the last exchange; <id>.<gen>.log what
//! was settled since, a line per file. Both programs change them under a lock on STATE/kokpit-sync/.lock.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, ErrorKind, Read, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

pub const TRASH: &str = ".kokpit-corbeille";
const TMP: &str = ".kokpit-tmp";
const SKIP: [&str; 7] = [".git", "node_modules", ".venv", "venv", "__pycache__", "target", TRASH];
const VENV: &str = "pyvenv.cfg";
pub const FILE_MAX: u64 = 32 * 1024 * 1024;
const FILES_MAX: usize = 50_000;

/// [size, time in ms]
type Stat = [u64; 2];
type Files = BTreeMap<String, Stat>;

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
struct Last {
    pc: Stat,
    srv: Stat,
}

#[derive(Serialize, Deserialize)]
struct Pair {
    id: String,
    device: String,
    dir: String,
    folder: String,
    files: BTreeMap<String, Last>,
    at: f64,
    #[serde(default)]
    shared: bool,
    #[serde(default)]
    gen: u64,
}

#[derive(Debug, PartialEq)]
pub struct Refused(pub u16, pub &'static str, pub String);
type Res<T> = Result<T, Refused>;

fn invalid(what: &str) -> Refused {
    Refused(422, "invalid", what.into())
}

fn io(rel: &str, e: &std::io::Error) -> Refused {
    Refused(409, "io", format!("{rel}: {e}"))
}

fn no_pair() -> Refused {
    Refused(404, "not_found", "No such synced folder".into())
}

fn changed() -> Refused {
    Refused(409, "changed", "The file changed on the server meanwhile".into())
}

/// A path both sides can hold: plain names between '/', none Windows refuses (it drops a final dot or space).
fn ok(rel: &str) -> bool {
    let bad = |p: &str| p.is_empty() || p.ends_with(['.', ' ']) || p.chars().any(|c| c < ' ' || "\\:*?\"<>|".contains(c));
    rel.chars().count() <= 1024 && !rel.split('/').any(bad)
}

fn name_ok(rel: &str) -> Res<&str> {
    if ok(rel) { Ok(rel) } else { Err(Refused(422, "bad_path", format!("Invalid path: {}", rel.chars().take(200).collect::<String>()))) }
}

fn skipped(rel: &str) -> bool {
    rel.rsplit_once('/').is_some_and(|(dirs, _)| dirs.split('/').any(|p| SKIP.contains(&p)))
}

/// The folder ("a/b/") a Python environment's own file is in: it only works on the machine that made it.
fn environment(rel: &str) -> Option<&str> {
    rel.strip_suffix(VENV).filter(|dir| dir.ends_with('/') && dir.len() > 1)
}

/// True when `rel` is one of `out` or in a folder ("a/b/") of it.
fn within(rel: &str, out: &BTreeSet<String>) -> bool {
    !out.is_empty() && (out.contains(rel) || rel.match_indices('/').any(|(i, _)| out.contains(&rel[..=i])))
}

fn ms(m: &fs::Metadata) -> u64 {
    // floor, as Python's // on the nanoseconds; a time before 1970 is no time
    u64::try_from(m.mtime()).map_or(0, |s| s * 1000 + m.mtime_nsec() as u64 / 1_000_000)
}

fn stat(p: &Path) -> Res<Option<Stat>> {
    match fs::symlink_metadata(p) {
        Ok(m) if m.is_file() => Ok(Some([m.len(), ms(&m)])),
        Ok(_) => Err(Refused(409, "not_a_file", format!("Not a file: {}", p.file_name().unwrap_or_default().to_string_lossy()))),
        Err(e) if matches!(e.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => Ok(None),
        Err(e) => Err(io("stat", &e)),
    }
}

#[derive(Default)]
struct Scan {
    files: Files,
    environments: BTreeSet<String>,
    /// What this account could not read: neither there nor removed, so left as it was.
    unread: BTreeSet<String>,
}

fn scan(folder: &Path) -> Scan {
    let mut out = Scan::default();
    let mut todo = vec![(folder.to_path_buf(), String::new())];
    while let Some((at, rel)) = todo.pop() {
        let read = fs::read_dir(&at).and_then(Iterator::collect::<std::io::Result<Vec<_>>>);
        let entries = match read {
            Ok(e) => e,
            Err(e) if e.kind() == ErrorKind::NotFound && !rel.is_empty() => continue, // removed meanwhile
            Err(_) => {
                out.unread.insert(rel);
                continue;
            }
        };
        if !rel.is_empty() && entries.iter().any(|e| e.file_name() == VENV) {
            out.environments.insert(rel);
            continue;
        }
        for e in entries {
            let raw = e.file_name();
            let Some(name) = raw.to_str() else { continue };
            let path = format!("{rel}{name}");
            match e.file_type() {
                Ok(t) if t.is_dir() => {
                    if !SKIP.contains(&name) {
                        todo.push((e.path(), path + "/"));
                    }
                }
                Ok(t) if t.is_file() && !name.ends_with(TMP) && ok(&path) => match e.metadata() {
                    Ok(m) => {
                        out.files.insert(path, [m.len(), ms(&m)]);
                    }
                    Err(e) if e.kind() == ErrorKind::NotFound => {}
                    Err(_) => {
                        out.unread.insert(path);
                    }
                },
                _ => {} // a link is not followed
            }
        }
    }
    out
}

/// Where the server's version of a file both sides changed is kept on the computer: next to it.
fn beside(rel: &str, stamp: &str) -> String {
    let (folder, name) = rel.rsplit_once('/').map_or(("", rel), |(f, n)| (f, n));
    let name = match name.rsplit_once('.') {
        Some((stem, ext)) if !stem.is_empty() => format!("{stem} (serveur {stamp}).{ext}"),
        _ => format!("{name} (serveur {stamp})"),
    };
    if folder.is_empty() { name } else { format!("{folder}/{name}") }
}

/// What to carry between the computer (`pc`) and the server (`srv`), given how they looked after the last exchange;
/// `last` is left with what needs no carrying already settled.
fn plan(pc: &Files, srv: &Files, last: &mut BTreeMap<String, Last>, stamp: &str) -> Vec<Value> {
    let mut acts = Vec::new();
    let all: BTreeSet<String> = pc.keys().chain(srv.keys()).chain(last.keys()).cloned().collect();
    for rel in all {
        let (p, s, was) = (pc.get(&rel).copied(), srv.get(&rel).copied(), last.get(&rel).copied());
        let act = |op: &str, more: Option<(&str, String)>| {
            let mut a = json!({"path": rel, "pc": p, "srv": s, "op": op});
            if let Some((k, v)) = more {
                a[k] = v.into();
            }
            a
        };
        if p.map_or(0, |x| x[0]).max(s.map_or(0, |x| x[0])) > FILE_MAX {
            acts.push(act("big", None));
            continue;
        }
        let (new_p, new_s) = (p != was.map(|w| w.pc), s != was.map(|w| w.srv));
        let trash = || Some(("to", format!("{TRASH}/{stamp}/{rel}")));
        match (p, s) {
            _ if !new_p && !new_s => {}
            (None, None) => {
                last.remove(&rel);
            }
            // shortcut: both new with one size: taken as one file (no hash)
            (Some(p), Some(s)) if was.is_none() && p[0] == s[0] => {
                last.insert(rel, Last { pc: p, srv: s });
            }
            (Some(_), _) if !new_s => acts.push(act("up", None)),
            (None, _) if !new_s => acts.push(act("trash-srv", trash())),
            (_, Some(_)) if !new_p => acts.push(act("down", None)),
            (_, None) if !new_p => acts.push(act("trash-pc", trash())),
            (Some(_), None) => acts.push(act("up", None)), // both changed, the server dropped it: the computer's edit stays
            (None, Some(_)) => acts.push(act("down", None)),
            (Some(_), Some(_)) => acts.push(act("conflict", Some(("as", beside(&rel, stamp))))),
        }
    }
    acts
}

/// A pair's folder and log, as of a version of its file.
#[derive(Clone)]
struct Place {
    ident: (u64, i64, i64, u64),
    folder: PathBuf,
    gen: u64,
}

pub struct Folders {
    dir: PathBuf,
    places: Mutex<HashMap<String, Place>>,
    temps: AtomicU64,
}

fn ident(m: &fs::Metadata) -> (u64, i64, i64, u64) {
    (m.ino(), m.mtime(), m.mtime_nsec(), m.size())
}

impl Folders {
    pub fn new(state: &Path) -> Self {
        Self { dir: state.join("kokpit-sync"), places: Mutex::default(), temps: AtomicU64::new(0) }
    }

    /// Held until dropped; Python takes the same one.
    fn lock(&self) -> Res<File> {
        let open = || OpenOptions::new().create(true).append(true).mode(0o600).open(self.dir.join(".lock"));
        let f = open().map_err(|e| if e.kind() == ErrorKind::NotFound { no_pair() } else { io("lock", &e) })?;
        f.lock().map_err(|e| io("lock", &e))?;
        Ok(f)
    }

    fn json(&self, pid: &str) -> PathBuf {
        self.dir.join(format!("{pid}.json"))
    }

    fn log(&self, pid: &str, gen: u64) -> PathBuf {
        self.dir.join(format!("{pid}.{gen}.log"))
    }

    /// The pair with what was settled since it was written, and whether there was any.
    fn load(&self, pid: &str) -> Res<(Pair, bool)> {
        let raw = fs::read(self.json(pid)).map_err(|e| if e.kind() == ErrorKind::NotFound { no_pair() } else { io("pair", &e) })?;
        let mut pair: Pair = serde_json::from_slice(&raw).map_err(|e| Refused(500, "damaged", format!("Synced folder {pid}: {e}")))?;
        let Ok(log) = File::open(self.log(pid, pair.gen)) else { return Ok((pair, false)) };
        for line in BufReader::new(log).lines() {
            // a line cut by a power loss: what it settled is compared again
            let Some((rel, now)) = line.ok().and_then(|l| serde_json::from_str::<(String, Option<Last>)>(&l).ok()) else { break };
            match now {
                Some(l) => pair.files.insert(rel, l),
                None => pair.files.remove(&rel),
            };
        }
        Ok((pair, true))
    }

    fn save(&self, pair: &mut Pair) -> Res<()> {
        let old = self.log(&pair.id, pair.gen);
        pair.gen += 1;
        let tmp = self.dir.join(format!("{}.tmp", pair.id));
        let write = || -> std::io::Result<()> {
            let mut f = File::create(&tmp)?;
            f.write_all(&serde_json::to_vec(&pair)?)?;
            f.sync_data()?;
            fs::rename(&tmp, self.json(&pair.id))
        };
        write().map_err(|e| io("pair", &e))?;
        let _ = fs::remove_file(old); // of the version before: never read again
        Ok(())
    }

    fn place(&self, pid: &str) -> Res<Place> {
        let now = fs::metadata(self.json(pid)).map(|m| ident(&m)).map_err(|_| no_pair())?;
        let lock = || self.places.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(p) = lock().get(pid).filter(|p| p.ident == now) {
            return Ok(p.clone());
        }
        let (pair, _) = self.load(pid)?;
        let p = Place { ident: now, folder: pair.folder.into(), gen: pair.gen };
        lock().insert(pid.into(), p.clone());
        Ok(p)
    }

    /// One file settled (or forgotten): a line at the end of the log, whatever the number of files.
    fn record(&self, pid: &str, gen: u64, rel: &str, now: Option<Last>) -> Res<()> {
        let line = format!("{}\n", json!([rel, now]));
        let write = || OpenOptions::new().create(true).append(true).open(self.log(pid, gen))?.write_all(line.as_bytes());
        write().map_err(|e| io("pair", &e))
    }

    /// `rel` in the pair's folder; refused when a link leads out of it.
    fn inside(folder: &Path, rel: &str) -> Res<PathBuf> {
        let folder = fs::canonicalize(folder).map_err(|e| io("folder", &e))?;
        let mut real = folder.clone();
        for part in name_ok(rel)?.split('/') {
            real.push(part);
            match fs::symlink_metadata(&real) {
                Ok(m) if m.is_symlink() => {
                    real = fs::canonicalize(&real).ok().filter(|r| r.starts_with(&folder) && *r != folder)
                        .ok_or_else(|| Refused(403, "forbidden", "Outside the synced folder".into()))?;
                }
                Ok(_) => {}
                Err(_) => break, // the rest is not there yet
            }
        }
        Ok(folder.join(rel))
    }

    /// An exchange begins: the computer's files in, what to carry out.
    fn check(&self, pid: &str, body: &Value, stamp: &str) -> Res<Value> {
        let files = body["files"].as_object().filter(|f| f.len() <= FILES_MAX).ok_or_else(|| invalid("At most 50000 files"))?;
        let mut pc = Files::new();
        for (rel, v) in files.iter().filter(|(rel, _)| ok(rel) && !skipped(rel)) {
            pc.insert(rel.clone(), stat_in(v)?);
        }
        let mut unread: BTreeSet<String> = strings(&body["unread"]);
        let _held = self.lock()?;
        let (mut pair, logged) = self.load(pid)?;
        let folder = PathBuf::from(&pair.folder);
        if !folder.is_dir() {
            if !pair.files.is_empty() {
                // a disk not mounted, a folder renamed: never read as "everything was removed"
                return Err(Refused(409, "folder_missing", format!("{} is not there any more: nothing was changed", pair.folder)));
            }
            fs::create_dir_all(&folder).map_err(|e| io(&pair.folder, &e))?;
        }
        let mut srv = scan(&folder);
        if srv.unread.contains("") {
            return Err(Refused(409, "io", format!("{} cannot be read", pair.folder)));
        }
        // an environment is left out on both sides, wherever it was found: not listed must never read as removed
        let mut out = std::mem::take(&mut srv.environments);
        out.extend(pc.keys().chain(pair.files.keys()).filter_map(|r| environment(r)).map(str::to_owned));
        unread.append(&mut srv.unread);
        let before = pair.files.len();
        let was = pair.files.clone();
        pair.files.retain(|r, _| !within(r, &out));
        let aside: Vec<(String, Last)> = pair.files.iter().filter(|(r, _)| within(r, &unread)).map(|(r, l)| (r.clone(), *l)).collect();
        pair.files.retain(|r, _| !within(r, &unread));
        for side in [&mut pc, &mut srv.files] {
            side.retain(|r, _| !within(r, &out) && !within(r, &unread));
        }
        let actions = plan(&pc, &srv.files, &mut pair.files, stamp);
        pair.files.extend(aside);
        let first = pair.at == 0.0;
        pair.at = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64());
        if logged || first || before != pair.files.len() || was != pair.files {
            self.save(&mut pair)?;
        } else {
            // nothing new: the time of the file says when, without writing it all again
            let touch = || File::options().append(true).open(self.json(pid))?.set_modified(SystemTime::now());
            touch().map_err(|e| io("pair", &e))?;
        }
        Ok(json!({"id": pair.id, "dir": pair.dir, "folder": pair.folder, "skip": SKIP, "files": pair.files.len(),
                  "at": pair.at, "shared": pair.shared, "actions": actions}))
    }

    fn read(&self, pid: &str, rel: &str) -> Res<Value> {
        let p = Self::inside(&self.place(pid)?.folder, rel)?;
        let s = stat(&p)?.ok_or_else(|| Refused(404, "not_found", "No such file on the server".into()))?;
        if s[0] > FILE_MAX {
            return Err(too_large());
        }
        let mut raw = Vec::with_capacity(s[0] as usize);
        File::open(&p).and_then(|f| f.take(FILE_MAX + 1).read_to_end(&mut raw)).map_err(|e| io(rel, &e))?;
        if stat(&p)? != Some(s) || raw.len() as u64 != s[0] {
            return Err(changed()); // written while it was read: half of it is never sent
        }
        Ok(json!({"data": STANDARD.encode(raw), "srv": s}))
    }

    /// The computer's file onto the server, if the server's is still the one it knows (`srv`).
    fn write(&self, pid: &str, body: &FileIn) -> Res<Value> {
        let (pc, expect) = (stat_in(&body.pc)?, stat_or_none(&body.srv)?);
        let raw = STANDARD.decode(body.data.as_bytes()).map_err(|_| invalid("The file must be base64"))?;
        if raw.len() as u64 > FILE_MAX {
            return Err(too_large());
        }
        let rel = body.path.as_ref();
        let p = Self::inside(&self.place(pid)?.folder, rel)?;
        if stat(&p)? != expect {
            return Err(changed());
        }
        let parent = p.parent().ok_or_else(changed)?;
        fs::create_dir_all(parent).map_err(|e| io(rel, &e))?;
        let tmp = parent.join(format!(".{}-{}{TMP}", std::process::id(), self.temps.fetch_add(1, Ordering::Relaxed)));
        let put = || -> Res<Value> {
            let mut f = OpenOptions::new().write(true).create_new(true).open(&tmp).map_err(|e| io(rel, &e))?;
            f.write_all(&raw).map_err(|e| io(rel, &e))?;
            if let Ok(old) = fs::metadata(&p) {
                let _ = f.set_permissions(old.permissions()); // a script stays one
            }
            f.sync_data().map_err(|e| io(rel, &e))?; // whole on the disk before it has the name: a power loss leaves the old one
            let now = f.metadata().map(|m| [m.len(), ms(&m)]).map_err(|e| io(rel, &e))?;
            let _held = self.lock()?;
            let gen = self.place(pid)?.gen;
            if stat(&p)? != expect {
                return Err(changed());
            }
            fs::rename(&tmp, &p).map_err(|e| io(rel, &e))?;
            self.record(pid, gen, rel, Some(Last { pc, srv: now }))?;
            Ok(json!({ "srv": now }))
        };
        put().inspect_err(|_| {
            let _ = fs::remove_file(&tmp);
        })
    }

    /// The computer took the server's file, or both sides dropped it (both null).
    fn settle(&self, pid: &str, body: &Value) -> Res<Value> {
        let rel = name_ok(text(body, "path")?)?;
        let now = stat_or_none(&body["pc"])?.zip(stat_or_none(&body["srv"])?);
        let _held = self.lock()?;
        let gen = self.place(pid)?.gen;
        self.record(pid, gen, rel, now.map(|(pc, srv)| Last { pc, srv }))?;
        Ok(json!({"ok": true}))
    }

    /// The computer dropped a file: the server's copy, if still the one it knows, goes to the pair's trash folder.
    fn trash(&self, pid: &str, body: &Value) -> Res<Value> {
        let (rel, to, expect) = (text(body, "path")?, text(body, "to")?, stat_in(&body["srv"])?);
        if to.split_once('/').is_none_or(|(top, _)| top != TRASH) {
            return Err(Refused(422, "bad_path", "Only to the trash folder".into()));
        }
        let _held = self.lock()?;
        let place = self.place(pid)?;
        let (p, dest) = (Self::inside(&place.folder, rel)?, Self::inside(&place.folder, to)?);
        if stat(&p)? != Some(expect) || fs::symlink_metadata(&dest).is_ok() {
            return Err(changed()); // or a trash of the same second: the next exchange takes another name
        }
        let moved = fs::create_dir_all(dest.parent().unwrap_or(&dest)).and_then(|()| fs::rename(&p, &dest));
        moved.map_err(|e| io(rel, &e))?;
        self.record(pid, place.gen, rel, None)?;
        Ok(json!({"ok": true}))
    }

    /// One request. Reads and writes files: not on an async thread.
    pub fn answer(&self, ask: &Ask, query: &str, body: &[u8], stamp: &str) -> Res<Value> {
        let parsed = || serde_json::from_slice::<Value>(body).map_err(|e| invalid(&e.to_string()));
        match ask.op {
            Op::Plan => self.check(&ask.pid, &parsed()?, stamp),
            Op::Read => self.read(&ask.pid, &query_path(query).ok_or_else(|| invalid("path"))?),
            Op::Write => self.write(&ask.pid, &serde_json::from_slice(body).map_err(|e| invalid(&e.to_string()))?),
            Op::Done => self.settle(&ask.pid, &parsed()?),
            Op::Trash => self.trash(&ask.pid, &parsed()?),
        }
    }
}

fn too_large() -> Refused {
    Refused(413, "too_large", "File too large to sync".into())
}

#[derive(Deserialize)]
struct FileIn<'a> {
    #[serde(borrow)]
    path: std::borrow::Cow<'a, str>,
    #[serde(borrow)]
    data: std::borrow::Cow<'a, str>,
    #[serde(default)]
    pc: Value,
    #[serde(default)]
    srv: Value,
}

fn stat_in(v: &Value) -> Res<Stat> {
    Stat::deserialize(v).map_err(|_| invalid("A size and a time are needed"))
}

fn stat_or_none(v: &Value) -> Res<Option<Stat>> {
    if v.is_null() { Ok(None) } else { stat_in(v).map(Some) }
}

fn text<'a>(v: &'a Value, key: &str) -> Res<&'a str> {
    v[key].as_str().ok_or_else(|| invalid(key))
}

fn strings(v: &Value) -> BTreeSet<String> {
    v.as_array().into_iter().flatten().filter_map(|x| x.as_str().map(str::to_owned)).filter(|s| !s.is_empty()).collect()
}

fn query_path(query: &str) -> Option<String> {
    let raw = query.split('&').find_map(|q| q.strip_prefix("path="))?;
    crate::page::decode(&raw.replace('+', " "))
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Op {
    Plan,
    Read,
    Write,
    Done,
    Trash,
}

#[derive(Debug, PartialEq)]
pub struct Ask {
    pub pid: String,
    pub op: Op,
}

impl Ask {
    /// None: not a request of an exchange (the pairs themselves are Python's).
    pub fn of(method: &str, path: &str) -> Option<Self> {
        let (pid, what) = path.strip_prefix("/api/kokpit/sync/")?.split_once('/')?;
        let op = match (method, what) {
            ("POST", "plan") => Op::Plan,
            ("GET", "file") => Op::Read,
            ("PUT", "file") => Op::Write,
            ("POST", "done") => Op::Done,
            ("POST", "trash") => Op::Trash,
            _ => return None,
        };
        let hex = pid.len() == 16 && pid.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
        hex.then(|| Self { pid: pid.into(), op })
    }

    /// The largest body taken, as bodylimit.py.
    pub fn most(&self) -> usize {
        match self.op {
            Op::Plan => 8 * 1024 * 1024,
            Op::Write => 48 * 1024 * 1024,
            _ => 64 * 1024,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const PID: &str = "0123456789abcdef";

    struct T(tempfile::TempDir, Folders);

    impl T {
        fn new() -> Self {
            let d = tempfile::tempdir().unwrap();
            fs::create_dir_all(d.path().join("kokpit-sync")).unwrap();
            fs::create_dir_all(d.path().join("f")).unwrap();
            let pair = json!({"id": PID, "device": "pc", "dir": "C:/x", "folder": d.path().join("f"), "files": {}, "at": 0, "shared": false});
            fs::write(d.path().join(format!("kokpit-sync/{PID}.json")), pair.to_string()).unwrap();
            let s = Folders::new(d.path());
            Self(d, s)
        }

        fn ask(&self, op: Op, body: Value) -> Res<Value> {
            self.1.answer(&Ask { pid: PID.into(), op }, "", body.to_string().as_bytes(), "S")
        }

        fn ops(&self, files: Value, unread: Value) -> Vec<String> {
            let r = self.ask(Op::Plan, json!({"files": files, "unread": unread})).unwrap();
            r["actions"].as_array().unwrap().iter().map(|a| format!("{} {}", a["op"].as_str().unwrap(), a["path"].as_str().unwrap())).collect()
        }

        fn up(&self, rel: &str, data: &str, pc: Stat, srv: Value) -> Res<Value> {
            self.ask(Op::Write, json!({"path": rel, "data": STANDARD.encode(data), "pc": pc, "srv": srv}))
        }
    }

    #[test]
    fn what_was_carried_is_settled_and_survives_a_restart() {
        let t = T::new();
        assert_eq!(t.ops(json!({"a.txt": [3, 1], "d/b.txt": [3, 1]}), json!([])), ["up a.txt", "up d/b.txt"]);
        t.up("a.txt", "one", [3, 1], Value::Null).unwrap();
        t.up("d/b.txt", "two", [3, 1], Value::Null).unwrap();
        let again = Folders::new(t.0.path());
        let (pair, logged) = again.load(PID).unwrap();
        assert!(logged && pair.files.len() == 2);
        assert!(t.ops(json!({"a.txt": [3, 1], "d/b.txt": [3, 1]}), json!([])).is_empty());
        assert!(!t.1.load(PID).unwrap().1, "the log goes into the pair");
        assert_eq!(fs::read_dir(t.0.path().join("kokpit-sync")).unwrap().filter(|e| e.as_ref().unwrap().file_name().to_string_lossy().ends_with(".log")).count(), 0);
    }

    #[test]
    fn an_exchange_with_nothing_new_writes_nothing_but_the_time() {
        let t = T::new();
        t.ops(json!({}), json!([]));
        let f = t.0.path().join(format!("kokpit-sync/{PID}.json"));
        let (raw, ino) = (fs::read(&f).unwrap(), fs::metadata(&f).unwrap().ino());
        t.ops(json!({}), json!([]));
        assert_eq!((raw, ino), (fs::read(&f).unwrap(), fs::metadata(&f).unwrap().ino()));
    }

    #[test]
    fn a_cut_line_of_the_log_only_costs_a_comparison() {
        let t = T::new();
        t.ops(json!({"a.txt": [3, 1]}), json!([]));
        t.up("a.txt", "one", [3, 1], Value::Null).unwrap();
        let gen = t.1.load(PID).unwrap().0.gen;
        OpenOptions::new().append(true).open(t.1.log(PID, gen)).unwrap().write_all(b"[\"b.txt\", {\"pc\": [1").unwrap();
        assert_eq!(t.1.load(PID).unwrap().0.files.len(), 1);
        assert!(t.ops(json!({"a.txt": [3, 1]}), json!([])).is_empty());
    }

    #[test]
    fn a_folder_that_cannot_be_read_is_never_taken_for_removed() {
        let t = T::new();
        let files = json!({"a.txt": [3, 1], "d/b.txt": [3, 1], "e.txt": [3, 1]});
        t.ops(files.clone(), json!([]));
        for f in ["a.txt", "d/b.txt", "e.txt"] {
            t.up(f, "one", [3, 1], Value::Null).unwrap();
        }
        assert_eq!(t.ops(json!({"a.txt": [3, 1]}), json!(["d/", "e.txt"])), Vec::<String>::new());
        assert_eq!(t.ops(json!({"a.txt": [3, 1]}), json!([])), ["trash-srv d/b.txt", "trash-srv e.txt"]); // still known: truly removed now
        let gone = t.0.path().join("f");
        fs::rename(&gone, t.0.path().join("g")).unwrap();
        assert_eq!(t.ask(Op::Plan, json!({"files": files})).unwrap_err().1, "folder_missing");
        assert!(!gone.exists());
    }

    #[test]
    fn a_file_is_replaced_only_if_it_is_the_one_known_and_keeps_its_mode() {
        use std::os::unix::fs::PermissionsExt;
        let t = T::new();
        let got = t.up("run.sh", "one", [3, 1], Value::Null).unwrap();
        assert_eq!(t.up("run.sh", "two", [3, 2], Value::Null).unwrap_err().1, "changed");
        let f = t.0.path().join("f/run.sh");
        fs::set_permissions(&f, fs::Permissions::from_mode(0o755)).unwrap();
        t.up("run.sh", "two", [3, 2], got["srv"].clone()).unwrap();
        assert_eq!((fs::read_to_string(&f).unwrap().as_str(), fs::metadata(&f).unwrap().mode() & 0o777), ("two", 0o755));
        assert_eq!(fs::read_dir(t.0.path().join("f")).unwrap().count(), 1, "nothing left beside it");
    }

    #[test]
    fn no_path_nor_link_leads_out() {
        let t = T::new();
        fs::write(t.0.path().join("secret"), "x").unwrap();
        for (link, to) in [("out", t.0.path().to_path_buf()), ("dangling", t.0.path().join("nowhere")), ("up", "..".into())] {
            std::os::unix::fs::symlink(to, t.0.path().join("f").join(link)).unwrap();
        }
        for bad in ["../secret", "/etc/passwd", "a/../../x", "a\\b", "c:x", "a.", "", "a//b"] {
            assert_eq!(t.up(bad, "x", [1, 1], Value::Null).unwrap_err().1, "bad_path", "{bad}");
        }
        for bad in ["out/secret", "dangling/x", "up/secret"] {
            assert_eq!(t.up(bad, "x", [1, 1], Value::Null).unwrap_err().1, "forbidden", "{bad}");
            let q = format!("path={}", bad.replace('/', "%2F"));
            assert_eq!(t.1.answer(&Ask { pid: PID.into(), op: Op::Read }, &q, b"", "S").unwrap_err().1, "forbidden");
        }
        assert_eq!(t.ask(Op::Trash, json!({"path": "a", "to": "elsewhere/a", "srv": [1, 1]})).unwrap_err().1, "bad_path");
    }

    #[test]
    fn only_the_requests_of_an_exchange_are_taken() {
        assert_eq!(Ask::of("PUT", &format!("/api/kokpit/sync/{PID}/file")), Some(Ask { pid: PID.into(), op: Op::Write }));
        for (m, p) in [("DELETE", PID.to_string()), ("GET", "shared".into()), ("GET", format!("{PID}/plan")), ("POST", "../x/plan".into()), ("POST", "0123/plan".into())] {
            assert_eq!(Ask::of(m, &format!("/api/kokpit/sync/{p}")), None, "{m} {p}");
        }
    }
}
