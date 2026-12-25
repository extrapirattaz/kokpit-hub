//! `kokpit`: the Hub in a terminal.
//!
//!   kokpit                     a menu, like `ollama`: a coding tool, then a model, and the tool opens on it
//!   kokpit launch [TOOL]       the same without the menu
//!   kokpit watch [SESSION]     what an agent does, live, and a line to write to it
//!   kokpit anything-else       the Hub's own commands (server/maxxing/cli.py), unchanged
//!
//! A tool opened here is the real one, with its own interface. Only its model is chosen for it: this machine's, never a
//! cloud one, with the context the Hub gives that model.

mod models;
mod tools;
mod watch;

use std::io::IsTerminal;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};

use dialoguer::{theme::ColorfulTheme, FuzzySelect};
use serde_json::{json, Value};

pub type Res<T> = Result<T, String>;

const HELP: &str = "\
kokpit                       menu
kokpit launch [TOOL]         open a coding tool on a local model / ouvrir un outil sur un modèle local
    --model MODEL            ollama/NAME, delta/ENGINE/NAME, or just NAME
    --dir FOLDER             where it works (default: here)
    --session ID             the tool, model and folder of a conversation of the Hub
    --list [--json]          the tools and models of this machine
    --print                  show what would run, run nothing
    -- ARGS...               given to the tool as they are
kokpit watch [SESSION]       follow an agent live, write to it / suivre un agent en direct, lui écrire
    --once                   what was said so far, then stop
";

/// French on a French machine, English elsewhere.
pub fn tr(fr: &'static str, en: &'static str) -> &'static str {
    let lang = ["LC_ALL", "LC_MESSAGES", "LANG"].iter().find_map(|k| std::env::var(k).ok().filter(|v| !v.is_empty()));
    if lang.is_some_and(|l| l.starts_with("fr")) { fr } else { en }
}

pub fn home() -> PathBuf {
    std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| "/".into())
}

/// The Hub's Python command line, next to this program or where the installer puts it.
pub fn hub_command() -> Res<PathBuf> {
    let beside = std::env::current_exe().ok().and_then(|p| p.parent().map(|d| d.join("maxxing")));
    [beside, Some(home().join(".local/bin/maxxing")), Some("/usr/local/bin/maxxing".into())]
        .into_iter().flatten().find(|p| p.is_file())
        .ok_or_else(|| tr("le Hub n'est pas installé sur cette machine", "the Hub is not installed on this machine").into())
}

/// The Hub's state folder: the environment, else the one its installer wrote in the `maxxing` command.
pub fn state() -> PathBuf {
    if let Some(p) = std::env::var_os("MAXXING_STATE").filter(|p| !p.is_empty()) {
        return p.into();
    }
    let wrapper = hub_command().ok().and_then(|p| std::fs::read(p).ok()).unwrap_or_default();
    String::from_utf8_lossy(&wrapper).lines().find_map(|l| l.strip_prefix("export MAXXING_STATE="))
        .map(|v| v.replace('\\', "").trim_matches(['\'', '"']).into())
        .unwrap_or_else(|| "/var/lib/claude-maxxing".into())
}

pub fn read_json(p: &Path) -> Value {
    std::fs::read(p).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null)
}

#[derive(Default)]
struct Launch {
    tool: Option<String>,
    model: Option<String>,
    dir: Option<PathBuf>,
    session: Option<String>,
    own: Option<PathBuf>, // where the tool's files go, instead of <state>/native/<tool>
    list: bool,
    json: bool,
    print: bool,
    extra: Vec<String>,
}

