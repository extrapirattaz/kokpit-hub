//! The SSH link of this computer with the Hub's machine (owner edition): the local addresses VS Code and the browser use
//! (the forwards below), and one folder of this computer lent to the server. Windows' own ssh.exe does it, with the
//! person's own configuration and keys: this app never asks for a password and never accepts a new host by itself.
//! It starts with the app when `auto` is set, comes back alone after a cut, and ends with the app (a job object).
use serde_json::{json, Value};
use std::{
    env, fs,
    io::Read,
    net::{SocketAddr, TcpStream},
    os::windows::{io::AsRawHandle, process::CommandExt},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Arc, Condvar, Mutex},
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use windows::Win32::{
    Foundation::HANDLE,
    System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    },
};

const NO_WINDOW: u32 = 0x0800_0000;
const NEW_CONSOLE: u32 = 0x0000_0010;
/// (name, port here, port of the server): always on 127.0.0.1 at both ends. The page opens these names, nothing else.
pub const FORWARDS: [(&str, u16, u16); 6] = [
    ("models", 19940, 9940), ("ollama", 21434, 11434), ("hermes", 19119, 9119), ("n8n", 15678, 5678),
    ("comfyui", 18188, 8188), ("cockpit", 19090, 9090),
];
/// The folders lent to the server: (rclone's port here, port on the server, the user unit that mounts it there).
const SHARE: (u16, u16, &str) = (14222, 21422, "kokpit-windows.service");
const CONTEXT: (u16, u16, &str) = (14223, 21423, "kokpit-context.service");
const LOOK: Duration = Duration::from_millis(200);
const UP_WITHIN: Duration = Duration::from_secs(12);
const CLOSE_WITHIN: Duration = Duration::from_secs(8);
const RECHECK: Duration = Duration::from_secs(20);
const WAITS: [u64; 5] = [2, 5, 10, 30, 60];
const ERROR_MAX: usize = 400;

/// `host` or `user@host` or a name of ~/.ssh/config: never an option, never anything a console would read.
pub fn target_ok(s: &str) -> bool {
    let part = |p: &str| !p.is_empty() && !p.starts_with(['-', '.']) && p.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c));
    let (user, host) = s.split_once('@').map_or((None, s), |(u, h)| (Some(u), h));
    s.len() <= 200 && part(host) && user.is_none_or(part)
}

#[derive(Clone, Default, PartialEq, Debug)]
struct Settings {
    to: String,
    auto: bool,
    /// The folder of this computer the server sees; empty: none.
    share: String,
}

impl Settings {
    fn read(file: &Path) -> Self {
        let v: Value = fs::read_to_string(file).ok().and_then(|t| serde_json::from_str(t.trim_start_matches('\u{feff}')).ok()).unwrap_or_default();
        let to = v["to"].as_str().filter(|t| target_ok(t)).unwrap_or_default().to_string();
        Self { auto: v["auto"].as_bool().unwrap_or(false) && !to.is_empty(), to, share: v["share"].as_str().unwrap_or_default().into() }
    }

    fn save(&self, file: &Path) -> Result<(), String> {
        if let Some(dir) = file.parent() {
            fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        }
        fs::write(file, json!({"to": self.to, "auto": self.auto, "share": self.share}).to_string()).map_err(|e| e.to_string())
    }
}

#[derive(Default)]
struct State {
    settings: Settings,
    wanted: bool,
    /// Bumped by each connect and disconnect: the thread of an older one stops.
    turn: u64,
    up_since: Option<u64>,
    /// The forwards of our own ssh, by local port; the others were already open here (another program).
    ours: Vec<u16>,
    error: String,
    shared: bool,
    share_error: String,
}

pub struct Link {
    file: PathBuf,
    state: Arc<(Mutex<State>, Condvar)>,
}

fn listening(port: u16) -> bool {
    TcpStream::connect_timeout(&SocketAddr::from(([127, 0, 0, 1], port)), LOOK).is_ok()
}

fn program(name: &str) -> PathBuf {
    PathBuf::from(env::var_os("SystemRoot").unwrap_or_else(|| "C:\\Windows".into())).join("System32").join("OpenSSH").join(name)
}

/// What the older Kokpit app left for lending folders: rclone and the key pair both sides already know.
fn lender() -> Option<PathBuf> {
    let dir = PathBuf::from(env::var_os("LOCALAPPDATA")?).join("Kokpit");
    ["rclone.exe", "windows-host-key", "authorized_keys"].iter().all(|f| dir.join(f).is_file()).then_some(dir)
}

