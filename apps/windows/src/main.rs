//! Kokpit for Windows: its own window on one Kokpit Hub server (WebView2, no browser needed).
//! It asks for the address once. Start with --change to choose another server.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{env, fs, path::PathBuf};
use tao::{
    dpi::LogicalSize,
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoopBuilder, EventLoopWindowTarget},
    platform::windows::WindowExtWindows,
    window::{Icon, UserAttentionType, Window, WindowBuilder},
};
use webview2_com::{take_pwstr, NewWindowRequestedEventHandler};
use windows::core::PWSTR;
use wry::{WebViewExtWindows, WebContext, WebView, WebViewBuilder};

mod files;
mod find;
mod harness;
mod hub;
mod notify;
mod pc;
mod place;
mod runner;
mod ssh;
mod vscode;

const BACKGROUND: (u8, u8, u8, u8) = (9, 9, 11, 255);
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
    // sync: this app can keep a folder here the same as a server folder (files.rs); not the member edition
    // windows: this app can open a page of the Hub in a second window (op "window")
    // link: this app keeps the SSH link with the server and VS Code's models (ssh.rs, vscode.rs)
    // harness: the Hub can run harnesses on this computer once its person said yes (harness.rs)
    // admin: this app runs with the administrator's rights ("Allow everything" on this computer, pc.rs)
    format!("window.__KOKPIT_DEVICE__={{name:{},os:\"Windows\",harnesses:[{}],sync:{},windows:{},link:{},harness:{},admin:{}}};", quote(&name),
            found.join(","), !MEMBER_ONLY, !MEMBER_ONLY, !MEMBER_ONLY, !MEMBER_ONLY && harness::here(), !MEMBER_ONLY && pc::is_admin())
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

/// What reaches the window's loop: a server chosen in the setup page, a request of the Hub's page, a script to run in it,
/// a click on one of its notifications.
enum Ev {
    Open(String),
    Ask(serde_json::Value),
    Script(String),
    Clicked,
}

/// The server the windows may show, shared by all of them.
type Allowed = std::sync::Arc<std::sync::Mutex<Option<String>>>;

/// The chosen server is the only place a window may go.
fn may_go(allowed: &Allowed, url: &str) -> bool {
    url.starts_with("about:") || url.starts_with("data:") || allowed.lock().is_ok_and(|g| g.is_some() && origin(url) == *g)
}

/// A link the person clicked that asks for its own window: outside the server it opens in the default browser, never
/// here. What a page opens by itself (a file written by an agent and shown in a preview may try) stays refused.
fn links(view: &WebView, allowed: &Allowed) {
    let (allowed, last) = (allowed.clone(), std::sync::Mutex::new(None));
    let asked = NewWindowRequestedEventHandler::create(Box::new(move |_, args| {
        let Some(args) = args else { return Ok(()) };
        let (mut clicked, mut url) = (Default::default(), PWSTR::null());
        unsafe {
            args.IsUserInitiated(&mut clicked)?;
            args.Uri(&mut url)?;
        }
        let url = take_pwstr(url);
        if clicked.as_bool() {
            outside(&allowed, &last, &url);
        }
        Ok(())
    }));
    let mut token = 0;
    // without it, links simply stay refused
    let _ = unsafe { view.webview().add_NewWindowRequested(&asked, &mut token) };
}

/// One a second at most: a click held on a page cannot fill the browser with tabs.
fn outside(allowed: &Allowed, last: &std::sync::Mutex<Option<std::time::Instant>>, url: &str) {
    let web = (url.starts_with("https://") || url.starts_with("http://")) && url.len() <= 8192 && !url.chars().any(|c| c.is_whitespace() || c.is_control() || c == '"');
    if !web || may_go(allowed, url) {
        return;
    }
    if let Ok(mut last) = last.lock() {
        if last.is_none_or(|at| at.elapsed().as_secs() >= 1) {
            *last = Some(std::time::Instant::now());
            let _ = hub::browse(url);
        }
    }
}

fn window(title: &str, width: f64, height: f64) -> WindowBuilder {
    WindowBuilder::new()
        .with_title(title)
        .with_inner_size(LogicalSize::new(width, height))
        .with_min_inner_size(LogicalSize::new(360.0, 480.0))
        // the same icon as the .exe, in the title bar and the taskbar (64x64 RGBA from make_icon.py)
        .with_window_icon(Icon::from_rgba(include_bytes!("../icon.rgba").to_vec(), 64, 64).ok())
}

