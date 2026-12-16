//! Kokpit for Windows: its own window on one Kokpit Hub server (WebView2, no browser needed).
//! It asks for the address once. Start with --change to choose another server.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{env, fs, path::PathBuf};
use tao::{
    dpi::LogicalSize,
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoopBuilder},
    window::{Icon, WindowBuilder},
};
use wry::{WebContext, WebViewBuilder};

const SETUP: &str = include_str!("setup.html");
/// The harnesses the home page lists for this computer: (program on the PATH, name shown).
const HARNESSES: [(&str, &str); 4] = [("claude", "Claude Code"), ("codex", "Codex"), ("opencode", "OpenCode"), ("hermes", "Hermès")];

fn on_path(program: &str) -> bool {
    env::var_os("PATH").is_some_and(|p| {
        env::split_paths(&p).any(|dir| ["exe", "cmd"].iter().any(|ext| dir.join(format!("{program}.{ext}")).is_file()))
    })
}

/// `window.__KOKPIT_DEVICE__` for the home page: this computer's name and the harnesses installed on it.
fn device_script() -> String {
    let quote = |s: &str| format!("\"{}\"", s.replace('\\', "\\\\").replace('"', "\\\"").replace('<', "\\u003c"));
    let name = env::var("COMPUTERNAME").unwrap_or_default();
    let found: Vec<String> = HARNESSES.iter().filter(|(p, _)| on_path(p)).map(|(_, label)| quote(label)).collect();
    format!("window.__KOKPIT_DEVICE__={{name:{},os:\"Windows\",harnesses:[{}]}};", quote(&name), found.join(","))
}
/// Built with `--features member`: the limited edition for the people the owner adds.
const MEMBER_ONLY: bool = cfg!(feature = "member");

/// http travels in clear: keep it to this computer, the local network and Tailscale.
fn is_local(authority: &str) -> bool {
    if authority.starts_with('[') {
        return authority.starts_with("[::1]");
    }
    let host = authority.split(':').next().unwrap_or("");
    match host.parse::<std::net::Ipv4Addr>() {
        Ok(ip) => ip.is_private() || ip.is_loopback() || (ip.octets()[0] == 100 && (64..128).contains(&ip.octets()[1])),
        Err(_) => !host.contains('.') || host.ends_with(".local") || host.ends_with(".ts.net"),
    }
}

/// `scheme://host[:port]` for an https address, or an http one on a local network; nothing for anything else.
fn origin(text: &str) -> Option<String> {
    let text = text.trim();
    let (scheme, rest) = text.split_once("://").unwrap_or(("https", text));
    let scheme = scheme.to_ascii_lowercase();
    let authority = rest.split(['/', '?', '#']).next()?.to_ascii_lowercase();
    let plain = authority.chars().all(|c| c.is_ascii_alphanumeric() || "-._:[]".contains(c));
    ((scheme == "https" || (scheme == "http" && is_local(&authority))) && !authority.is_empty() && plain)
        .then(|| format!("{scheme}://{authority}"))
}

/// What is saved and opened: the member page, or the control room for the owner.
fn page(text: &str, owner: bool) -> Option<String> {
    origin(text).map(|o| o + if owner && !MEMBER_ONLY { "/" } else { "/kokpit/" })
}

fn folder(variable: &str) -> PathBuf {
    // each edition keeps its own address and sign-in, so both can be installed
    PathBuf::from(env::var_os(variable).unwrap_or_else(|| ".".into())).join(if MEMBER_ONLY { "KokpitMembre" } else { "KokpitHub" })
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let saved = folder("APPDATA").join("address.txt");
    let address = fs::read_to_string(&saved)
        .ok()
        .and_then(|a| page(&a, !a.trim_end().ends_with("/kokpit/")))
        .filter(|_| !env::args().any(|a| a == "--change"));

    let events = EventLoopBuilder::<String>::with_user_event().build();
    let proxy = events.create_proxy();
    let window = WindowBuilder::new()
        .with_title(if MEMBER_ONLY { "Kokpit" } else { "Kokpit Hub" })
        .with_inner_size(LogicalSize::new(1100.0, 780.0))
        .with_min_inner_size(LogicalSize::new(360.0, 480.0))
        // the same icon as the .exe, in the title bar and the taskbar (64x64 RGBA from make_icon.py)
        .with_window_icon(Icon::from_rgba(include_bytes!("../icon.rgba").to_vec(), 64, 64).ok())
        .build(&events)?;

    // the chosen server is the only place the window may go
    let allowed = std::sync::Arc::new(std::sync::Mutex::new(address.as_deref().and_then(origin)));
    let gate = allowed.clone();
    let mut context = WebContext::new(Some(folder("LOCALAPPDATA").join("webview")));
    let builder = WebViewBuilder::new_with_web_context(&mut context)
        .with_background_color((26, 23, 20, 255))
        .with_initialization_script(&device_script())
        .with_navigation_handler(move |url| {
            if url.starts_with("about:") || url.starts_with("data:") {
                return true;
            }
            gate.lock().map(|g| g.is_some() && origin(&url) == *g).unwrap_or(false)
        })
        .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny)
        .with_ipc_handler(move |message| {
            // only the built-in setup page may choose the server
            if message.uri().scheme_str().is_some_and(|s| s.starts_with("http")) {
                return;
            }
            let (owner, text) = message.body().split_once(' ').unwrap_or(("", ""));
            if let Some(url) = page(text, owner == "owner") {
                let _ = proxy.send_event(url);
            }
        });
    let webview = match &address {
        Some(url) => builder.with_url(url),
        None if MEMBER_ONLY => builder.with_html(SETUP.replace(r#"<label class="check">"#, r#"<label class="check" hidden>"#)),
        None => builder.with_html(SETUP),
    }
    .build(&window)?;

    events.run(move |event, _, flow| {
        *flow = ControlFlow::Wait;
        match event {
            Event::UserEvent(url) => {
                if let Some(parent) = saved.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                let _ = fs::write(&saved, &url);
                if let Ok(mut g) = allowed.lock() {
                    *g = origin(&url);
                }
                let _ = webview.load_url(&url);
            }
            Event::WindowEvent { event: WindowEvent::CloseRequested, .. } => *flow = ControlFlow::Exit,
            _ => {}
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_http_addresses() {
        assert_eq!(origin("My-Server.example/x?y").as_deref(), Some("https://my-server.example"));
        assert_eq!(origin("http://[::1]:8765/").as_deref(), Some("http://[::1]:8765"));
        assert!(origin("http://192.168.1.5:8765").is_some() && origin("http://box.local").is_some());
        for bad in ["", "https://", "file:///C:/x.exe", "C:\\Windows\\calc.exe", "javascript:alert(1)", "http://a@b",
                    "http://example.com", "http://8.8.8.8", "http://172.32.0.1"] {
            assert_eq!(origin(bad), None, "{bad}");
        }
        assert_eq!(page("host:1", false).as_deref(), Some("https://host:1/kokpit/"));
        let owner = if MEMBER_ONLY { "https://host:1/kokpit/" } else { "https://host:1/" };
        assert_eq!(page("host:1", true).as_deref(), Some(owner));
    }
}
