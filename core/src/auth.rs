//! The sign-in cookie, checked as `security.cookie_valid` (Python) does. The files stay the one truth: written by Python
//! (atomic renames), read again here when they change. What cannot be read here is `Unknown`: Python then decides.

use std::collections::HashSet;
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

use hmac::{Hmac, KeyInit, Mac};
use serde_json::Value;
use sha2::{Digest, Sha256};

pub const COOKIE: &str = "mx_session";
const MAX_AGE: f64 = 30.0 * 24.0 * 3600.0;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Auth {
    Yes,
    No,
    Unknown,
}

type Ident = (u64, i64, i64, u64, i64, i64);

#[derive(Default)]
struct Known {
    key: String,
    not_before: f64,
    revoked: HashSet<String>,
    legacy_off: bool,
    password: bool,
    devices: HashSet<String>,
}

type Cached = Option<(Option<Ident>, Option<Ident>, Arc<Known>)>;

pub struct Checker {
    state: PathBuf,
    cache: Mutex<Cached>,
}

pub fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// The public id of a sign-in (`security.session_id`).
pub fn session_id(cookie: &str) -> String {
    hex(&Sha256::digest(cookie.as_bytes())[..16])
}

fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64())
}

fn same(a: &[u8], b: &[u8]) -> bool {
    a.len() == b.len() && a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

/// Python's truth of a JSON value.
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64() != Some(0.0),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

impl Checker {
    pub fn new(state: PathBuf) -> Self {
        Self { state, cache: Mutex::new(None) }
    }

    fn ident(&self, name: &str) -> std::io::Result<Option<Ident>> {
        match fs::metadata(self.state.join(name)) {
            Ok(m) => Ok(Some((m.ino(), m.mtime(), m.mtime_nsec(), m.size(), m.ctime(), m.ctime_nsec()))),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e),
        }
    }

    /// None: only Python can tell (sealed secrets, a damaged or unreadable file, a value of an unexpected kind).
    fn known(&self) -> Option<Arc<Known>> {
        if !matches!(self.ident("secrets.json.cred"), Ok(None)) {
            return None;
        }
        let (secrets, signins) = (self.ident("secrets.json").ok()?, self.ident("signins.json").ok()?);
        let mut cache = self.cache.lock().unwrap_or_else(|e| e.into_inner());
        if let Some((a, b, known)) = cache.as_ref() {
            if (a, b) == (&secrets, &signins) {
                return Some(known.clone());
            }
        }
        // read after the idents: a file replaced meanwhile is read again at the next check
        let known = Arc::new(self.read(secrets.is_some(), signins.is_some())?);
        *cache = Some((secrets, signins, known.clone())); // a failed read is not kept: it may only be a passing one
        Some(known)
    }

    fn json(&self, name: &str) -> Option<Value> {
        serde_json::from_slice(&fs::read(self.state.join(name)).ok()?).ok()
    }

    fn read(&self, secrets: bool, signins: bool) -> Option<Known> {
        if !secrets {
            return Some(Known::default()); // first run: no password yet, nobody is signed in
        }
        let s = self.json("secrets.json")?;
        let s = s.as_object()?;
        let not_before = match s.get("sessions_not_before") {
            v if !truthy(v) => 0.0,
            Some(Value::Number(n)) => n.as_f64().filter(|f| f.is_finite())?,
            _ => return None,
        };
        let revoked = match s.get("revoked_sessions") {
            None | Some(Value::Null) => HashSet::new(),
            Some(Value::Object(o)) => o.keys().cloned().collect(),
            _ => return None,
        };
        let devices = if signins {
            let d = self.json("signins.json")?;
            let list = d.get("devices")?.as_object()?;
            list.iter().filter(|(_, v)| v.is_object()).map(|(k, _)| k.clone()).collect()
        } else {
            HashSet::new()
        };
        Some(Known {
            key: match s.get("cookie_key") {
                Some(Value::String(k)) if !k.is_empty() => k.clone(),
                _ => return None, // made by Python on first use
            },
            not_before,
            revoked,
            legacy_off: truthy(s.get("legacy_sessions_off")),
            password: truthy(s.get("password_hash")),
            devices,
        })
    }

    pub fn check(&self, cookie: Option<&str>) -> Auth {
        let Some(value) = cookie.filter(|c| !c.is_empty()) else { return Auth::No };
        let Some(k) = self.known() else { return Auth::Unknown };
        if k.password && valid(&k, value) { Auth::Yes } else { Auth::No }
    }
}

