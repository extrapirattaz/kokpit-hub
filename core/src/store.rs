//! The people of a server and their conversations: STATE/kokpit.db, with the rules of `kokpit_access.py`. Python makes the
//! file, its tables and the accounts; both programs read and write it at once (SQLite's own locks). What cannot be told
//! here (no file yet, a table of another version, an unknown time zone) is `No::Python`: Python then answers.

use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use jiff::tz::TimeZone;
use jiff::Timestamp;
use rusqlite::{params, Connection, OpenFlags, OptionalExtension, Row};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::auth::hex;

const BUSY: Duration = Duration::from_secs(10);
const SEEN_EVERY: i64 = 60;
const CHATS_SHOWN: i64 = 100;
const KEPT_OPEN: usize = 4;
/// The owner's own conversations (`kokpit_chat.OWNER`).
pub const OWNER: &str = "owner";

#[derive(Debug, PartialEq)]
pub enum No {
    /// A rule said no: the HTTP answer.
    Refused(u16, &'static str, String),
    /// Only Python can tell.
    Python(String),
}
type Res<T> = Result<T, No>;

impl From<rusqlite::Error> for No {
    fn from(e: rusqlite::Error) -> Self {
        Self::Python(e.to_string())
    }
}

impl From<serde_json::Error> for No {
    fn from(e: serde_json::Error) -> Self {
        Self::Python(e.to_string())
    }
}

fn refused<T>(status: u16, code: &'static str, message: impl Into<String>) -> Res<T> {
    Err(No::Refused(status, code, message.into()))
}

pub struct Member {
    pub id: String,
    pub features: Vec<String>,
    pub daily_minutes: i64,
    pub minutes_today: i64,
}

impl Member {
    pub fn check(&self, feature: &str) -> Res<()> {
        if self.features.iter().any(|f| f == feature) {
            return Ok(());
        }
        refused(403, "blocked", format!("The owner did not allow '{feature}'"))
    }
}

/// A message of a conversation, numbered from 1.
#[derive(Clone, Debug, PartialEq)]
pub struct Message {
    pub n: usize,
    pub id: i64,
    pub role: String,
    pub content: String,
    pub created: i64,
    /// Characters, as Python counts them.
    pub size: usize,
}

/// What a model wrote of the older messages, up to the one numbered `upto` in the database.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Notes {
    pub upto: i64,
    pub text: String,
}

type Ident = (u64, u64);
type Stamp = (u64, i64, i64, u64);

pub struct Store {
    db: PathBuf,
    config: PathBuf,
    open: Mutex<Vec<(Ident, Connection)>>,
    zone: Mutex<Option<(Stamp, TimeZone)>>,
}

fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

fn now() -> i64 {
    Timestamp::now().as_second()
}

fn hash(token: &str) -> String {
    hex(&Sha256::digest(token.as_bytes()))
}

/// "": any time. "08:00-21:00", or across midnight "20:00-07:00"; the end minute is outside.
fn in_hours(hours: &str, clock: &str) -> bool {
    match hours.split_once('-') {
        None => hours.is_empty(),
        Some((start, end)) if start < end => (start..end).contains(&clock),
        Some((start, end)) => clock >= start || clock < end,
    }
}

impl Store {
    pub fn new(state: &Path) -> Self {
        Self { db: state.join("kokpit.db"), config: state.join("config.json"), open: Mutex::default(), zone: Mutex::default() }
    }

    /// Runs `f` on a connection to the file there is now: a backup put back is another file.
    fn on<T>(&self, f: impl FnOnce(&Connection) -> Res<T>) -> Res<T> {
        let m = fs::metadata(&self.db).map_err(|e| No::Python(e.to_string()))?;
        let ident = (m.dev(), m.ino());
        let kept = {
            let mut open = lock(&self.open);
            open.retain(|(i, _)| *i == ident);
            open.pop()
        };
        let c = match kept {
            Some((_, c)) => c,
            None => {
                let c = Connection::open_with_flags(&self.db, OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
                c.busy_timeout(BUSY)?;
                c
            }
        };
        let done = f(&c);
        // after an error nobody expected, the next one starts afresh
        if !matches!(done, Err(No::Python(_))) {
            let mut open = lock(&self.open);
            if open.len() < KEPT_OPEN {
                open.push((ident, c));
            }
        }
        done
    }

    /// The time zone of the settings, the one of every day and hour here.
    fn zone(&self) -> Res<TimeZone> {
        let m = match fs::metadata(&self.config) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(TimeZone::UTC), // nothing was ever set
            m => m.map_err(|e| No::Python(e.to_string()))?,
        };
        let stamp = (m.ino(), m.mtime(), m.mtime_nsec(), m.size());
        if let Some((_, z)) = lock(&self.zone).as_ref().filter(|(s, _)| *s == stamp) {
            return Ok(z.clone());
        }
        let cfg: Value = serde_json::from_slice(&fs::read(&self.config).map_err(|e| No::Python(e.to_string()))?)?;
        let name = match cfg.get("timezone") {
            None | Some(Value::Null) => "UTC",
            Some(Value::String(s)) if s.is_empty() => "UTC",
            Some(Value::String(s)) => s,
            Some(_) => return Err(No::Python("timezone".into())),
        };
        let z = if name == "UTC" { TimeZone::UTC } else { TimeZone::get(name).map_err(|e| No::Python(e.to_string()))? };
        *lock(&self.zone) = Some((stamp, z.clone()));
        Ok(z)
    }

