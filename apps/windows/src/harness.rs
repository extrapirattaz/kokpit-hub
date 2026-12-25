//! The harnesses of this computer, used by the Hub ("Windows harness"): Harness Link (../../link), carried inside this
//! program, keeps one connection to the server, hidden, and ends with the app. The person says yes once per server, in
//! a window of this app that the Hub's page can neither draw nor answer. Only the function that runs programs is
//! allowed there: no screen, no browser, no models of this computer.

use serde_json::{json, Value};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use std::{fs, thread};

/// Empty in a build made without it (build.rs): this function is then not offered.
static PROGRAM: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/harness-link.exe"));
const NO_WINDOW: u32 = 0x0800_0000;
const PAIR_WITHIN: Duration = Duration::from_secs(40);
const ASK: [(&str, &str); 8] = [
    ("en", "Let {server} run harnesses (Claude Code, Codex...) on this computer, for your projects?\n\nThey run commands and change files with your own rights, in any folder. Say yes only if this address is the one of your own server."),
    ("fr", "Autoriser {server} à lancer des harnais (Claude Code, Codex...) sur cet ordinateur, pour vos projets ?\n\nIls exécutent des commandes et modifient des fichiers avec vos propres droits, dans n'importe quel dossier. Ne répondez oui que si cette adresse est bien celle de votre serveur."),
    ("de", "Darf {server} für Ihre Projekte Harnesse (Claude Code, Codex...) auf diesem Computer starten?\n\nSie führen Befehle aus und ändern Dateien mit Ihren eigenen Rechten, in jedem Ordner. Antworten Sie nur mit Ja, wenn dies die Adresse Ihres eigenen Servers ist."),
    ("es", "¿Permitir que {server} ejecute arneses (Claude Code, Codex...) en este ordenador, para sus proyectos?\n\nEjecutan comandos y modifican archivos con sus propios permisos, en cualquier carpeta. Responda que sí solo si esta dirección es la de su propio servidor."),
    ("it", "Consentire a {server} di avviare harness (Claude Code, Codex...) su questo computer, per i tuoi progetti?\n\nEseguono comandi e modificano file con i tuoi stessi diritti, in qualsiasi cartella. Rispondi sì solo se questo indirizzo è quello del tuo server."),
    ("pt", "Permitir que {server} execute harnesses (Claude Code, Codex...) neste computador, para os seus projetos?\n\nExecutam comandos e alteram ficheiros com os seus próprios direitos, em qualquer pasta. Responda sim apenas se este endereço for o do seu próprio servidor."),
    ("ja", "{server} がこのコンピューターで、あなたのプロジェクトのためにハーネス（Claude Code、Codex など）を実行することを許可しますか？\n\nあなたと同じ権限で、どのフォルダーでもコマンドを実行し、ファイルを変更します。このアドレスがご自分のサーバーのものである場合にのみ「はい」を選んでください。"),
    ("zh", "允许 {server} 在这台电脑上为您的项目运行工具（Claude Code、Codex 等）吗？\n\n它们以您本人的权限在任何文件夹中执行命令和修改文件。仅当此地址确实是您自己的服务器时才选择“是”。"),
];

/// This build carries the program.
pub fn here() -> bool {
    !PROGRAM.is_empty()
}

pub struct Harness {
    /// The pairings, a folder per server.
    dir: PathBuf,
    /// The program, the harnesses' own homes and what they need.
    work: PathBuf,
    child: Arc<Mutex<Option<(String, Child)>>>,
}

/// The folder of a server's pairing: `https://my.server:8443` -> `https-my.server-8443`.
fn folder(origin: &str) -> String {
    let mut name = String::new();
    for c in origin.chars() {
        let c = if c.is_ascii_alphanumeric() || c == '.' { c } else { '-' };
        if c != '-' || !name.ends_with('-') {
            name.push(c);
        }
    }
    let name = name.trim_matches(['-', '.']);
    if name.is_empty() || name.chars().all(|c| !c.is_ascii_alphanumeric()) { "server".into() } else { name.into() }
}

impl Harness {
    pub fn new(dir: PathBuf, work: PathBuf) -> Self {
        Self { dir, work, child: Arc::default() }
    }

    /// What a thread of a page's request needs.
    fn handle(&self) -> Self {
        Self { dir: self.dir.clone(), work: self.work.clone(), child: self.child.clone() }
    }

