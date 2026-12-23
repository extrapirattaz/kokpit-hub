//! The page itself (web/dist): the same answers as `app._mount_spa`, without Python, so it opens even while Python
//! starts again.

use std::collections::HashMap;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, Weak};
use std::time::SystemTime;

use base64::Engine;
use bytes::Bytes;
use hyper::header::{self, HeaderMap, HeaderValue};
use hyper::{Response, StatusCode};
use sha2::{Digest, Sha256};

use crate::front::{error, full, Body};

pub const SPA_CSP: &str = "frame-ancestors 'self'; object-src 'none'; base-uri 'self'";
const FOREVER: &str = "public, max-age=31536000, immutable";
const KEPT_MOST: usize = 16 * 1024 * 1024;
const GZIP_LEAST: usize = 1024;

type Key = (PathBuf, SystemTime, u64);

#[derive(Default)]
pub struct Pages {
    kept: Mutex<HashMap<Key, Bytes>>, // gzipped bodies: a phone on plain HTTP does not take Brotli
    /// Files being sent: visitors who take the same one share it, however slowly they read.
    sent: Mutex<HashMap<Key, Weak<[u8]>>>,
}

/// %XX decoded; None when it is not text a file name can hold.
pub fn decode(path: &str) -> Option<String> {
    let mut out = Vec::with_capacity(path.len());
    let mut it = path.bytes();
    while let Some(b) = it.next() {
        out.push(if b == b'%' {
            let pair = [it.next()?, it.next()?];
            u8::from_str_radix(std::str::from_utf8(&pair).ok().filter(|p| !p.starts_with('+'))?, 16).ok()?
        } else {
            b
        });
    }
    String::from_utf8(out).ok().filter(|s| !s.contains('\0'))
}

pub fn accepts(headers: &HeaderMap, coding: &str) -> bool {
    headers.get_all(header::ACCEPT_ENCODING).iter().filter_map(|v| v.to_str().ok()).flat_map(|v| v.split(',')).any(|part| {
        let (name, q) = part.trim().split_once(';').unwrap_or((part.trim(), ""));
        let refused = q.trim().strip_prefix("q=").and_then(|q| q.trim().parse::<f32>().ok()) == Some(0.0);
        name.trim().eq_ignore_ascii_case(coding) && !refused
    })
}

pub fn gzip(body: &[u8]) -> Option<Bytes> {
    let mut z = flate2::write::GzEncoder::new(Vec::with_capacity(body.len() / 4), flate2::Compression::new(5));
    z.write_all(body).ok()?;
    z.finish().ok().map(Bytes::from)
}

fn mime(path: &Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()).unwrap_or("") {
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "html" => "text/html; charset=utf-8",
        "txt" | "md" => "text/plain; charset=utf-8",
        "json" | "map" => "application/json",
        "webmanifest" => "application/manifest+json",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "webp" => "image/webp",
        "gif" => "image/gif",
        "ico" => "image/vnd.microsoft.icon",
        "woff2" => "font/woff2",
        "woff" => "font/woff",
        "wasm" => "application/wasm",
        "mp3" => "audio/mpeg",
        "wav" => "audio/x-wav",
        _ => "application/octet-stream",
    }
}

/// Scripts only from this server, plus the page's own inline ones, by hash (`app._app_csp`).
fn csp(html: &str) -> String {
    let mut hashes = String::new();
    let mut rest = html;
    while let Some(at) = rest.find("<script") {
        let tag = &rest[at..];
        let Some(end) = tag.find('>') else { break };
        let Some(close) = tag[end..].find("</script>") else { break };
        if !tag[..end].contains("src=") {
            let sum = Sha256::digest(&tag.as_bytes()[end + 1..end + close]);
            hashes += &format!(" 'sha256-{}'", base64::engine::general_purpose::STANDARD.encode(sum));
        }
        rest = &tag[end + close..];
    }
    format!("{SPA_CSP}; script-src 'self'{hashes}")
}

