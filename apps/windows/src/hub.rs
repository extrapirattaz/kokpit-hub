//! Connectors page helpers (owner edition): open a sign-in page in the default browser, catch the address the
//! browser comes back to on this computer (http://127.0.0.1:<port>/... or localhost), and read what Claude Code and Codex
//! keep here for the import. Nothing is written; only fixed, known files are read.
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
const FILE_MAX: u64 = 60 * 1024 * 1024;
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

/// The folders in `d`, by name; a link to one counts.
fn folders(d: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = fs::read_dir(d).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
    v.sort();
    v
}

/// Where the Claude desktop app keeps its files, its present place first: from the Microsoft Store it had them in its own package.
fn desktop_folders(local: &Path, roaming: &Path) -> Vec<PathBuf> {
    let named = |d: PathBuf, start: &str| -> Vec<PathBuf> {
        folders(&d).into_iter().filter(|p| p.file_name().is_some_and(|n| n.to_string_lossy().to_lowercase().starts_with(start))).collect()
    };
    let mut out = named(local.join("Claude-Data"), "claude_");
    out.extend(named(local.join("Packages"), "claude_").iter().map(|p| p.join("LocalCache").join("Roaming").join("Claude")));
    out.push(roaming.join("Claude"));
    out
}

/// The MCP servers of the desktop app, and nothing else of its configuration; the first of a name wins.
fn desktop_servers(apps: &[PathBuf]) -> Value {
    let mut servers = Map::new();
    for text in apps.iter().filter_map(|d| fs::read_to_string(d.join("claude_desktop_config.json")).ok()) {
        let all = serde_json::from_str::<Value>(text.trim_start_matches('\u{feff}')).unwrap_or(Value::Null);
        for (name, s) in all["mcpServers"].as_object().into_iter().flatten() {
            servers.entry(name.clone()).or_insert_with(|| s.clone());
        }
    }
    json!({ "mcpServers": servers })
}

/// The plugins of the desktop app (`rpm/<organisation>/<account>/<plugin>`), and the account's own that Claude Code
/// fetched (`synced`). Named as their manifest says; the first of a name wins.
fn plugin_folders(home: &Path, apps: &[PathBuf]) -> Vec<(String, PathBuf)> {
    let mut roots: Vec<PathBuf> = apps.iter().flat_map(|d| folders(&d.join("rpm"))).flat_map(|d| folders(&d)).collect();
    roots.extend(folders(&home.join(".claude").join("plugins").join("synced")));
    let mut out: Vec<(String, PathBuf)> = Vec::new();
    for p in roots.iter().flat_map(|r| folders(r)) {
        let Ok(text) = fs::read_to_string(p.join(".claude-plugin").join("plugin.json")) else { continue };
        let manifest = serde_json::from_str::<Value>(text.trim_start_matches('\u{feff}')).unwrap_or(Value::Null);
        let Some(name) = manifest["name"].as_str() else { continue };
        if !out.iter().any(|(n, _)| n == name) {
            out.push((name.into(), p));
        }
    }
    out
}

/// The files of a skill or of a plugin, under `to`. A plugin keeps its hidden ones (its manifest is one of them).
fn read_tree(folder: PathBuf, to: &str, hidden: bool) -> Result<Map<String, Value>, String> {
    let mut files = Map::new();
    let mut todo = vec![(folder, String::new())];
    while let Some((dir, rel)) = todo.pop() {
        for e in fs::read_dir(&dir).map_err(|e| e.to_string())?.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if name == ".git" || (name.starts_with('.') && !hidden) || name == "node_modules" || name == "__pycache__" {
                continue;
            }
            let Ok(kind) = e.file_type() else { continue };
            let r = if rel.is_empty() { name } else { format!("{rel}/{name}") };
            if kind.is_dir() {
                todo.push((e.path(), r));
            } else if kind.is_file() {
                if files.len() >= SKILL_FILES_MAX || e.metadata().map_or(true, |m| m.len() > FILE_MAX) {
                    return Err("too big".into());
                }
                add(&mut files, &format!("{to}/{r}"), &e.path());
            }
        }
    }
    Ok(files)
}