    /// Whether this program can follow the rules now: asked before an answer that will need them until its end.
    pub fn usable(&self) -> bool {
        self.zone().is_ok() && self.on(|c| Ok(c.query_row("SELECT COUNT(*) FROM notes", [], |_| Ok(()))?)).is_ok()
    }

    fn today(&self, when: i64) -> Res<(String, String)> {
        let t = Timestamp::from_second(when).map_err(|e| No::Python(e.to_string()))?.to_zoned(self.zone()?);
        Ok((t.strftime("%Y-%m-%d").to_string(), t.strftime("%H:%M").to_string()))
    }

    /// The member behind a device token; refused when unknown, removed or paused.
    pub fn member_of(&self, token: Option<&str>) -> Res<Member> {
        self.member_at(token, now())
    }

    /// Whose device this is, whatever they may do now.
    pub fn owner_of(&self, token: &str) -> Res<Option<String>> {
        self.on(|c| Ok(c.prepare_cached("SELECT member FROM devices WHERE token=?")?.query_row([hash(token)], |r| r.get(0)).optional()?))
    }

    fn member_at(&self, token: Option<&str>, now: i64) -> Res<Member> {
        let Some(token) = token.filter(|t| !t.is_empty()) else { return refused(401, "auth_required", "Pair this device first") };
        let (day, clock) = self.today(now)?;
        self.on(|c| {
            let device = c.prepare_cached("SELECT id, member, seen FROM devices WHERE token=?")?
                .query_row([hash(token)], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, i64>(2)?))).optional()?;
            let Some((device, id, seen)) = device else { return refused(401, "auth_required", "This device is not paired any more") };
            let row = c.prepare_cached("SELECT paused, features, hours, daily_minutes FROM members WHERE id=? AND removed=0")?
                .query_row([&id], |r| Ok((r.get::<_, bool>(0)?, r.get::<_, String>(1)?, r.get::<_, String>(2)?, r.get::<_, i64>(3)?)))
                .optional()?;
            let Some((paused, features, hours, daily_minutes)) = row else { return refused(404, "not_found", "No such member") };
            let all = c.prepare_cached("SELECT value FROM settings WHERE key='paused_all'")?
                .query_row([], |r| r.get::<_, String>(0)).optional()?;
            if paused || all.as_deref() == Some("1") {
                return refused(403, "paused", "The owner paused access");
            }
            if !in_hours(&hours, &clock) {
                return refused(403, "outside_hours", format!("Allowed hours: {hours}"));
            }
            // time of use: each minute with the page open or an answer running counts once
            let minute = now / 60;
            let mut minutes = c.prepare_cached("SELECT COUNT(*) FROM minutes WHERE member=? AND day=?")?;
            let mut minutes_today: i64 = minutes.query_row(params![id, day], |r| r.get(0))?;
            let counted = c.prepare_cached("SELECT 1 FROM minutes WHERE member=? AND day=? AND minute=?")?
                .exists(params![id, day, minute])?;
            if !counted {
                if daily_minutes != 0 && minutes_today >= daily_minutes {
                    return refused(429, "time_limit", "Today's time is used up");
                }
                c.prepare_cached("INSERT OR IGNORE INTO minutes(member, day, minute) VALUES(?,?,?)")?.execute(params![id, day, minute])?;
                minutes_today = minutes.query_row(params![id, day], |r| r.get(0))?;
            }
            if now - seen > SEEN_EVERY {
                c.prepare_cached("UPDATE devices SET seen=? WHERE id=?")?.execute(params![now, device])?;
            }
            Ok(Member { id, features: serde_json::from_str(&features)?, daily_minutes, minutes_today })
        })
    }

    pub fn add_usage(&self, member: &str, tokens: i64) -> Res<()> {
        let (day, _) = self.today(now())?;
        self.on(|c| {
            c.execute("INSERT INTO usage(member, day, tokens) VALUES(?,?,?) \
                       ON CONFLICT(member, day) DO UPDATE SET tokens=tokens+excluded.tokens", params![member, day, tokens.max(0)])?;
            Ok(())
        })
    }

    // ---- conversations: every query is filtered by member
    pub fn chats(&self, member: &str) -> Res<Vec<Value>> {
        self.on(|c| {
            let mut q = c.prepare_cached("SELECT id, mode, adviser, title, updated, project FROM chats WHERE member=? AND hidden=0 \
                                          ORDER BY updated DESC, id LIMIT ?")?;
            let rows = q.query_map(params![member, CHATS_SHOWN], |r| {
                Ok(json!({"id": text(r, 0)?, "mode": text(r, 1)?, "adviser": text(r, 2)?, "title": text(r, 3)?,
                          "updated": r.get::<_, i64>(4)?, "project": text(r, 5)?}))
            })?;
            Ok(rows.collect::<Result<_, _>>()?)
        })
    }

    pub fn chat(&self, member: &str, cid: &str) -> Res<Value> {
        self.on(|c| {
            let head = c.prepare_cached("SELECT id, mode, adviser, title, project FROM chats WHERE id=? AND member=? AND hidden=0")?
                .query_row([cid, member], |r| {
                    Ok(json!({"id": text(r, 0)?, "mode": text(r, 1)?, "adviser": text(r, 2)?, "title": text(r, 3)?, "project": text(r, 4)?}))
                }).optional()?;
            let Some(mut head) = head else { return refused(404, "not_found", "No such conversation") };
            let mut q = c.prepare_cached("SELECT role, content, model, created FROM messages WHERE chat=? ORDER BY id")?;
            let rows = q.query_map([cid], |r| {
                Ok(json!({"role": text(r, 0)?, "content": text(r, 1)?, "model": text(r, 2)?, "created": r.get::<_, i64>(3)?}))
            })?;
            head["messages"] = Value::Array(rows.collect::<Result<_, _>>()?);
            Ok(head)
        })
    }

    /// Out of the member's list; the text stays in the database.
    pub fn hide_chat(&self, member: &str, cid: &str) -> Res<()> {
        self.on(|c| match c.execute("UPDATE chats SET hidden=1 WHERE id=? AND member=?", [cid, member])? {
            0 => refused(404, "not_found", "No such conversation"),
            _ => Ok(()),
        })
    }

    pub fn add_message(&self, cid: &str, role: &str, content: &str, model: &str, title: &str) -> Res<()> {
        self.on(|c| {
            let t = c.unchecked_transaction()?;
            t.execute("INSERT INTO messages(chat, role, content, model, created) VALUES(?,?,?,?,?)", params![cid, role, content, model, now()])?;
            t.execute("UPDATE chats SET updated=?1, title=CASE WHEN title='New conversation' AND ?2!='' THEN ?2 ELSE title END WHERE id=?3",
                      params![now(), title, cid])?;
            Ok(t.commit()?)
        })
    }

    /// Every message of a conversation the caller already checked.
    pub fn thread(&self, cid: &str) -> Res<Vec<Arc<Message>>> {
        self.on(|c| {
            let mut q = c.prepare_cached("SELECT id, role, content, created FROM messages WHERE chat=? ORDER BY id")?;
            let rows = q.query_map([cid], |r| Ok((r.get(0)?, text(r, 1)?, text(r, 2)?, r.get(3)?)))?;
            rows.enumerate().map(|(i, row)| {
                let (id, role, content, created) = row?;
                Ok(Arc::new(Message { n: i + 1, id, role, size: content.chars().count(), content, created }))
            }).collect()
        })
    }

    pub fn notes(&self, cid: &str) -> Res<Option<Notes>> {
        self.on(|c| Ok(c.prepare_cached("SELECT upto, text FROM notes WHERE chat=?")?
            .query_row([cid], |r| Ok(Notes { upto: r.get(0)?, text: text(r, 1)? })).optional()?))
    }

    pub fn save_notes(&self, cid: &str, notes: &Notes, model: &str) -> Res<()> {
        self.on(|c| {
            c.execute("INSERT INTO notes(chat, upto, text, model, created) VALUES(?,?,?,?,?) ON CONFLICT(chat) DO UPDATE SET \
                       upto=excluded.upto, text=excluded.text, model=excluded.model, created=excluded.created",
                      params![cid, notes.upto, notes.text, model, now()])?;
            Ok(())
        })
    }
}