fn valid(k: &Known, value: &str) -> bool {
    let Some((body, sig)) = value.rsplit_once('.') else { return false };
    let Ok(mut mac) = Hmac::<Sha256>::new_from_slice(k.key.as_bytes()) else { return false };
    mac.update(body.as_bytes());
    // the text is compared, not the bytes it stands for: another spelling of the same signature would have another
    // session id, which no sign-out has revoked
    if !same(sig.as_bytes(), hex(&mac.finalize().into_bytes()).as_bytes()) {
        return false;
    }
    let Some(issued) = body.split('.').next().and_then(|t| t.parse::<u64>().ok()) else { return false };
    let issued = issued as f64;
    if now() - issued >= MAX_AGE || issued < k.not_before || k.revoked.contains(&session_id(value)) {
        return false;
    }
    let parts: Vec<&str> = value.split('.').collect();
    if parts.len() == 4 { k.devices.contains(parts[2]) } else { !k.legacy_off }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn cookie(key: &str, body: &str) -> String {
        let mut m = Hmac::<Sha256>::new_from_slice(key.as_bytes()).unwrap();
        m.update(body.as_bytes());
        format!("{body}.{}", hex(&m.finalize().into_bytes()))
    }

    fn setup(secrets: Value, signins: Option<Value>) -> (tempfile::TempDir, Checker) {
        let d = tempfile::tempdir().unwrap();
        fs::write(d.path().join("secrets.json"), secrets.to_string()).unwrap();
        if let Some(s) = signins {
            fs::write(d.path().join("signins.json"), s.to_string()).unwrap();
        }
        let c = Checker::new(d.path().to_path_buf());
        (d, c)
    }

    #[test]
    fn a_listed_browser_is_signed_in_until_it_is_disconnected() {
        let (d, c) = setup(json!({"password_hash": "x", "cookie_key": "k"}), Some(json!({"devices": {"ab": {}}})));
        let good = cookie("k", &format!("{}.n.ab", now() as u64));
        assert_eq!(c.check(Some(&good)), Auth::Yes);
        assert_eq!(c.check(Some(&good.to_uppercase())), Auth::No);
        assert_eq!(c.check(Some(&cookie("other", &format!("{}.n.ab", now() as u64)))), Auth::No);
        assert_eq!(c.check(Some(&cookie("k", &format!("{}.n.ab", now() as u64 - 31 * 86400)))), Auth::No);
        assert_eq!(c.check(None), Auth::No);
        assert_eq!(c.check(Some("é.é")), Auth::No);
        fs::write(d.path().join("new"), json!({"devices": {}}).to_string()).unwrap();
        fs::rename(d.path().join("new"), d.path().join("signins.json")).unwrap();
        assert_eq!(c.check(Some(&good)), Auth::No);
    }

    #[test]
    fn a_revoked_or_older_cookie_is_refused() {
        let t = now() as u64;
        let old = cookie("k", &format!("{t}.n"));
        let (_d, c) = setup(json!({"password_hash": "x", "cookie_key": "k"}), None);
        assert_eq!(c.check(Some(&old)), Auth::Yes); // from before the list of browsers
        for more in [json!({"revoked_sessions": {session_id(&old): t}}), json!({"sessions_not_before": t + 1}),
                     json!({"legacy_sessions_off": true}), json!({"password_hash": ""})] {
            let mut s = json!({"password_hash": "x", "cookie_key": "k"});
            s.as_object_mut().unwrap().extend(more.as_object().unwrap().clone());
            let (_d, c) = setup(s, None);
            assert_eq!(c.check(Some(&old)), Auth::No, "{more}");
        }
    }

    #[test]
    fn what_cannot_be_read_is_left_to_python() {
        let (d, c) = setup(json!({"password_hash": "x", "cookie_key": "k", "sessions_not_before": "soon"}), None);
        assert_eq!(c.check(Some("1.n.x")), Auth::Unknown);
        fs::write(d.path().join("secrets.json"), "{damaged").unwrap();
        assert_eq!(c.check(Some("1.n.x")), Auth::Unknown);
        fs::write(d.path().join("secrets.json"), json!({"password_hash": "x", "cookie_key": "k"}).to_string()).unwrap();
        assert_eq!(c.check(Some("1.n.x")), Auth::No);
        fs::write(d.path().join("secrets.json.cred"), "sealed").unwrap();
        assert_eq!(c.check(Some("1.n.x")), Auth::Unknown);
    }
}