/// Processes put in it end with this app, even when it is killed.
fn with_app(child: &Child) {
    static JOB: Mutex<Option<isize>> = Mutex::new(None);
    let Ok(mut job) = JOB.lock() else { return };
    if job.is_none() {
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        // SAFETY: `limits` lives through the call and its size is the one of the class asked; the handle stays open
        // for the whole life of the app on purpose.
        unsafe {
            let Ok(h) = CreateJobObjectW(None, None) else { return };
            let size = std::mem::size_of_val(&limits) as u32;
            if SetInformationJobObject(h, JobObjectExtendedLimitInformation, (&raw const limits).cast(), size).is_err() {
                return;
            }
            *job = Some(h.0 as isize);
        }
    }
    if let Some(h) = *job {
        // SAFETY: both handles are open: the job is never closed, the child is borrowed.
        let _ = unsafe { AssignProcessToJobObject(HANDLE(h as *mut _), HANDLE(child.as_raw_handle())) };
    }
}

struct Running {
    child: Child,
    said: Arc<Mutex<String>>,
}

impl Running {
    fn start(program: &Path, args: &[String]) -> Result<Self, String> {
        let mut child = Command::new(program).args(args).creation_flags(NO_WINDOW)
            .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::piped()).spawn().map_err(|e| format!("{}: {e}", program.display()))?;
        with_app(&child);
        let said = Arc::new(Mutex::new(String::new()));
        if let Some(mut err) = child.stderr.take() {
            let said = said.clone();
            thread::spawn(move || {
                let mut buf = [0u8; 1024];
                while let Ok(n @ 1..) = err.read(&mut buf) {
                    if let Ok(mut s) = said.lock() {
                        s.push_str(&String::from_utf8_lossy(&buf[..n]));
                        let cut = s.char_indices().rev().nth(ERROR_MAX).map(|(i, _)| i);
                        if let Some(i) = cut {
                            s.drain(..i);
                        }
                    }
                }
            });
        }
        Ok(Self { child, said })
    }

    fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }

    /// Why it ended, in its own words.
    fn error(&self) -> String {
        thread::sleep(Duration::from_millis(100));       // its last line may still be on the way
        self.said.lock().map(|s| s.trim().to_string()).unwrap_or_default()
    }
}

impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn options() -> Vec<String> {
    ["-T", "-N", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ForwardAgent=no", "-o", "ExitOnForwardFailure=yes",
     "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3"].map(String::from).to_vec()
}

fn forward_args(to: &str, ports: &[(&str, u16, u16)]) -> Vec<String> {
    let mut args = options();
    for (_, here, there) in ports {
        args.extend(["-L".into(), format!("127.0.0.1:{here}:127.0.0.1:{there}")]);
    }
    args.push(to.into());
    args
}

fn lend_args(to: &str, ports: &[(u16, u16, &str)]) -> Vec<String> {
    let mut args = options();
    for (here, there, _) in ports {
        args.extend(["-R".into(), format!("127.0.0.1:{there}:127.0.0.1:{here}")]);
    }
    args.push(to.into());
    args
}

/// One of the fixed commands of this file on the server.
fn on_server(to: &str, command: &str) -> Result<(), String> {
    let out = Command::new(program("ssh.exe")).args(["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", to, command])
        .creation_flags(NO_WINDOW).stdin(Stdio::null()).output().map_err(|e| e.to_string())?;
    out.status.success().then_some(()).ok_or_else(|| String::from_utf8_lossy(&out.stderr).trim().chars().take(ERROR_MAX).collect())
}