fn parse(args: &[String]) -> Res<Launch> {
    let mut l = Launch::default();
    let mut it = args.iter();
    while let Some(a) = it.next() {
        let mut value = || it.next().cloned().ok_or(format!("{a}: {}", tr("valeur manquante", "missing value")));
        match a.as_str() {
            "--model" => l.model = Some(value()?),
            "--dir" => l.dir = Some(value()?.into()),
            "--session" => l.session = Some(value()?),
            "--own" => l.own = Some(value()?.into()),
            "--list" => l.list = true,
            "--json" => l.json = true,
            "--print" => l.print = true,
            "--" => l.extra = it.by_ref().cloned().collect(),
            x if !x.starts_with('-') && l.tool.is_none() => l.tool = Some(x.into()),
            x => return Err(format!("{}: {x}\n\n{HELP}", tr("option inconnue", "unknown option"))),
        }
    }
    Ok(l)
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let done = match args.first().map(String::as_str) {
        None if std::io::stdin().is_terminal() && std::io::stdout().is_terminal() => menu(),
        Some("launch") if args[1..].iter().take_while(|a| *a != "--").any(|a| a == "--help" || a == "-h") => {
            print!("{HELP}");
            Ok(())
        }
        Some("launch") => parse(&args[1..]).and_then(launch),
        Some("watch") => watch::run(&args[1..]),
        Some("--help" | "-h" | "help") | None => {
            println!("{HELP}");
            hub(&["--help".into()])
        }
        _ => hub(&args),
    };
    match done {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("kokpit: {e}");
            if std::env::var_os("MAXXING_TERMINAL").is_some() && std::io::stdin().is_terminal() {
                eprintln!("{}", tr("Entrée pour fermer", "Enter to close")); // the Hub's drawer closes with the program
                let _ = std::io::stdin().read_line(&mut String::new());
            }
            ExitCode::FAILURE
        }
    }
}

/// Becomes the Hub's own command line.
fn hub(args: &[String]) -> Res<()> {
    let p = hub_command()?;
    Err(format!("{}: {}", p.display(), Command::new(&p).args(args).exec()))
}

/// One choice in a list, typed to filter; None when the person leaves (Esc).
pub fn pick(title: &str, items: &[String], first: usize) -> Res<Option<usize>> {
    FuzzySelect::with_theme(&ColorfulTheme::default()).with_prompt(title).items(items).default(first.min(items.len().saturating_sub(1)))
        .interact_opt().map_err(|e| e.to_string())
}

fn menu() -> Res<()> {
    let state = state();
    let last = read_json(&state.join("native/last.json"));
    let mut found: Vec<(&tools::Tool, bool)> = tools::TOOLS.iter().map(|t| (t, t.find(&state).is_some())).collect();
    found.sort_by_key(|(_, here)| !here);
    let mut items: Vec<String> = found.iter()
        .map(|(t, here)| format!("{:<18}{}", t.label, if *here { "" } else { tr("à installer", "not installed") })).collect();
    items.push(tr("Suivre un agent en direct", "Follow an agent live").into());
    items.push(tr("Toutes les commandes et réglages du Hub", "Every command and setting of the Hub").into());
    let first = found.iter().position(|(t, _)| last["tool"] == t.id).unwrap_or(0);
    match pick("Kokpit", &items, first)? {
        None => Ok(()),
        Some(i) if i < found.len() => launch(Launch { tool: Some(found[i].0.id.into()), ..Default::default() }),
        Some(i) if i == found.len() => watch::run(&[]),
        Some(_) => hub(&["--help".into()]),
    }
}