fn text(r: &Row, i: usize) -> rusqlite::Result<String> {
    r.get(i)
}

#[cfg(test)]
mod tests {
    use super::*;

    const TABLES: &str = "
        CREATE TABLE members(id TEXT, name TEXT, paused INTEGER DEFAULT 0, removed INTEGER DEFAULT 0, features TEXT, hours TEXT DEFAULT '',
            daily_minutes INTEGER DEFAULT 0);
        CREATE TABLE devices(id TEXT, member TEXT, token TEXT, seen INTEGER);
        CREATE TABLE usage(member TEXT, day TEXT, tokens INTEGER, PRIMARY KEY(member, day));
        CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE notes(chat TEXT PRIMARY KEY, upto INTEGER, text TEXT, model TEXT, created INTEGER);
        CREATE TABLE minutes(member TEXT, day TEXT, minute INTEGER, PRIMARY KEY(member, day, minute));
        INSERT INTO members(id, name, features) VALUES('m', 'Sam', '[\"chat\"]');";

    fn setup() -> (tempfile::TempDir, Store, Connection) {
        let d = tempfile::tempdir().unwrap();
        fs::write(d.path().join("config.json"), "{}").unwrap();
        let c = Connection::open(d.path().join("kokpit.db")).unwrap();
        c.execute_batch(TABLES).unwrap();
        c.execute("INSERT INTO devices VALUES('d', 'm', ?, 0)", [hash("t")]).unwrap();
        let s = Store::new(d.path());
        (d, s, c)
    }

