//! An agent's work, live: its conversation file is read as it grows. Reading only: the agent is never slowed or
//! changed. A line typed here goes to it through the Hub, as if written in its conversation.

use std::io::{BufRead, IsTerminal, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use serde_json::Value;

use crate::{hub_command, pick, read_json, tr, Res};

const OFFERED: usize = 200;

pub struct Session {
    pub id: String,
    title: String,
    state: String,
    updated: f64,
    pub engine: Option<String>,
    pub model: Option<String>,
    pub thread: Option<String>,
    pub cwd: Option<PathBuf>,
    log: PathBuf,
}

fn load(file: &Path) -> Option<Session> {
    let d = read_json(file);
    let text = |k: &str| d[k].as_str().filter(|s| !s.is_empty()).map(String::from);
    Some(Session {
        id: text("id")?, title: text("title").unwrap_or_default(), state: text("state").unwrap_or_default(), updated: d["updated"].as_f64().unwrap_or(0.0),
        engine: text("engine_choice"), model: text("model"), thread: text("csid"), cwd: None, log: file.with_extension("log"),
    })
}

/// Claude Code's folder for the Hub and the conversation in it, when it is there (config.py claude_dir).
pub fn transcript(state: &Path, thread: String) -> Option<(PathBuf, String)> {
    let own = read_json(&state.join("config.json"))["claude_dir"].as_str().filter(|d| !d.is_empty()).map(PathBuf::from);
    let folder = own.or_else(|| std::env::var_os("CLAUDE_CONFIG_DIR").map(PathBuf::from)).unwrap_or_else(|| crate::home().join(".claude"));
    let file = format!("{thread}.jsonl");
    std::fs::read_dir(folder.join("projects")).ok()?.flatten().any(|p| p.path().join(&file).is_file()).then_some((folder, thread))
}

fn all(state: &Path) -> Vec<Session> {
    let files = std::fs::read_dir(state.join("sessions")).into_iter().flatten().flatten().map(|f| f.path());
    let mut out: Vec<Session> = files.filter(|p| p.extension().is_some_and(|x| x == "json")).filter_map(|p| load(&p)).collect();
    out.sort_by(|a, b| b.updated.total_cmp(&a.updated));
    out
}

pub fn find(state: &Path, start: &str) -> Res<Session> {
    let mut near: Vec<Session> = all(state).into_iter().filter(|s| !start.is_empty() && s.id.starts_with(start)).collect();
    if near.len() > 1 {
        return Err(format!("{start}: {}", tr("plusieurs conversations commencent ainsi", "several conversations start this way")));
    }
    let mut s = near.pop().ok_or_else(|| format!("{start}: {}", tr("conversation introuvable", "no such conversation")))?;
    let usual = || read_json(&state.join("config.json"))["engine"].as_str().unwrap_or("claude-code").to_owned();
    s.engine = Some(s.engine.unwrap_or_else(usual));
    // the folder it works in is said at the start of each turn
    s.cwd = std::fs::File::open(&s.log).ok().and_then(|f| {
        std::io::BufReader::new(f).lines().map_while(Result::ok).filter(|l| l.contains("\"init\""))
            .filter_map(|l| serde_json::from_str::<Value>(&l).ok()).filter_map(|e| e["cwd"].as_str().map(PathBuf::from)).last()
    });
    Ok(s)
}

pub fn run(args: &[String]) -> Res<()> {
    let state = crate::state();
    let once = args.iter().any(|a| a == "--once");
    let tty = std::io::stdin().is_terminal() && std::io::stdout().is_terminal();
    let s = match args.iter().find(|a| !a.starts_with("--")) {
        Some(id) => find(&state, id)?,
        None if tty => {
            let list: Vec<Session> = all(&state).into_iter().take(OFFERED).collect();
            if list.is_empty() {
                return Err(tr("aucune conversation dans le Hub", "no conversation in the Hub").into());
            }
            let short = |s: &Session| s.id.chars().take(8).collect::<String>();
            let lines: Vec<String> = list.iter()
                .map(|s| format!("{}  {:<9}{}  [{}]", short(s), s.state, cut(&s.title, 80), s.engine.as_deref().unwrap_or("claude-code"))).collect();
            match pick(tr("Quel agent ?", "Which agent?"), &lines, 0)?.and_then(|i| list.into_iter().nth(i)) {
                Some(s) => s,
                None => return Ok(()),
            }
        }
        None => return Err(tr("quelle conversation ? voir `kokpit sessions list`", "which conversation? see `kokpit sessions list`").into()),
    };
    println!("{} · {} · {}", plain(&s.title), s.engine.as_deref().unwrap_or("claude-code"), s.model.as_deref().unwrap_or("-"));
    if tty && !once {
        println!("{}", dim(tr("Écris une ligne pour lui parler, Ctrl+C pour quitter (l'agent continue).", "Type a line to talk to it, Ctrl+C to leave (the agent goes on).")));
        let id = s.id.clone();
        std::thread::spawn(move || std::io::stdin().lines().map_while(Result::ok).filter(|l| !l.trim().is_empty()).for_each(|l| say(&id, &l)));
    }
    follow(&s.log, once)
}

fn say(id: &str, text: &str) {
    let run = |p| Command::new(p).args(["sessions", "send", id, "--", text]).output().map_err(|e| e.to_string());
    let sent = hub_command().and_then(run).and_then(|o| if o.status.success() { Ok(()) } else { Err(String::from_utf8_lossy(&o.stderr).trim().to_owned()) });
    if let Err(e) = sent {
        eprintln!("{}: {}", tr("message non envoyé", "message not sent"), plain(&e));
    }
}

fn follow(log: &Path, once: bool) -> Res<()> {
    let (mut at, mut rest) = (0u64, Vec::new());
    loop {
        let grown = std::fs::metadata(log).map_or(0, |m| m.len());
        if grown < at {
            (at, rest) = (grown, Vec::new()); // made shorter by the Hub's maintenance: what was said is already shown
        }
        if grown > at {
            let mut f = std::fs::File::open(log).map_err(|e| e.to_string())?;
            f.seek(SeekFrom::Start(at)).map_err(|e| e.to_string())?;
            at += f.take(grown - at).read_to_end(&mut rest).map_err(|e| e.to_string())? as u64;
            let whole = rest.iter().rposition(|b| *b == b'\n').map_or(0, |i| i + 1); // a line still being written waits
            let lines: Vec<u8> = rest.drain(..whole).collect();
            let mut out = std::io::stdout().lock();
            for l in lines.split(|b| *b == b'\n') {
                if let Some(t) = serde_json::from_slice(l).ok().as_ref().and_then(show) {
                    if writeln!(out, "{t}").is_err() {
                        return Ok(()); // `| head`
                    }
                }
            }
        }
        if once {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(200));
    }
}

/// What a terminal may print of a text written by a model: no control sequence.
fn plain(s: &str) -> String {
    s.chars().filter(|c| !c.is_control() || matches!(c, '\n' | '\t')).collect()
}

fn dim(s: &str) -> String {
    if std::env::var_os("NO_COLOR").is_none() && std::io::stdout().is_terminal() { format!("\x1b[2m{s}\x1b[0m") } else { s.into() }
}

fn cut(s: &str, most: usize) -> String {
    let s = plain(s.trim());
    if s.chars().count() <= most { s } else { s.chars().take(most).chain(['…']).collect() }
}

/// One event of a conversation as a person reads it; None for what is bookkeeping.
fn show(e: &Value) -> Option<String> {
    let text = |k: &str| e[k].as_str().filter(|s| !s.trim().is_empty());
    Some(match e["type"].as_str()? {
        "mx_user" => format!("\n> {}", plain(text("text")?)),
        "assistant" => format!("\n{}", plain(text("text")?)),
        "thinking" => dim(&cut(text("text")?, 2000)),
        "tool_use" => {
            let what = text("summary").map(String::from).unwrap_or_else(|| e["input"].to_string());
            format!("● {} {}", plain(text("name").unwrap_or("?")), cut(&what, 400))
        }
        "tool_result" => {
            let mark = if e["is_error"] == true { "✗" } else { "└" };
            dim(&format!("  {mark} {}", cut(text("text").unwrap_or("ok"), 800).replace('\n', "\n    ")))
        }
        "note" | "mx_note" => dim(&format!("· {}", cut(text("text")?, 400))),
        "result" => dim(&format!("— {} · {} s", if e["ok"] == true { tr("terminé", "done") } else { tr("arrêté", "stopped") }, e["duration_ms"].as_u64().unwrap_or(0) / 1000)),
        "mx_done" if e["code"].as_i64().is_some_and(|c| c != 0) && e["stopped"] != true && e["timed_out"] != true => tr("✗ le tour a échoué", "✗ the turn failed").into(),
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_model_cannot_drive_the_terminal() {
        let t = show(&json!({"type": "assistant", "text": "a\u{1b}]0;x\u{7}\u{1b}[2Jb\nc"})).unwrap();
        assert!(!t.contains('\u{1b}') && !t.contains('\u{7}') && t.ends_with("b\nc"));
    }

    #[test]
    fn what_a_person_reads_and_what_they_do_not() {
        assert!(show(&json!({"type": "tool_use", "name": "Bash", "input": {"command": "ls"}})).unwrap().contains("ls"));
        assert!(show(&json!({"type": "tool_result", "text": "boom", "is_error": true})).unwrap().contains("✗ boom"));
        assert!(show(&json!({"type": "mx_done", "code": 1})).is_some() && show(&json!({"type": "mx_done", "code": 0})).is_none());
        assert!(show(&json!({"type": "usage"})).is_none() && show(&json!({"type": "assistant", "text": ""})).is_none() && show(&json!([])).is_none());
    }
}