/// The folders lent while the link is up: rclone's servers, the tunnel that carries them, the mounts on the server.
struct Lent {
    parts: Vec<Running>,
    ports: Vec<(u16, u16, &'static str)>,
}

fn lend(s: &Settings) -> Result<Lent, String> {
    let dir = lender().ok_or("rclone and its keys are not on this computer")?;
    let folder = Path::new(&s.share);
    // a junction would lend another folder than the one shown
    if !folder.is_absolute() || !fs::symlink_metadata(folder).is_ok_and(|m| m.is_dir()) {
        return Err(format!("{}: not a folder", s.share));
    }
    let at = |f: &str| dir.join(f).display().to_string();
    let serve = |port: u16, what: &str, config: &str, more: &[&str]| -> Result<Running, String> {
        if listening(port) {
            return Err(format!("port {port} is already used by another program"));
        }
        let mut args: Vec<String> = ["serve", "sftp", what, "--config", config, "--user", "kokpit", "--dir-cache-time=2s", "--poll-interval=0"]
            .map(String::from).to_vec();
        args.extend(["--addr".into(), format!("127.0.0.1:{port}"), "--key".into(), at("windows-host-key"), "--authorized-keys".into(), at("authorized_keys")]);
        args.extend(more.iter().map(|a| a.to_string()));
        let mut run = Running::start(&dir.join("rclone.exe"), &args)?;
        let start = Instant::now();
        while start.elapsed() < Duration::from_secs(5) && run.alive() {
            if listening(port) {
                return Ok(run);
            }
        }
        Err(run.error())
    };
    let mut lent = Lent { parts: vec![serve(SHARE.0, &s.share, "NUL", &[])?], ports: vec![SHARE] };
    let context = at("context.conf");
    if Path::new(&context).is_file() {
        // the notes and projects the server's agents may read: never the secrets, never a write
        let mut hide = vec!["--read-only"];
        for p in ["/Brain/.obsidian/**", "/Brain/.git/**", "**/.env*", "/Dev/**/.git/**", "/Dev/**/.git", "/Dev/**/local-state/**",
                  "/Dev/_*backup*/**", "/Dev/Kokpit-Partage/**", "/Dev/**/.ssh/**", "/Dev/**/*.pfx", "/Dev/**/*.pem", "/Dev/**/*.key"] {
            hide.extend(["--exclude", p]);
        }
        lent.parts.push(serve(CONTEXT.0, "context:", &context, &hide)?);
        lent.ports.push(CONTEXT);
    }
    let mut tunnel = Running::start(&program("ssh.exe"), &lend_args(&s.to, &lent.ports))?;
    thread::sleep(Duration::from_secs(2));               // a refused port ends it at once (ExitOnForwardFailure)
    if !tunnel.alive() {
        return Err(tunnel.error());
    }
    lent.parts.push(tunnel);
    let units: Vec<&str> = lent.ports.iter().map(|p| p.2).collect();
    on_server(&s.to, &format!("systemctl --user restart {}", units.join(" ")))?;
    Ok(lent)
}

fn give_back(s: &Settings, lent: Lent) {
    let units: Vec<&str> = lent.ports.iter().map(|p| p.2).collect();
    let _ = on_server(&s.to, &format!("systemctl --user stop {}", units.join(" ")));
}

impl Link {
    pub fn new(file: PathBuf) -> Self {
        let settings = Settings::read(&file);
        let auto = settings.auto;
        let link = Self { file, state: Arc::new((Mutex::new(State { settings, ..State::default() }), Condvar::new())) };
        if auto {
            link.connect();
        }
        link
    }

    /// The parts a thread of a page's request needs.
    pub fn handle(&self) -> Self {
        Self { file: self.file.clone(), state: self.state.clone() }
    }

    fn with<T>(&self, f: impl FnOnce(&mut State) -> T) -> T {
        let mut s = self.state.0.lock().unwrap_or_else(|e| e.into_inner());
        f(&mut s)
    }

    /// Waits, unless this connection is no longer the one wanted: false then.
    fn wait(&self, turn: u64, time: Duration) -> bool {
        let s = self.state.0.lock().unwrap_or_else(|e| e.into_inner());
        let (s, _) = self.state.1.wait_timeout_while(s, time, |s| s.turn == turn).unwrap_or_else(|e| e.into_inner());
        s.turn == turn
    }

    fn connect(&self) {
        let turn = self.with(|s| {
            s.turn += 1;
            (s.wanted, s.error) = (true, String::new());
            s.turn
        });
        self.state.1.notify_all();
        let link = self.handle();
        thread::spawn(move || link.keep(turn));
    }

    fn disconnect(&self) {
        self.with(|s| {
            s.turn += 1;
            s.wanted = false;
        });
        self.state.1.notify_all();
    }

    /// The app closes: the server lets go of the lent folders first, or it would keep mounts that answer nothing.
    pub fn close(&self) {
        self.disconnect();
        let start = Instant::now();
        while self.with(|s| s.shared) && start.elapsed() < CLOSE_WITHIN {
            thread::sleep(LOOK);
        }
    }

    /// Keeps the link up until a newer connect or disconnect.
    fn keep(&self, turn: u64) {
        let mut failed = 0;
        loop {
            let started = Instant::now();
            let error = self.once(turn);
            let current = self.with(|s| {
                if s.turn == turn {
                    (s.up_since, s.shared, s.ours, s.error) = (None, false, Vec::new(), error);
                }
                s.turn == turn
            });
            failed = if started.elapsed() > Duration::from_secs(60) { 0 } else { failed + 1 };
            if !current || !self.wait(turn, Duration::from_secs(WAITS[failed.min(WAITS.len()) - usize::from(failed > 0)])) {
                break;
            }
        }
        self.with(|s| {
            if !s.wanted {
                (s.up_since, s.shared, s.ours) = (None, false, Vec::new());
            }
        });
    }