fn cache_of(path: &str) -> &'static str {
    match path {
        "sw.js" | "manifest.webmanifest" | "offline.html" => "no-cache", // a stale one would pin a browser to an old build
        p if p.starts_with("assets/") => FOREVER,
        p if p.starts_with("icons/") => "public, max-age=604800",
        _ => "public, max-age=3600",
    }
}

/// `path` inside `dist`, links followed; None: no such file, or not to be served.
fn find(dist: &Path, path: &str) -> Option<PathBuf> {
    if path.is_empty() || path == "index.html" || path.split('/').any(|p| p.starts_with('.')) {
        return None; // dot files, and `..`
    }
    let f = dist.join(path).canonicalize().ok()?;
    (f.is_file() && f.starts_with(dist.canonicalize().ok()?)).then_some(f)
}

impl Pages {
    /// `path`: decoded, without its first slash. Reads files: not on an async thread.
    pub fn answer(self: Arc<Self>, dist: &Path, path: &str, headers: &HeaderMap) -> Response<Body> {
        let found = find(dist, path);
        if found.is_none() && path.starts_with("assets/") {
            // a tab of an older build: the page in place of a script would be kept under the script's name
            return error(StatusCode::NOT_FOUND, "not_found", path);
        }
        let app = found.is_none();
        let file = found.unwrap_or_else(|| dist.join("index.html"));
        let Ok(meta) = std::fs::metadata(&file) else {
            return error(StatusCode::SERVICE_UNAVAILABLE, "no_ui", "web/dist is missing - build the UI");
        };
        let key = (file.clone(), meta.modified().unwrap_or(SystemTime::UNIX_EPOCH), meta.len());
        let mut out = Response::new(full(Bytes::new()));
        let h = out.headers_mut();
        h.insert(header::CONTENT_TYPE, HeaderValue::from_static(mime(&file)));
        h.insert(header::VARY, HeaderValue::from_static("Accept-Encoding"));
        h.insert(header::CACHE_CONTROL, HeaderValue::from_static(if app { "no-store" } else { cache_of(path) }));
        let twin = PathBuf::from(format!("{}.br", file.display()));
        let br = !app && accepts(headers, "br") && twin.is_file();
        let gz = !br && accepts(headers, "gzip") && compressible(&file) && meta.len() as usize >= GZIP_LEAST;
        if !app {
            let since = key.1.duration_since(SystemTime::UNIX_EPOCH).map_or(0, |d| d.as_nanos());
            let tag = format!("\"{since:x}-{:x}{}\"", key.2, if br { "-br" } else if gz { "-gz" } else { "" });
            if let Ok(v) = HeaderValue::from_str(&tag) {
                h.insert(header::ETAG, v);
            }
            if headers.get(header::IF_NONE_MATCH).and_then(|v| v.to_str().ok()) == Some(tag.as_str()) {
                *out.status_mut() = StatusCode::NOT_MODIFIED;
                return out;
            }
        }
        let Ok(raw) = self.shared(if br { &twin } else { &file }) else {
            return error(StatusCode::NOT_FOUND, "not_found", path);
        };
        if app {
            if let Ok(v) = HeaderValue::from_str(&csp(&String::from_utf8_lossy(&raw))) {
                h.insert(header::CONTENT_SECURITY_POLICY, v);
            }
        }
        let mut body = raw;
        if br {
            h.insert(header::CONTENT_ENCODING, HeaderValue::from_static("br"));
        } else if gz {
            if let Some(z) = self.gzipped(key, &body) {
                h.insert(header::CONTENT_ENCODING, HeaderValue::from_static("gzip"));
                body = z;
            }
        }
        *out.body_mut() = full(body);
        out
    }

    fn shared(&self, file: &Path) -> std::io::Result<Bytes> {
        let meta = std::fs::metadata(file)?;
        let key = (file.to_path_buf(), meta.modified()?, meta.len());
        // the lock is held while reading: visitors who come at once read the file once
        let mut sent = self.sent.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(body) = sent.get(&key).and_then(Weak::upgrade) {
            return Ok(Bytes::from_owner(body));
        }
        sent.retain(|_, body| body.strong_count() > 0);
        let body: Arc<[u8]> = std::fs::read(file)?.into();
        sent.insert(key, Arc::downgrade(&body));
        Ok(Bytes::from_owner(body))
    }

