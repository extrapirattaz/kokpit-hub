//! Connectors page helpers (owner edition): open a sign-in page in the default browser, catch the address the
//! browser comes back to on this computer (http://127.0.0.1:<port>/... or localhost), and read what Claude Code keeps
//! here for the import. Nothing is written; only fixed, known files are read.
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::{json, Map, Value};
use windows::core::{w, HSTRING, PCWSTR};
use windows::Win32::UI::Shell::ShellExecuteW;
use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
use std::{
    env, fs,
    io::{Read, Write},
    net::{TcpListener, TcpStream},
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

const CATCH_FOR: Duration = Duration::from_secs(15 * 60);
const FILE_MAX: u64 = 2 * 1024 * 1024;
const SKILL_FILES_MAX: usize = 4000;
const DONE_PAGE: &str = "<!doctype html><meta charset=utf-8><title>Kokpit Hub</title><body style=\"font:16px system-ui;\
margin:3em;background:#1a1714;color:#eee\"><h2>Connexion re\u{e7}ue</h2><p>Vous pouvez fermer cet onglet et revenir \u{e0} Kokpit Hub.</p>";

/// The default browser on an https address (a sign-in page): never another scheme.
pub fn open(url: &str) -> Result<Value, String> {
    if !url.starts_with("https://") || url.len() > 8192 || url.chars().any(|c| c.is_whitespace() || c == '"') {
        return Err("only an https:// address".into());
    }
    browse(url)
}

/// The default browser on an address this app wrote or checked.
pub fn browse(url: &str) -> Result<Value, String> {
    // ShellExecute "open" on the address: the default browser (explorer.exe opened the user's folder instead)
    let code = unsafe { ShellExecuteW(None, w!("open"), &HSTRING::from(url), PCWSTR::null(), PCWSTR::null(), SW_SHOWNORMAL) };
    if (code.0 as isize) <= 32 {
        return Err("no browser could be opened".into());
    }
    Ok(json!({}))
}

/// Waits for the browser's return to `redirect` (a loopback address: http://127.0.0.1:P/... or http://localhost:P/...)
/// and gives the whole address back, query included. One request is answered, then the port is free again.
pub fn catch(redirect: &str) -> Result<Value, String> {
    let rest = redirect.strip_prefix("http://").ok_or("not a loopback address")?;
    let (authority, path) = rest.split_once('/').map_or((rest, "/".to_string()), |(a, p)| (a, format!("/{p}")));
    let (host, port) = authority.rsplit_once(':').ok_or("no port")?;
    if host != "127.0.0.1" && host != "localhost" {
        return Err("not a loopback address".into());
    }
    let port: u16 = port.parse().map_err(|_| "bad port")?;
    let path = path.split('?').next().unwrap_or("/").to_string();
    let mut listeners = vec![TcpListener::bind(("127.0.0.1", port)).map_err(|e| format!("port {port}: {e}"))?];
    if host == "localhost" {
        if let Ok(l) = TcpListener::bind(("::1", port)) {
            listeners.push(l);
        }
    }
    for l in &listeners {
        l.set_nonblocking(true).map_err(|e| e.to_string())?;
    }
    let start = Instant::now();
    while start.elapsed() < CATCH_FOR {
        for l in &listeners {
            if let Ok((stream, _)) = l.accept() {
                if let Some(target) = answer(stream, &path) {
                    return Ok(json!({ "url": format!("http://{authority}{target}") }));
                }
            }
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    Err("no answer from the browser".into())
}

/// Reads one request; its target when it is the expected path (a favicon or another page gets a 404).
fn answer(mut s: TcpStream, path: &str) -> Option<String> {
    let _ = s.set_nonblocking(false);
    let _ = s.set_read_timeout(Some(Duration::from_secs(5)));
    let mut buf = [0u8; 8192];
    let n = s.read(&mut buf).ok()?;
    let head = String::from_utf8_lossy(&buf[..n]);
    let target = head.lines().next()?.split(' ').nth(1)?.to_string();
    let ok = target.split('?').next() == Some(path) && target.contains('?');
    let (status, body) = if ok { ("200 OK", DONE_PAGE) } else { ("404 Not Found", "") };
    let _ = write!(s, "HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
    ok.then_some(target)
}

fn home() -> PathBuf {
    PathBuf::from(env::var_os("USERPROFILE").unwrap_or_default())
}

fn add(files: &mut Map<String, Value>, rel: &str, p: &Path) {
    if let Ok(m) = fs::symlink_metadata(p) {
        if m.is_file() && m.len() <= FILE_MAX {
            if let Ok(data) = fs::read(p) {
                files.insert(rel.into(), Value::String(STANDARD.encode(data)));
            }
        }
    }
}

/// What Claude Code (the CLI and the desktop app) keeps on this computer, for the import: the MCP servers only out of
/// ~/.claude.json (it also holds the account), the desktop app's servers, the plugin lists and the skills.
pub fn claude() -> Result<Value, String> {
    let home = home();
    let mut files = Map::new();
    if let Ok(text) = fs::read_to_string(home.join(".claude.json")) {
        let servers = serde_json::from_str::<Value>(&text).ok().map(|v| v["mcpServers"].clone()).unwrap_or(Value::Null);
        let only = json!({ "mcpServers": if servers.is_object() { servers } else { json!({}) } });
        files.insert("claude.json".into(), Value::String(STANDARD.encode(only.to_string())));
    }
    if let Some(appdata) = env::var_os("APPDATA") {
        add(&mut files, "desktop.json", &PathBuf::from(appdata).join("Claude").join("claude_desktop_config.json"));
    }
    let plugins = home.join(".claude").join("plugins");
    add(&mut files, "plugins/installed_plugins.json", &plugins.join("installed_plugins.json"));
    add(&mut files, "plugins/known_marketplaces.json", &plugins.join("known_marketplaces.json"));
    let skills = home.join(".claude").join("skills");
    let mut todo = vec![(skills, String::new())];
    let mut count = 0;
    while let Some((dir, rel)) = todo.pop() {
        let Ok(entries) = fs::read_dir(&dir) else { continue };
        for e in entries.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || name == "node_modules" || name == "__pycache__" {
                continue;
            }
            let Ok(kind) = e.file_type() else { continue };
            let r = if rel.is_empty() { name.clone() } else { format!("{rel}/{name}") };
            if kind.is_dir() {
                todo.push((e.path(), r));
            } else if kind.is_file() && count < SKILL_FILES_MAX {
                add(&mut files, &format!("skills/{r}"), &e.path());
                count += 1;
            }
        }
    }
    Ok(json!({ "files": files }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_https_opens_and_only_loopback_is_caught() {
        assert!(open("file:///C:/Windows").is_err() && open("http://x").is_err());
        assert!(catch("http://example.com:80/cb").is_err() && catch("https://127.0.0.1:1/x").is_err());
    }

    #[test]
    fn the_browser_return_is_caught_with_its_query() {
        let port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let url = format!("http://127.0.0.1:{port}/google");
        let waiting = std::thread::spawn(move || catch(&url));
        std::thread::sleep(Duration::from_millis(300));
        let mut other = TcpStream::connect(("127.0.0.1", port)).unwrap();
        write!(other, "GET /favicon.ico HTTP/1.1\r\n\r\n").unwrap();
        let mut s = TcpStream::connect(("127.0.0.1", port)).unwrap();
        write!(s, "GET /google?state=a&code=b HTTP/1.1\r\nHost: x\r\n\r\n").unwrap();
        let mut page = String::new();
        let _ = s.read_to_string(&mut page);
        assert!(page.contains("200 OK"));
        let got = waiting.join().unwrap().unwrap();
        assert_eq!(got["url"], format!("http://127.0.0.1:{port}/google?state=a&code=b"));
    }
}