    /// One request of the page: `state` (starts again what was allowed), `pair` with a code of the server, `off`.
    pub fn answer<S: Fn(Value) + Send + 'static>(&self, msg: &Value, parent: &tao::window::Window, origin: Option<String>, send: S) {
        let id = msg["id"].clone();
        let Some(origin) = origin.filter(|_| here()) else {
            return send(json!({"id": id, "kind": "reply", "error": "unsupported"}));
        };
        let (what, code) = (msg["do"].as_str().unwrap_or_default().to_string(), msg["code"].as_str().unwrap_or_default().to_string());
        if what == "pair" && !ask(parent, &origin, msg["lang"].as_str().unwrap_or_default()) {
            return send(json!({"id": id, "kind": "reply", "error": "refused"}));
        }
        let me = self.handle();
        thread::spawn(move || {
            let out = match what.as_str() {
                "state" => me.state(&origin),
                "pair" => me.pair(&origin, &code),
                "off" => me.off(&origin),
                _ => Err("unknown request".into()),
            };
            send(match out {
                Ok(v) => json!({"id": id, "kind": "reply", "ok": v}),
                Err(e) => json!({"id": id, "kind": "reply", "error": e}),
            })
        });
    }

    fn paired(&self, origin: &str) -> String {
        let text = fs::read_to_string(self.dir.join(folder(origin)).join("config.json")).unwrap_or_default();
        let conf: Value = serde_json::from_str(&text).unwrap_or_default();
        conf["device_id"].as_str().unwrap_or_default().to_string()
    }

    fn state(&self, origin: &str) -> Result<Value, String> {
        let device = self.paired(origin);
        if !device.is_empty() && !self.running(origin) {
            self.start(origin, &[])?;
        }
        Ok(json!({"device": device}))
    }

    fn running(&self, origin: &str) -> bool {
        let mut child = self.child.lock().unwrap_or_else(|e| e.into_inner());
        child.as_mut().is_some_and(|(to, c)| to == origin && matches!(c.try_wait(), Ok(None)))
    }

    /// The program beside its work, the one this app carries.
    fn program(&self) -> Result<PathBuf, String> {
        let file = self.work.join("harness-link.exe");
        if fs::read(&file).is_ok_and(|b| b == PROGRAM) {
            return Ok(file);
        }
        fs::create_dir_all(&self.work).and_then(|_| fs::write(&file, PROGRAM)).map_err(|e| format!("{}: {e}", file.display()))?;
        Ok(file)
    }

    fn command(&self, program: &Path, origin: &str) -> Command {
        let mut cmd = Command::new(program);
        cmd.env("HARNESS_LINK_CONFIG_DIR", self.dir.join(folder(origin))).env("HARNESS_LINK_WORK_DIR", &self.work)
            .creation_flags(NO_WINDOW).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
        cmd
    }

    /// Ends the one that runs (one server at a time) and starts it for this server.
    fn start(&self, origin: &str, args: &[&str]) -> Result<(), String> {
        let mut slot = self.child.lock().unwrap_or_else(|e| e.into_inner());
        if let Some((_, mut old)) = slot.take() {
            let _ = old.kill();
            let _ = old.wait();
        }
        let program = self.program()?;
        // said again at each start: these are the only things this app allows
        for change in [&["deny", "screen", "browser", "models", "compute"][..], &["allow", "terminal"]] {
            let ok = self.command(&program, origin).args(change).status().map_err(|e| e.to_string())?.success();
            if !ok {
                return Err("the functions of this computer could not be set".into());
            }
        }
        let child = self.command(&program, origin).args(args).spawn().map_err(|e| e.to_string())?;
        crate::ssh::with_app(&child);
        *slot = Some((origin.to_string(), child));
        Ok(())
    }

    fn pair(&self, origin: &str, code: &str) -> Result<Value, String> {
        if code.is_empty() || code.len() > 64 || !code.chars().all(|c| c.is_ascii_alphanumeric() || c == '-') {
            return Err("bad code".into());
        }
        let _ = fs::remove_file(self.dir.join(folder(origin)).join("config.json"));       // an older pairing of this server
        self.start(origin, &["pair", origin, code])?;
        let begun = Instant::now();
        while begun.elapsed() < PAIR_WITHIN && self.running(origin) {
            let device = self.paired(origin);
            if !device.is_empty() {
                return Ok(json!({"device": device}));
            }
            thread::sleep(Duration::from_millis(200));
        }
        Err("this computer could not reach the server".into())
    }

    fn off(&self, origin: &str) -> Result<Value, String> {
        if let Some((_, mut old)) = self.child.lock().unwrap_or_else(|e| e.into_inner()).take() {
            let _ = old.kill();
            let _ = old.wait();
        }
        match fs::remove_dir_all(self.dir.join(folder(origin))) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e.to_string()),
            _ => Ok(json!({"device": ""})),
        }
    }
}

fn ask(parent: &tao::window::Window, origin: &str, lang: &str) -> bool {
    let text = ASK.iter().find(|(l, _)| *l == lang).unwrap_or(&ASK[0]).1.replace("{server}", origin);
    rfd::MessageDialog::new().set_parent(parent).set_title("Kokpit Hub").set_description(text)
        .set_level(rfd::MessageLevel::Warning).set_buttons(rfd::MessageButtons::YesNo).show() == rfd::MessageDialogResult::Yes
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_server_has_its_own_folder_and_never_leaves_it() {
        assert_eq!(folder("https://my.server:8443"), "https-my.server-8443");
        assert_eq!(folder("http://[::1]:80"), "http-1-80");
        assert!(!folder("https://..").contains("..") || folder("https://..").len() > 2);
        assert_eq!(folder("://.."), "server");
    }

    #[test]
    fn a_pairing_is_read_from_its_server_only() {
        let dir = std::env::temp_dir().join(format!("kokpit-harness-{}", std::process::id()));
        let h = Harness::new(dir.clone(), dir.join("work"));
        let at = dir.join(folder("https://a.b"));
        fs::create_dir_all(&at).unwrap();
        fs::write(at.join("config.json"), r#"{"server":"https://a.b","device_id":"dev_1","token":"x"}"#).unwrap();
        assert_eq!((h.paired("https://a.b"), h.paired("https://c.d")), ("dev_1".into(), String::new()));
        assert!(h.pair("https://a.b", "a b").is_err() && h.paired("https://a.b") == "dev_1");
        assert!(h.off("https://a.b").is_ok() && h.paired("https://a.b").is_empty() && h.off("https://a.b").is_ok());
        let _ = fs::remove_dir_all(dir);
    }
}
