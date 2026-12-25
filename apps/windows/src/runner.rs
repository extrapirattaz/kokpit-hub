//! What the Hub's page asks of this computer through `window.ipc` (main.rs lets only the Hub's own address through):
//! a folder in this app's own dialog, the files of a synced one, the SSH link, VS Code's models. The limits stay on this
//! side: only a folder the person picked here. The harnesses run through harness.rs.
use serde_json::{json, Value};
use std::{fs, path::PathBuf, thread};

fn name_ok(s: &str, max: usize, extra: &str) -> bool {
    !s.is_empty() && s.len() <= max && !s.starts_with('-') && s.chars().all(|c| c.is_ascii_alphanumeric() || extra.contains(c))
}

pub struct Runner {
    file: PathBuf,
    folders: Vec<String>,
    link: Option<crate::ssh::Link>,
}

impl Runner {
    /// `file` keeps the folders picked here, one per line.
    /// `link` keeps the settings of the SSH link (ssh.rs), which starts here when it is automatic; none: no such link.
    pub fn new(file: PathBuf, link: Option<PathBuf>) -> Self {
        // a file saved by Notepad or PowerShell starts with a BOM, which no folder name has
        let text = fs::read_to_string(&file).unwrap_or_default();
        let folders = text.trim_start_matches('\u{feff}').lines().map(str::trim).filter(|l| !l.is_empty()).map(String::from).collect();
        Self { file, folders, link: link.map(crate::ssh::Link::new) }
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
            // the Connectors page (hub.rs): a sign-in page in the browser, its return caught here; the import: Claude Code's and Codex's files
            "open" | "catch" | "claude" => {
                let (op, msg) = (msg["op"].as_str().unwrap_or_default().to_string(), msg.clone());
                thread::spawn(move || {
                    let arg = |k: &str| msg[k].as_str().unwrap_or_default().to_string();
                    let out = match op.as_str() {
                        "open" => crate::hub::open(&arg("url")),
                        "catch" => crate::hub::catch(&arg("redirect")),
                        _ => crate::hub::claude(&arg("skill"), &arg("plugin")),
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
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_folders_file_may_start_with_a_bom() {
        let file = std::env::temp_dir().join(format!("kokpit-folders-{}.txt", std::process::id()));
        fs::write(&file, "\u{feff}C:\\work\r\n\r\nD:\\b\r\n").unwrap();
        assert_eq!(Runner::new(file.clone(), None).folders, ["C:\\work", "D:\\b"]);
        let _ = fs::remove_file(file);
    }
}