/// A second window on `path` of the Hub, signed in like the first one. It is a plain page: this computer's functions
/// (sync, runs, notifications) stay with the first window, so nothing is done twice.
fn second(target: &EventLoopWindowTarget<Ev>, context: &mut WebContext, allowed: &Allowed, path: &str) -> Option<(Window, WebView)> {
    let server = allowed.lock().ok()?.clone()?;
    let url = path.starts_with('/').then(|| server + path)?;
    let window = window("Kokpit Hub", 1100.0, 860.0).build(target).ok()?;
    let gate = allowed.clone();
    let view = WebViewBuilder::new_with_web_context(context)
        .with_background_color(BACKGROUND)
        .with_navigation_handler(move |url| may_go(&gate, &url))
        .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny)
        .with_url(&url)
        .build(&window)
        .ok()?;
    links(&view, allowed);
    Some((window, view))
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let saved = folder("APPDATA").join("address.txt");
    let address = fs::read_to_string(&saved)
        .ok()
        .and_then(|a| page(&a, !a.trim_end().ends_with("/kokpit/")))
        .filter(|_| !env::args().any(|a| a == "--change"));

    let events = EventLoopBuilder::<Ev>::with_user_event().build();
    let proxy = events.create_proxy();
    let back = events.create_proxy();
    let mut runner = runner::Runner::new(folder("APPDATA").join("folders.txt"), (!MEMBER_ONLY).then(|| folder("APPDATA").join("ssh.json")));
    let harness = harness::Harness::new(folder("APPDATA").join("harness"), folder("LOCALAPPDATA").join("harness"));
    let kept = folder("APPDATA").join("window.json");
    let window = window(if MEMBER_ONLY { "Kokpit" } else { "Kokpit Hub" }, 1280.0, 820.0).with_visible(false).build(&events)?;
    place::restore(&window, &kept);
    window.set_visible(true);

    let allowed = Allowed::new(std::sync::Mutex::new(address.as_deref().and_then(origin)));
    let gate = allowed.clone();
    let hub = allowed.clone();
    // WebView2 cannot share its folder between an administrator's process and a normal one: each has its own
    let mut context = WebContext::new(Some(folder("LOCALAPPDATA").join(if pc::is_admin() { "webview-admin" } else { "webview" })));
    let builder = WebViewBuilder::new_with_web_context(&mut context)
        .with_background_color(BACKGROUND)
        .with_initialization_script(device_script())
        .with_navigation_handler(move |url| may_go(&gate, &url))
        .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny)
        .with_ipc_handler(move |message| {
            if message.uri().scheme_str().is_some_and(|s| s.starts_with("http")) {
                // the Hub's own page, in the owner edition, may ask this computer for something (runner.rs, harness.rs)
                let from_hub = hub.lock().map(|h| h.is_some() && origin(&message.uri().to_string()) == *h).unwrap_or(false);
                if from_hub && !MEMBER_ONLY {
                    if let Ok(v) = serde_json::from_str(message.body()) {
                        let _ = proxy.send_event(Ev::Ask(v));
                    }
                }
                return;
            }
            // only the built-in setup page may look for a Hub and choose the server
            if message.body() == "find" {
                let found = proxy.clone();
                std::thread::spawn(move || {
                    let _ = found.send_event(Ev::Script(format!("window.found&&window.found({})", serde_json::Value::from(find::hubs()))));
                });
                return;
            }
            let (owner, text) = message.body().split_once(' ').unwrap_or(("", ""));
            if let Some(url) = page(text, owner == "owner") {
                let _ = proxy.send_event(Ev::Open(url));
            }
        });
    let webview = match &address {
        Some(url) => builder.with_url(url),
        None if MEMBER_ONLY => builder.with_html(SETUP.replace(r#"<label class="check">"#, r#"<label class="check" hidden>"#)),
        None => builder.with_html(SETUP),
    }
    .build(&window)?;
    links(&webview, &allowed);
    // the page of the last notification, opened when one is clicked (only the owner edition gets them)
    let mut notified = String::new();
    let clicks = std::sync::Mutex::new(events.create_proxy());
    notify::listen(window.hwnd(), move || {
        if let Ok(p) = clicks.lock() {
            let _ = p.send_event(Ev::Clicked);
        }
    });

    let mut others: Vec<(Window, WebView)> = Vec::new();
    events.run(move |event, target, flow| {
        *flow = ControlFlow::Wait;
        match event {
            Event::UserEvent(Ev::Script(script)) => {
                let _ = webview.evaluate_script(&script);
            }
            // the page sends every piece of news (inside WebView2 it cannot tell a minimized window): shown only when
            // the window is not in front, the page's banner says it otherwise
            Event::UserEvent(Ev::Ask(message)) if message["op"] == "notify" => {
                if window.is_focused() && !window.is_minimized() {
                    return;
                }
                let text = |k: &str| message[k].as_str().unwrap_or_default().to_string();
                notified = text("url");
                notify::show(window.hwnd(), "Kokpit Hub", &text("title"), &text("body"));
                window.request_user_attention(Some(UserAttentionType::Informational));
            }
            Event::UserEvent(Ev::Clicked) => {
                window.set_minimized(false);
                window.set_visible(true);
                window.set_focus();
                let open = serde_json::json!({"kind": "open", "path": notified});
                let _ = webview.evaluate_script(&format!("window.__kokpitRun&&window.__kokpitRun({open})"));
            }
            Event::UserEvent(Ev::Ask(message)) if message["op"] == "window" => {
                others.extend(second(target, &mut context, &allowed, message["path"].as_str().unwrap_or_default()));
            }
            // "Allow everything" on this computer: this app starts again as administrator, or back as the user
            Event::UserEvent(Ev::Ask(message)) if message["op"] == "elevate" || message["op"] == "normal" => {
                if pc::restart(message["op"] == "elevate") {
                    place::save(&window, &kept);
                    notify::remove(window.hwnd());
                    runner.close();
                    *flow = ControlFlow::Exit;
                    return;
                }
                let no = serde_json::json!({"id": message["id"], "kind": "reply", "error": "refused"});
                let _ = webview.evaluate_script(&format!("window.__kokpitRun&&window.__kokpitRun({no})"));
            }
            Event::UserEvent(Ev::Ask(message)) => {
                let host = allowed.lock().ok().and_then(|g| g.clone()).and_then(|o| {
                    let authority = o.split_once("://")?.1.to_string();
                    Some(authority.rsplit_once(':').filter(|(_, port)| port.parse::<u16>().is_ok()).map_or(authority.clone(), |(h, _)| h.to_string()))
                });
                let back = back.clone();
                let send = move |v: serde_json::Value| {
                    let _ = back.send_event(Ev::Script(format!("window.__kokpitRun&&window.__kokpitRun({v})")));
                };
                if message["op"] == "harness" {
                    return harness.answer(&message, &window, allowed.lock().ok().and_then(|g| g.clone()), send);
                }
                runner.handle(&message, &window, host, send);
            }
            Event::UserEvent(Ev::Open(url)) => {
                if let Some(parent) = saved.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                let _ = fs::write(&saved, &url);
                if let Ok(mut g) = allowed.lock() {
                    *g = origin(&url);
                }
                let _ = webview.load_url(&url);
            }
            Event::WindowEvent { window_id, event: WindowEvent::CloseRequested, .. } if window_id != window.id() => {
                others.retain(|(w, _)| w.id() != window_id);
            }
            Event::WindowEvent { event: WindowEvent::CloseRequested, .. } => {
                place::save(&window, &kept);
                notify::remove(window.hwnd());
                window.set_visible(false);
                runner.close();
                *flow = ControlFlow::Exit
            }
            _ => {}
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_stays_on_the_chosen_server() {
        let allowed = Allowed::new(std::sync::Mutex::new(origin("https://192.168.1.5:18445")));
        assert!(may_go(&allowed, "https://192.168.1.5:18445/sessions?new=1") && may_go(&allowed, "about:blank"));
        for bad in ["https://192.168.1.5/x", "https://192.168.1.5:18445@evil.example/", "https://evil.example/", "file:///C:/x"] {
            assert!(!may_go(&allowed, bad), "{bad}");
        }
        assert!(!may_go(&Allowed::default(), "https://192.168.1.5:18445/"));
    }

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