    /// One connection, from its start to its end; why it ended.
    fn once(&self, turn: u64) -> String {
        let settings = self.with(|s| s.settings.clone());
        // the app that was closed a second ago (or restarted as administrator) may still hold its ports
        let start = Instant::now();
        while start.elapsed() < Duration::from_secs(3) && FORWARDS.iter().all(|f| listening(f.1)) {
            if !self.wait(turn, Duration::from_millis(300)) {
                return String::new();
            }
        }
        let mine: Vec<_> = FORWARDS.into_iter().filter(|f| !listening(f.1)).collect();
        let mut tunnel = match Running::start(&program("ssh.exe"), &forward_args(&settings.to, &mine)) {
            Ok(t) => t,
            Err(e) => return e,
        };
        // up when its first address answers; with every address taken by another program, when it holds
        let start = Instant::now();
        loop {
            if !tunnel.alive() {
                return tunnel.error();
            }
            let ready = mine.first().map_or(start.elapsed() > Duration::from_secs(3), |f| listening(f.1));
            if ready {
                break;
            }
            if start.elapsed() > UP_WITHIN {
                return "no answer".into();
            }
            if !self.wait(turn, LOOK) {
                return String::new();
            }
        }
        let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs());
        self.with(|s| if s.turn == turn { (s.up_since, s.ours, s.error) = (Some(now), mine.iter().map(|f| f.1).collect(), String::new()) });
        let mut lent = None;
        if !settings.share.is_empty() {
            let out = lend(&settings);
            self.with(|s| if s.turn == turn { (s.shared, s.share_error) = (out.is_ok(), out.as_ref().err().cloned().unwrap_or_default()) });
            lent = out.ok();
        }
        let mut end = String::new();
        while self.wait(turn, RECHECK) {
            if !tunnel.alive() {
                end = tunnel.error();
                break;
            }
            // an address another program held is free again, or a lent folder stopped: a new connection takes it back
            if FORWARDS.iter().any(|f| !mine.contains(f) && !listening(f.1)) || lent.as_mut().is_some_and(|l| l.parts.iter_mut().any(|p| !p.alive())) {
                break;
            }
        }
        if let Some(l) = lent {
            give_back(&settings, l);
        }
        end
    }

    fn status(&self, host: &str) -> Value {
        let (settings, wanted, since, ours, error, shared, share_error) = self.with(|s| {
            (s.settings.clone(), s.wanted, s.up_since, s.ours.clone(), s.error.clone(), s.shared, s.share_error.clone())
        });
        let looks: Vec<_> = FORWARDS.map(|f| thread::spawn(move || listening(f.1))).into_iter().collect();
        let ports: Vec<Value> = FORWARDS.iter().zip(looks)
            .map(|(f, l)| json!({"name": f.0, "here": f.1, "there": f.2, "open": l.join().unwrap_or(false), "ours": ours.contains(&f.1)})).collect();
        json!({"to": settings.to, "suggested": host, "auto": settings.auto, "wanted": wanted, "since": since, "error": error, "ports": ports,
               "share": {"possible": lender().is_some(), "dir": settings.share, "up": shared, "error": share_error}})
    }