fn launch(mut l: Launch) -> Res<()> {
    let state = state();
    if l.list {
        return list(&state, l.json);
    }
    let mut resume = None;
    if let Some(s) = &l.session {
        let s = watch::find(&state, s)?;
        l.tool = l.tool.or_else(|| s.engine.clone());
        l.model = l.model.or_else(|| s.model.clone().filter(|m| m.contains('/')));
        l.dir = l.dir.or_else(|| s.cwd.clone().filter(|d| d.is_dir()));
        resume = s.thread.filter(|_| l.tool == s.engine).and_then(|t| watch::transcript(&state, t));
    }
    let asks = std::io::stdin().is_terminal() && std::io::stdout().is_terminal();
    let tool = match &l.tool {
        Some(t) => tools::named(t)?,
        None if asks => return menu(),
        None => return Err(tr("quel outil ? voir `kokpit launch --list`", "which tool? see `kokpit launch --list`").into()),
    };
    let exe = match tool.find(&state) {
        Some(e) => e,
        None if l.print => PathBuf::new(), // for a tool of another computer (server: pc_run.screen)
        None => install(tool, &state, asks)?,
    };
    let all = models::list();
    let last = read_json(&state.join("native/last.json"));
    let model = match &l.model {
        Some(m) => models::named(&all, m)?,
        None if all.is_empty() => return Err(tr("aucun serveur de modèles ne répond sur cette machine", "no model server answers on this machine").into()),
        None if asks => {
            let first = all.iter().position(|m| last["model"] == m.id()).unwrap_or(0);
            match pick(&format!("{} · {}", tool.label, tr("modèle", "model")), &all.iter().map(models::Model::line).collect::<Vec<_>>(), first)? {
                Some(i) => &all[i],
                None => return Ok(()),
            }
        }
        None => return Err(tr("quel modèle ? voir `kokpit launch --list`", "which model? see `kokpit launch --list`").into()),
    };
    let dir = l.dir.map_or_else(std::env::current_dir, |d| d.canonicalize()).map_err(|e| e.to_string())?;
    if !dir.is_dir() {
        return Err(format!("{}: {}", dir.display(), tr("ce n'est pas un dossier", "not a folder")));
    }
    let window = models::told(&models::choice(&state, &model.id()), model.window(), tool.margin);
    let own = l.own.unwrap_or_else(|| state.join("native").join(tool.id));
    let mut run = tool.prepare(model, window, &own, resume.as_ref())?;
    run.extend(l.extra);
    if l.print {
        let env: serde_json::Map<_, _> = run.env.iter().map(|(k, v)| (k.clone(), json!(v))).collect();
        println!("{:#}", json!({"program": exe, "args": run.args, "env": env, "dir": dir, "model": model.id(), "server": model.base, "context": window}));
        return Ok(());
    }
    tools::save(&state.join("native/last.json"), &json!({"tool": tool.id, "model": model.id()}).to_string())?;
    let size = window.map_or(String::new(), |w| format!(" · {w} tokens"));
    println!("{} · {}{size}", tool.label, model.id());
    if tool.id == "deepseek-harness" && ["MAXXING_TERMINAL", "SSH_CONNECTION"].iter().any(|k| std::env::var_os(k).is_some()) {
        println!("{}", tr("Son interface est une page de cette machine. D'un autre ordinateur : ssh -L PORT:127.0.0.1:PORT CETTE-MACHINE, puis l'adresse affichée.",
            "Its interface is a page on this machine. From another computer: ssh -L PORT:127.0.0.1:PORT THIS-MACHINE, then the address shown."));
    }
    Err(format!("{}: {}", exe.display(), tools::command(&exe, &run, &state, &dir).exec()))
}

fn install(tool: &tools::Tool, state: &Path, asks: bool) -> Res<PathBuf> {
    let missing = format!("{} {}", tool.label, tr("n'est pas installé", "is not installed"));
    let Some(engine) = tool.engine.filter(|_| asks) else { return Err(missing) };
    let q = format!("{missing}. {}", tr("L'installer ?", "Install it?"));
    if pick(&q, &[tr("Oui", "Yes").into(), tr("Non", "No").into()], 0)? != Some(0) {
        return Err(missing);
    }
    let ok = Command::new(hub_command()?).args(["engines", "install", engine]).status().is_ok_and(|s| s.success());
    tool.find(state).filter(|_| ok).ok_or_else(|| tr("l'installation a échoué", "the installation failed").into())
}

fn list(state: &Path, as_json: bool) -> Res<()> {
    let all = models::list();
    if as_json {
        let tools: Vec<Value> = tools::TOOLS.iter().map(|t| json!({"id": t.id, "label": t.label, "installed": t.find(state).is_some()})).collect();
        let models: Vec<Value> = all.iter().map(|m| json!({"id": m.id(), "context": m.declared})).collect();
        println!("{:#}", json!({"tools": tools, "models": models}));
        return Ok(());
    }
    for t in tools::TOOLS {
        println!("{:<18}{:<18}{}", t.id, t.label, t.find(state).map_or(tr("à installer", "not installed").into(), |p| p.display().to_string()));
    }
    println!();
    all.iter().for_each(|m| println!("{}", m.line()));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_follows_the_double_dash_goes_to_the_tool_untouched() {
        let l = parse(&["codex", "--model", "ollama/x", "--", "--model", "y", "--print"].map(String::from)).unwrap();
        assert_eq!((l.tool.as_deref(), l.model.as_deref(), l.print), (Some("codex"), Some("ollama/x"), false));
        assert_eq!(l.extra, ["--model", "y", "--print"]);
        assert!(parse(&["--model".into()]).is_err() && parse(&["--nope".into()]).is_err() && parse(&["a".into(), "b".into()]).is_err());
    }
}