/// The skills of Claude Code (terminal, desktop and the account's own, `synced`) and of Codex: the first of a name wins.
/// A folder may be a link (`npx skills` makes them): it is followed, what it holds is not followed further.
fn skill_folders(home: &Path) -> Vec<(String, PathBuf)> {
    let claude = home.join(".claude").join("skills");
    let mut roots = vec![claude.clone()];
    roots.extend(folders(&claude.join("synced")));
    roots.extend([home.join(".codex").join("skills"), home.join(".agents").join("skills")]);
    let mut out: Vec<(String, PathBuf)> = Vec::new();
    for p in roots.iter().flat_map(|r| folders(r)) {
        let name = p.file_name().unwrap_or_default().to_string_lossy().into_owned();
        if !name.starts_with('.') && p.join("SKILL.md").is_file() && !out.iter().any(|(n, _)| *n == name) {
            out.push((name, p));
        }
    }
    out
}

/// Every MCP server of ~/.claude.json, the ones of a single folder included; nothing else of it (it holds the account).
fn claude_servers(text: &str) -> Value {
    let all = serde_json::from_str::<Value>(text).unwrap_or(Value::Null);
    let mut servers = all["mcpServers"].as_object().cloned().unwrap_or_default();
    for p in all["projects"].as_object().into_iter().flat_map(|m| m.values()) {
        for (name, s) in p["mcpServers"].as_object().into_iter().flatten() {
            servers.entry(name.clone()).or_insert_with(|| s.clone());
        }
    }
    json!({ "mcpServers": servers })
}

/// The [mcp_servers...] tables of Codex's config.toml, and nothing else of it.
fn codex_servers(text: &str) -> String {
    let mut ours = false;
    let mut out = String::new();
    for line in text.lines() {
        if line.starts_with('[') {
            ours = line.starts_with("[mcp_servers.") || line.starts_with("[mcp_servers]");
        }
        if ours {
            out.push_str(line);
            out.push('\n');
        }
    }
    out
}