    fn why(r: Res<Member>) -> &'static str {
        match r {
            Ok(_) => "",
            Err(No::Refused(_, code, _)) => code,
            Err(No::Python(_)) => "python",
        }
    }

    #[test]
    fn hours_run_across_midnight() {
        assert!(in_hours("", "03:00") && in_hours("08:00-21:00", "08:00") && !in_hours("08:00-21:00", "21:00"));
        assert!(in_hours("20:00-07:00", "23:59") && in_hours("20:00-07:00", "06:59") && !in_hours("20:00-07:00", "12:00"));
        assert!(!in_hours("junk", "12:00"));
    }

    #[test]
    fn a_member_is_let_in_by_the_owners_rules_only() {
        let (_d, s, c) = setup();
        let at = 1_800_000_000; // 08:00 UTC
        assert_eq!(why(s.member_at(None, at)), "auth_required");
        assert_eq!(why(s.member_at(Some("other"), at)), "auth_required");
        let m = s.member_at(Some("t"), at).unwrap();
        assert_eq!((m.id.as_str(), m.minutes_today), ("m", 1));
        assert!(m.check("chat").is_ok() && m.check("work").is_err());
        assert_eq!(s.member_at(Some("t"), at + 1).unwrap().minutes_today, 1); // the same minute counts once
        for (rule, code) in [("UPDATE members SET daily_minutes=1", "time_limit"), ("UPDATE members SET hours='09:00-10:00'", "outside_hours"),
                             ("INSERT INTO settings VALUES('paused_all', '1')", "paused"), ("UPDATE members SET removed=1", "not_found"),
                             ("DROP TABLE settings", "not_found"), ("UPDATE members SET removed=0", "python")] {
            c.execute_batch(rule).unwrap();
            assert_eq!(why(s.member_at(Some("t"), at + 60)), code, "{rule}");
        }
        assert_eq!(c.query_row("SELECT COUNT(*) FROM minutes", [], |r| r.get::<_, i64>(0)).unwrap(), 1);
    }

    #[test]
    fn another_file_in_its_place_is_the_one_read() {
        let (d, s, _c) = setup();
        assert!(s.usable() && s.member_of(Some("t")).is_ok());
        let (other, _s, c) = setup();
        c.execute_batch("DELETE FROM devices").unwrap();
        fs::rename(other.path().join("kokpit.db"), d.path().join("kokpit.db")).unwrap();
        assert_eq!(why(s.member_of(Some("t"))), "auth_required");
        fs::remove_file(d.path().join("kokpit.db")).unwrap();
        assert!(!s.usable() && !d.path().join("kokpit.db").exists());
    }

    #[test]
    fn a_zone_that_is_not_known_is_left_to_python() {
        let (d, s, _c) = setup();
        fs::write(d.path().join("config.json"), r#"{"timezone": "Mars/Olympus"}"#).unwrap();
        assert!(!s.usable());
        assert_eq!(why(s.member_of(Some("t"))), "python");
    }
}