    /// A request of the page (op "ssh"); `host`: the Hub's machine, `folders`: the ones picked in this app's dialog.
    pub fn answer(&self, msg: &Value, host: &str, folders: &[String]) -> Result<Value, String> {
        let text = |k: &str| msg[k].as_str().unwrap_or_default();
        match text("do") {
            "status" => {}
            "set" => {
                let old = self.with(|s| s.settings.clone());
                let mut new = old.clone();
                if let Some(to) = msg["to"].as_str() {
                    if !target_ok(to.trim()) {
                        return Err("user@host, or a name of the ssh configuration".into());
                    }
                    new.to = to.trim().into();
                }
                if let Some(auto) = msg["auto"].as_bool() {
                    new.auto = auto;
                }
                if let Some(dir) = msg["share"].as_str() {
                    if !dir.is_empty() && !folders.iter().any(|f| f == dir) {
                        return Err("folder not chosen here".into());
                    }
                    new.share = dir.into();
                }
                new.save(&self.file)?;
                let again = (&new.to, &new.share) != (&old.to, &old.share);
                if self.with(|s| {
                    s.settings = new;
                    s.wanted && again
                }) {
                    self.connect();
                }
            }
            "connect" => {
                if self.with(|s| s.settings.to.is_empty()) {
                    return Err("no address yet".into());
                }
                self.connect();
            }
            "disconnect" => self.disconnect(),
            "terminal" => {
                let to = self.with(|s| s.settings.to.clone());
                if to.is_empty() {
                    return Err("no address yet".into());
                }
                // cmd /k: the window stays when ssh cannot connect; `to` holds no character cmd reads (target_ok)
                Command::new("cmd.exe").arg("/k").arg(program("ssh.exe")).arg(to).creation_flags(NEW_CONSOLE).spawn().map_err(|e| e.to_string())?;
            }
            "open" => {
                let port = FORWARDS.iter().find(|f| f.0 == text("name")).ok_or("unknown service")?.1;
                crate::hub::browse(&format!("http://127.0.0.1:{port}/"))?;
            }
            "folder" => {
                let dir = self.with(|s| s.settings.share.clone());
                if !Path::new(&dir).is_dir() {
                    return Err("no folder".into());
                }
                Command::new("explorer.exe").arg(dir).spawn().map_err(|e| e.to_string())?;
            }
            _ => return Err("unknown request".into()),
        }
        Ok(self.status(host))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_address_is_never_an_option_nor_a_command() {
        for good in ["kokpit-ubuntu", "me@192.168.1.5", "a.b-c_d@srv.example.org"] {
            assert!(target_ok(good), "{good}");
        }
        for bad in ["", "-oProxyCommand=calc", "me@-oX", "a b", "a&calc", "a|b", "a\"b", "a%PATH%", "a;b", "@h", "u@", "a@b@c", "a^b", ".", "a\nb"] {
            assert!(!target_ok(bad), "{bad:?}");
        }
    }

    #[test]
    fn both_ends_stay_on_the_loopback_and_the_address_comes_last() {
        for args in [forward_args("h", &FORWARDS), lend_args("h", &[SHARE, CONTEXT])] {
            assert_eq!(args.last().map(String::as_str), Some("h"));
            for pair in args.windows(2).filter(|w| w[0] == "-L" || w[0] == "-R") {
                assert_eq!(pair[1].matches("127.0.0.1:").count(), 2, "{}", pair[1]);
            }
            assert!(args.contains(&"BatchMode=yes".to_string()) && !args.iter().any(|a| a.contains("StrictHostKeyChecking")));
        }
    }

    #[test]
    fn settings_are_kept_and_a_bad_file_starts_nothing() {
        let file = env::temp_dir().join(format!("kokpit-link-{}.json", std::process::id()));
        let s = Settings { to: "me@h".into(), auto: true, share: "C:\\x".into() };
        s.save(&file).unwrap();
        assert_eq!(Settings::read(&file), s);
        fs::write(&file, r#"{"to":"-oProxyCommand=calc","auto":true}"#).unwrap();
        assert_eq!(Settings::read(&file), Settings::default());
        let link = Link::new(file.clone());
        assert!(link.answer(&json!({"do": "connect"}), "h", &[]).is_err());
        assert!(link.answer(&json!({"do": "set", "share": "C:\\Windows"}), "h", &[]).is_err());
        assert!(link.answer(&json!({"do": "open", "name": "calc"}), "h", &[]).is_err());
        assert_eq!(link.answer(&json!({"do": "set", "to": " me@h ", "auto": true}), "h", &[]).unwrap()["to"], "me@h");
        let _ = fs::remove_file(file);
    }

    #[test]
    fn a_failed_connection_says_why_and_a_disconnect_stops_the_tries() {
        let file = env::temp_dir().join(format!("kokpit-link2-{}.json", std::process::id()));
        Settings { to: "nobody@kokpit-test.invalid".into(), ..Settings::default() }.save(&file).unwrap();
        let link = Link::new(file.clone());
        link.answer(&json!({"do": "connect"}), "", &[]).unwrap();
        let start = Instant::now();
        let mut s = link.status("");
        while s["error"] == "" && start.elapsed() < Duration::from_secs(15) {
            thread::sleep(LOOK);
            s = link.status("");
        }
        assert!(s["error"].as_str().unwrap().contains("kokpit-test.invalid") && s["since"].is_null() && s["wanted"] == true, "{s}");
        assert_eq!(link.answer(&json!({"do": "disconnect"}), "", &[]).unwrap()["wanted"], false);
        let _ = fs::remove_file(file);
    }
}