/// What Claude Code and Codex (terminal and desktop) keep on this computer, for the import. Without `skill` nor `plugin`:
/// the MCP servers, the plugin lists, the names of the skills and of the desktop app's plugins; else the files of that one
/// (one at a time: together they can weigh more than a page can send).
pub fn claude(skill: &str, plugin: &str) -> Result<Value, String> {
    let home = home();
    let folder = |name: &str| env::var_os(name).map(PathBuf::from).unwrap_or_default();
    let skills = skill_folders(&home);
    let apps = desktop_folders(&folder("LOCALAPPDATA"), &folder("APPDATA"));
    let desktop = plugin_folders(&home, &apps);
    let one = |list: Vec<(String, PathBuf)>, name: &str, under: &str, hidden: bool| {
        let (_, dir) = list.into_iter().find(|(n, _)| n == name).ok_or(format!("no {name} here"))?;
        Ok(json!({ "files": read_tree(dir, &format!("{under}/{name}"), hidden)? }))
    };
    if !skill.is_empty() {
        return one(skills, skill, "skills", false);
    }
    if !plugin.is_empty() {
        return one(desktop, plugin, "desktop", true);
    }
    let mut files = Map::new();
    let mut keep = |rel: &str, text: String| files.insert(rel.into(), Value::String(STANDARD.encode(text)));
    if let Ok(text) = fs::read_to_string(home.join(".claude.json")) {
        keep("claude.json", claude_servers(&text).to_string());
    }
    if let Ok(text) = fs::read_to_string(home.join(".codex").join("config.toml")) {
        keep("codex.toml", codex_servers(&text));
    }
    keep("desktop.json", desktop_servers(&apps).to_string());
    let plugins = home.join(".claude").join("plugins");
    for name in ["installed_plugins.json", "known_marketplaces.json"] {
        add(&mut files, &format!("plugins/{name}"), &plugins.join(name));
    }
    let names = |list: Vec<(String, PathBuf)>| list.into_iter().map(|(n, _)| n).collect::<Vec<_>>();
    Ok(json!({ "files": files, "skills": names(skills), "desktop": names(desktop) }))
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
    fn only_the_servers_leave_the_configuration_files() {
        let all = claude_servers(r#"{"oauthAccount": 1, "mcpServers": {"a": {"command": "x"}}, "projects": {"/p": {"mcpServers": {"a": {}, "b": {"url": "u"}}}}}"#);
        assert_eq!(all, json!({"mcpServers": {"a": {"command": "x"}, "b": {"url": "u"}}}));
        let toml = codex_servers("key = 'secret'\n[mcp_servers.a]\ncommand = 'x'\n[mcp_servers.a.env]\nK = 'v'\n[projects.'c']\ntrust = 1\n");
        assert_eq!(toml, "[mcp_servers.a]\ncommand = 'x'\n[mcp_servers.a.env]\nK = 'v'\n");
    }

    #[test]
    fn skills_are_found_once_wherever_they_are() {
        let home = env::temp_dir().join(format!("kokpit-skills-{}", std::process::id()));
        for d in [".claude/skills/a", ".claude/skills/synced/me/b", ".codex/skills/a", ".codex/skills/.system", ".agents/skills/c"] {
            fs::create_dir_all(home.join(d)).unwrap();
            fs::write(home.join(d).join("SKILL.md"), d).unwrap();
        }
        let found = skill_folders(&home);
        let names: Vec<_> = found.iter().map(|(n, _)| n.as_str()).collect();
        assert_eq!(names, ["a", "b", "c"]);
        assert!(found[0].1.starts_with(home.join(".claude")));
        fs::remove_dir_all(&home).unwrap();
    }

    #[test]
    fn the_desktop_apps_plugins_and_servers_are_found_wherever_it_keeps_them() {
        let root = env::temp_dir().join(format!("kokpit-desktop-{}", std::process::id()));
        let (home, local, roaming) = (root.join("h"), root.join("l"), root.join("r"));
        let now = local.join("Claude-Data").join("claude_x");
        let plugin = |dir: PathBuf, text: &str| {
            fs::create_dir_all(dir.join(".claude-plugin")).unwrap();
            fs::create_dir_all(dir.join(".git")).unwrap();
            fs::write(dir.join(".claude-plugin").join("plugin.json"), text).unwrap();
            fs::write(dir.join(".mcp.json"), "{}").unwrap();
            fs::write(dir.join(".git").join("config"), "x").unwrap();
        };
        plugin(now.join("rpm/o/a/plugin_1"), r#"{"name": "legal"}"#);
        plugin(now.join("rpm/o/a/plugin_2"), "broken");
        plugin(home.join(".claude/plugins/synced/a/1"), r#"{"name": "legal"}"#);
        plugin(home.join(".claude/plugins/synced/a/2"), "\u{feff}{\"name\": \"data\"}");
        fs::create_dir_all(roaming.join("Claude")).unwrap();
        fs::write(now.join("claude_desktop_config.json"), r#"{"account": 1, "mcpServers": {"a": {"command": "new"}}}"#).unwrap();
        fs::write(roaming.join("Claude/claude_desktop_config.json"), r#"{"mcpServers": {"a": {"command": "old"}, "b": {}}}"#).unwrap();
        let apps = desktop_folders(&local, &roaming);
        assert_eq!(desktop_servers(&apps), json!({"mcpServers": {"a": {"command": "new"}, "b": {}}}));
        let found = plugin_folders(&home, &apps);
        assert_eq!(found.iter().map(|(n, _)| n.as_str()).collect::<Vec<_>>(), ["legal", "data"]);
        assert!(found[0].1.starts_with(&now));
        let files = read_tree(found[0].1.clone(), "desktop/legal", true).unwrap();
        assert_eq!(files.keys().collect::<std::collections::BTreeSet<_>>().into_iter().collect::<Vec<_>>(), ["desktop/legal/.claude-plugin/plugin.json", "desktop/legal/.mcp.json"]);
        fs::remove_dir_all(&root).unwrap();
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
