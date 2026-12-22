//! Runs a harness of this computer (Claude Code or Codex) on a model of the Hub's server, in a folder chosen here.
//! The Hub's page asks through `window.ipc` (main.rs lets only the Hub's own address through); the limits stay on this
//! side: only these two programs, only a folder the person picked in this app's own dialog, the model by name, the
//! instructions on stdin (never on a command line). Every line the harness prints goes back to the page as it is.
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    env, fs,
    io::{BufRead, BufReader, Write},
    os::windows::process::CommandExt,
    path::PathBuf,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
    thread,
};

/// (program on the PATH, name shown): the harnesses this app can run here.
pub const HARNESSES: [(&str, &str); 2] = [("claude", "Claude Code"), ("codex", "Codex")];
const NO_WINDOW: u32 = 0x0800_0000;
// shortcut: the models are those of the Ollama on the Hub's own machine; a model served elsewhere needs its address
const OLLAMA_PORT: u16 = 11434;
const LINE_MAX: usize = 256 * 1024;
const RUNS_MAX: usize = 4;

/// The program file of a harness: its .exe on the PATH, or the .cmd npm installs.
pub fn program(id: &str) -> Option<PathBuf> {
    let path = env::var_os("PATH")?;
    ["exe", "cmd"].iter().find_map(|ext| env::split_paths(&path).map(|d| d.join(format!("{id}.{ext}"))).find(|p| p.is_file()))
}

fn name_ok(s: &str, max: usize, extra: &str) -> bool {
    !s.is_empty() && s.len() <= max && !s.starts_with('-') && s.chars().all(|c| c.is_ascii_alphanumeric() || extra.contains(c))
}