    fn gzipped(&self, key: Key, raw: &[u8]) -> Option<Bytes> {
        let lock = || self.kept.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(z) = lock().get(&key) {
            return Some(z.clone());
        }
        let z = gzip(raw)?; // outside the lock: other files are served meanwhile
        let mut kept = lock();
        kept.retain(|k, _| k.0 != key.0); // its older version
        if kept.values().map(Bytes::len).sum::<usize>() + z.len() > KEPT_MOST {
            kept.clear();
        }
        kept.insert(key, z.clone());
        Some(z)
    }
}

fn compressible(file: &Path) -> bool {
    matches!(file.extension().and_then(|e| e.to_str()), Some("js" | "css" | "html" | "json" | "svg" | "webmanifest"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn dist() -> tempfile::TempDir {
        let d = tempfile::tempdir().unwrap();
        let w = d.path().join("dist");
        fs::create_dir_all(w.join("assets")).unwrap();
        fs::write(w.join("index.html"), "<script>a()</script><script src=\"/x.js\"></script>").unwrap();
        fs::write(w.join("assets/x.js"), "x".repeat(5000)).unwrap();
        fs::write(w.join("assets/x.js.br"), "BR").unwrap();
        fs::write(w.join(".stamp"), "secret").unwrap();
        fs::write(d.path().join("outside.txt"), "secret").unwrap();
        std::os::unix::fs::symlink(d.path().join("outside.txt"), w.join("link.txt")).unwrap();
        d
    }

    fn get(d: &tempfile::TempDir, path: &str, coding: &'static str) -> Response<Body> {
        let mut h = HeaderMap::new();
        h.insert(header::ACCEPT_ENCODING, HeaderValue::from_static(coding));
        Arc::new(Pages::default()).answer(&d.path().join("dist"), path, &h)
    }

    #[test]
    fn only_files_of_the_build_are_served() {
        let d = dist();
        for path in ["../outside.txt", "link.txt", ".stamp", "assets/../../outside.txt", "projects/a", "", "index.html"] {
            let r = get(&d, path, "");
            assert_eq!(r.headers()[header::CACHE_CONTROL], "no-store", "{path}"); // the app page, or an error
        }
    }

    #[test]
    fn a_missing_script_is_an_error_not_the_page() {
        assert_eq!(get(&dist(), "assets/old.js", "").status(), StatusCode::NOT_FOUND);
    }

    #[test]
    fn a_script_comes_compressed_as_the_browser_takes_it() {
        let d = dist();
        let enc = |c| get(&d, "assets/x.js", c).headers().get(header::CONTENT_ENCODING).cloned();
        assert_eq!(enc("gzip, br").unwrap(), "br");
        assert_eq!(enc("gzip, br;q=0").unwrap(), "gzip");
        assert_eq!(enc(""), None);
        assert_eq!(get(&d, "assets/x.js", "").headers()[header::CACHE_CONTROL], FOREVER);
    }

    #[test]
    fn the_inline_script_is_named_by_its_hash_and_nothing_else_is_allowed() {
        let c = csp("<script>a()</script><script src=\"/x.js\"></script>");
        let sum = base64::engine::general_purpose::STANDARD.encode(Sha256::digest(b"a()"));
        assert_eq!(c, format!("{SPA_CSP}; script-src 'self' 'sha256-{sum}'"));
    }

    #[test]
    fn a_name_is_decoded_once_and_a_nul_is_refused() {
        assert_eq!(decode("a%20b%2Fc").as_deref(), Some("a b/c"));
        assert_eq!(decode("%252e").as_deref(), Some("%2e"));
        for bad in ["a%00", "%", "%2", "%zz", "%+1", "%ff"] {
            assert_eq!(decode(bad), None, "{bad}");
        }
    }
}