/// The command line of a run, never with the instructions in it. No quote nor % in it: a .cmd goes through cmd.exe.
/// `full` ("Allow everything"): no permission asked and no sandbox; otherwise edits in its folder only.
pub fn args(harness: &str, model: &str, full: bool) -> Option<Vec<&'static str>> {
    name_ok(model, 120, "._:/-").then_some(())?;
    match harness {
        "claude" => {
            let mode: &[&'static str] = if full { &["--dangerously-skip-permissions"] } else { &["--permission-mode", "acceptEdits"] };
            Some([&["-p", "--output-format", "stream-json", "--verbose"][..], mode, &["--setting-sources", "project", "--model"]].concat())
        }
        "codex" => {
            let sandbox: &[&'static str] = if full { &["--sandbox", "danger-full-access"] }
                                           else { &["--sandbox", "workspace-write", "-c", "windows.sandbox=unelevated"] };
            Some([&["exec", "--oss", "--local-provider", "ollama", "--json", "--skip-git-repo-check", "--ephemeral",
                    "--ignore-user-config", "--ignore-rules", "-c", "approval_policy=never"][..], sandbox, &["-m"]].concat())
        }
        _ => None,
    }
}

/// What points the harness at the server's models instead of its maker's cloud.
fn point_at(cmd: &mut Command, harness: &str, model: &str, host: &str) {
    let base = format!("http://{host}:{OLLAMA_PORT}");
    if harness == "claude" {
        cmd.env("ANTHROPIC_BASE_URL", &base).env("ANTHROPIC_AUTH_TOKEN", "ollama").env("ANTHROPIC_DEFAULT_HAIKU_MODEL", model)
            .env("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1").env_remove("ANTHROPIC_API_KEY").env_remove("CLAUDE_CODE_OAUTH_TOKEN");
    } else {
        cmd.env("CODEX_OSS_BASE_URL", format!("{base}/v1"));
    }
}

pub struct Runner {
    file: PathBuf,
    folders: Vec<String>,
    runs: Arc<Mutex<HashMap<String, u32>>>,
    link: Option<crate::ssh::Link>,
}

impl Runner {
    /// `file` keeps the folders picked here, one per line.
    /// `link` keeps the settings of the SSH link (ssh.rs), which starts here when it is automatic; none: no such link.
    pub fn new(file: PathBuf, link: Option<PathBuf>) -> Self {
        // a file saved by Notepad or PowerShell starts with a BOM, which no folder name has
        let text = fs::read_to_string(&file).unwrap_or_default();
        let folders = text.trim_start_matches('\u{feff}').lines().map(str::trim).filter(|l| !l.is_empty()).map(String::from).collect();
        Self { file, folders, runs: Arc::default(), link: link.map(crate::ssh::Link::new) }
    }

    /// The app closes.
    pub fn close(&self) {
        if let Some(link) = &self.link {
            link.close();
        }
    }

    /// One message of the page; `send` hands an answer back to it. `host` is the Hub's machine.
    pub fn handle<S: Fn(Value) + Send + Clone + 'static>(&mut self, msg: &Value, parent: &tao::window::Window, host: Option<String>, send: S) {
        let id = msg["id"].as_str().filter(|i| name_ok(i, 64, "-_")).unwrap_or_default().to_string();
        if id.is_empty() {
            return;
        }
        match msg["op"].as_str().unwrap_or_default() {
            "folders" => send(json!({"id": id, "kind": "folders", "folders": self.folders})),
            "pick" => {
                let path = rfd::FileDialog::new().set_parent(parent).pick_folder().map(|p| p.display().to_string());
                if let Some(p) = path.as_ref().filter(|p| !self.folders.contains(p)) {
                    self.folders.insert(0, p.clone());
                    if let Some(dir) = self.file.parent() {
                        let _ = fs::create_dir_all(dir);
                    }
                    let _ = fs::write(&self.file, self.folders.join("\n"));
                }
                send(json!({"id": id, "kind": "folders", "folders": self.folders, "path": path}))
            }
            // this computer for the Machines page (pc.rs): a few seconds of PowerShell, away from the window's thread
            "pcinfo" => {
                thread::spawn(move || send(json!({"id": id, "kind": "reply", "ok": crate::pc::info()})));
            }
            "run" => {
                if let Err(e) = self.run(&id, msg, host, send.clone()) {
                    send(json!({"id": id, "kind": "end", "code": -1, "error": e}));
                }
            }
            // a synced folder's files (files.rs): only in a folder picked here, away from the window's thread
            "scan" | "read" | "write" | "move" => {
                let Some(dir) = msg["dir"].as_str().filter(|d| self.folders.iter().any(|f| f == d)).map(String::from) else {
                    return send(json!({"id": id, "kind": "reply", "error": "folder not chosen here"}));
                };
                let (op, msg) = (msg["op"].as_str().unwrap_or_default().to_string(), msg.clone());
                thread::spawn(move || {
                    send(match crate::files::handle(&op, &dir, &msg) {
                        Ok(v) => json!({"id": id, "kind": "reply", "ok": v}),
                        Err(e) => json!({"id": id, "kind": "reply", "error": e}),
                    })
                });
            }
            // the Connectors page (hub.rs): a sign-in page in the browser, its return caught here, Claude Code's files
            "open" | "catch" | "claude" => {
                let (op, msg) = (msg["op"].as_str().unwrap_or_default().to_string(), msg.clone());
                thread::spawn(move || {
                    let arg = |k: &str| msg[k].as_str().unwrap_or_default().to_string();
                    let out = match op.as_str() {
                        "open" => crate::hub::open(&arg("url")),
                        "catch" => crate::hub::catch(&arg("redirect")),
                        _ => crate::hub::claude(),
                    };
                    send(match out {
                        Ok(v) => json!({"id": id, "kind": "reply", "ok": v}),
                        Err(e) => json!({"id": id, "kind": "reply", "error": e}),
                    })
                });
            }
            // the SSH link (ssh.rs) and VS Code's list of models (vscode.rs): files and network, away from the window's thread
            "ssh" | "vscode" => {
                let Some(link) = self.link.as_ref().map(crate::ssh::Link::handle) else { return };
                let (msg, folders) = (msg.clone(), self.folders.clone());
                thread::spawn(move || {
                    send(match if msg["op"] == "ssh" { link.answer(&msg, &host.unwrap_or_default(), &folders) } else { crate::vscode::apply(&msg) } {
                        Ok(v) => json!({"id": id, "kind": "reply", "ok": v}),
                        Err(e) => json!({"id": id, "kind": "reply", "error": e}),
                    })
                });
            }
            "stop" => {
                if let Some(pid) = self.runs.lock().ok().and_then(|r| r.get(&id).copied()) {
                    // the whole tree: an npm .cmd starts node, which starts the harness
                    let _ = Command::new("taskkill").args(["/PID", &pid.to_string(), "/T", "/F"]).creation_flags(NO_WINDOW)
                        .stdout(Stdio::null()).stderr(Stdio::null()).status();
                }
            }
            _ => {}
        }
    }

    fn run<S: Fn(Value) + Send + Clone + 'static>(&self, id: &str, msg: &Value, host: Option<String>, send: S) -> Result<(), String> {
        let (harness, model) = (msg["harness"].as_str().unwrap_or_default(), msg["model"].as_str().unwrap_or_default());
        let dir = msg["dir"].as_str().filter(|d| self.folders.iter().any(|f| f == d)).ok_or("folder not chosen here")?;
        let fixed = args(harness, model, msg["full"].as_bool().unwrap_or(false)).ok_or("unknown harness or model")?;
        let host = host.ok_or("no server")?;
        let exe = program(harness).ok_or("harness not installed")?;
        if self.runs.lock().map(|r| r.len() >= RUNS_MAX || r.contains_key(id)).unwrap_or(true) {
            return Err("too many runs".into());
        }
        let mut cmd = Command::new(exe);
        cmd.args(fixed).arg(model).current_dir(dir).creation_flags(NO_WINDOW)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        point_at(&mut cmd, harness, model, &host);
        let mut child = cmd.spawn().map_err(|e| e.to_string())?;
        if let Ok(mut r) = self.runs.lock() {
            r.insert(id.to_string(), child.id());
        }
        send(json!({"id": id, "kind": "start"}));
        let prompt = msg["prompt"].as_str().unwrap_or_default().to_string();
        let mut stdin = child.stdin.take().ok_or("no stdin")?;
        thread::spawn(move || {
            let _ = stdin.write_all(prompt.as_bytes());
        });
        let lines = |stream: Box<dyn std::io::Read + Send>, kind: &'static str, id: String, send: S| {
            thread::spawn(move || {
                for line in BufReader::new(stream).lines().map_while(Result::ok) {
                    let text: String = line.chars().take(LINE_MAX).collect();
                    send(json!({"id": id, "kind": kind, "text": text}));
                }
            })
        };
        let err = lines(Box::new(child.stderr.take().ok_or("no stderr")?), "err", id.to_string(), send.clone());
        let out = lines(Box::new(child.stdout.take().ok_or("no stdout")?), "out", id.to_string(), send.clone());
        let (runs, id) = (self.runs.clone(), id.to_string());
        thread::spawn(move || {
            let (_, _) = (out.join(), err.join());
            let code = child.wait().ok().and_then(|s| s.code()).unwrap_or(-1);
            if let Ok(mut r) = runs.lock() {
                r.remove(&id);
            }
            send(json!({"id": id, "kind": "end", "code": code}));
        });
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_known_harnesses_and_plain_model_names() {
        assert!(args("claude", "gpt-oss:120b", false).is_some() && args("codex", "huihui_ai/gemma-4-abliterated:31b", false).is_some());
        for bad in ["", "-x", "a b", "a\"b", "a%PATH%", "a&calc", &"m".repeat(121)] {
            assert!(args("claude", bad, false).is_none(), "{bad}");
        }
        assert!(args("powershell", "gpt-oss:120b", true).is_none());
        // a .cmd harness goes through cmd.exe: nothing it would read as quotes or variables
        for (h, full) in [("claude", false), ("codex", false), ("claude", true), ("codex", true)] {
            assert!(args(h, "m", full).unwrap().iter().all(|a| !a.contains(['"', '%', '&', '|', '^'])));
        }
        // "Allow everything": no permission asked, no sandbox; the model name still comes last
        let claude = args("claude", "m", true).unwrap();
        assert!(claude.contains(&"--dangerously-skip-permissions") && !claude.contains(&"acceptEdits") && claude.last() == Some(&"--model"));
        let codex = args("codex", "m", true).unwrap();
        assert!(codex.contains(&"danger-full-access") && !codex.contains(&"workspace-write") && codex.last() == Some(&"-m"));
        assert!(args("codex", "m", false).unwrap().contains(&"workspace-write"));
    }

    #[test]
    fn a_run_needs_a_folder_picked_here() {
        let r = Runner { file: PathBuf::new(), folders: vec!["C:\\work".into()], runs: Arc::default(), link: None };
        let msg = json!({"id": "a1", "op": "run", "harness": "claude", "model": "m", "dir": "C:\\Windows", "prompt": "x"});
        assert_eq!(r.run("a1", &msg, Some("host".into()), |_| {}), Err("folder not chosen here".into()));
    }

    #[test]
    fn the_folders_file_may_start_with_a_bom() {
        let file = env::temp_dir().join(format!("kokpit-folders-{}.txt", std::process::id()));
        fs::write(&file, "\u{feff}C:\\work\r\n\r\nD:\\b\r\n").unwrap();
        assert_eq!(Runner::new(file.clone(), None).folders, ["C:\\work", "D:\\b"]);
        let _ = fs::remove_file(file);
    }
}
