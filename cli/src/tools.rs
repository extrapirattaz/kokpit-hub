//! The coding tools, where each one is, and how each one is told of a model. Nothing of the person's own settings is
//! changed: a tool keeps what it needs for this in <state>/native/<tool>.

use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::json;

use crate::models::Model;
use crate::{tr, Res};

const OPPI: &str = include_str!("../../server/maxxing/assets/oppi.ts");
const KEY: &str = "local"; // the servers of this machine ask for no key, the tools want one

pub struct Tool {
    pub id: &'static str,
    pub label: &'static str,
    pub engine: Option<&'static str>, // the Hub's name for it, when the Hub can install it
    at: &'static str,                 // where the Hub installs it, under <state>/engines
    command: &'static str,            // else on the PATH
    pub margin: u64,                  // what it keeps free before it summarizes (claude_code.py LOCAL_MARGIN)
}

const fn tool(id: &'static str, label: &'static str, engine: Option<&'static str>, at: &'static str, command: &'static str, margin: u64) -> Tool {
    Tool { id, label, engine, at, command, margin }
}

pub const TOOLS: &[Tool] = &[
    tool("claude-code", "Claude Code", None, "", "claude", 13_000),
    tool("codex", "Codex", Some("codex"), "codex/npm/node_modules/@openai/codex-linux-{node}/vendor/{rust}-unknown-linux-musl/bin/codex", "codex", 0),
    tool("copilot", "Copilot", Some("copilot"), "copilot/npm/node_modules/@github/copilot-linux-{node}/copilot", "copilot", 0),
    tool("opencode", "OpenCode", Some("opencode"), "opencode/npm/node_modules/@opencode/cli-linux-{node}/bin/opencode", "opencode", 0),
    tool("qwen", "Qwen Code", Some("qwen"), "qwen/npm/node_modules/.bin/qwen", "qwen", 0),
    tool("pi", "Pi + Oppi", Some("pi"), "pi/npm/node_modules/.bin/pi", "pi", 0),
    tool("deepseek-harness", "DeepSeek Harness", Some("deepseek-harness"), "deepseek-harness/npm/node_modules/.bin/dsh", "dsh", 0),
    tool("vibe", "Mistral Vibe", Some("vibe"), "vibe/venv/bin/vibe", "vibe", 0),
    tool("hermes", "Hermes", None, "", "hermes", 0),
];

pub fn named(id: &str) -> Res<&'static Tool> {
    TOOLS.iter().find(|t| t.id == id || t.command == id)
        .ok_or_else(|| format!("{id}: {} {}", tr("outil inconnu. Outils :", "no such tool. Tools:"), TOOLS.iter().map(|t| t.id).collect::<Vec<_>>().join(", ")))
}

#[derive(Default)]
pub struct Run {
    pub args: Vec<String>,
    pub env: Vec<(String, String)>,
    pub screen: Option<&'static str>, // what opens its own interface, unless one of its commands is asked for
}

impl Run {
    pub fn extend(&mut self, extra: Vec<String>) {
        let command = extra.first().is_some_and(|a| !a.starts_with('-'));
        self.args.extend(self.screen.filter(|_| !command).map(String::from).into_iter().chain(extra));
    }
}

impl Tool {
    pub fn find(&self, state: &Path) -> Option<PathBuf> {
        let node = if cfg!(target_arch = "aarch64") { "arm64" } else { "x64" };
        // OpenCode comes in several builds, for older processors and for musl (engines/opencode.py)
        let build = |more| state.join("engines").join(self.at.replace("{node}", &format!("{node}{more}")).replace("{rust}", std::env::consts::ARCH));
        let own = ["", "-baseline", "-musl", "-baseline-musl"].into_iter().map(build).find(|p| p.is_file());
        if own.is_some() {
            return own;
        }
        let path = std::env::var_os("PATH").unwrap_or_default();
        let found = std::env::split_paths(&path).chain([crate::home().join(".local/bin")]).map(|d| d.join(self.command)).find(|p| p.is_file());
        found
    }

    // shortcut: Pi, Qwen Code and DeepSeek Harness read their model from one file each, written at every launch: two
    // launches in the same second on two models could mix them up. One folder per model if that is ever seen.
    /// The arguments and environment that put this tool on `m`; `own` is the folder it keeps. `resume`: Claude Code's
    /// folder and a conversation in it, continued as a copy: the Hub's own is never written by two programs.
    pub fn prepare(&self, m: &Model, window: Option<u64>, own: &Path, resume: Option<&(PathBuf, String)>) -> Res<Run> {
        std::fs::DirBuilder::new().recursive(true).mode(0o700).create(own).map_err(|e| format!("{}: {e}", own.display()))?;
        let dir = own.to_string_lossy().into_owned();
        let (name, api) = (m.name.as_str(), format!("{}/v1", m.base));
        let size = window.unwrap_or(65_536);
        let answer = (size / 4).min(16_384);
        let mut r = Run::default();
        let mut env = |k: &str, v: &str| r.env.push((k.into(), v.into()));
        let mut args: Vec<String> = Vec::new();
        let mut screen = None;
        match self.id {
            "claude-code" => {
                if !matches!(m.provider, "ollama" | "delta" | "llamacpp" | "dwarfstar") {
                    return Err(tr("Claude Code ne parle pas à ce serveur directement : prends le modèle sous delta/", "Claude Code cannot talk to this server directly: take the model under delta/").into());
                }
                env("ANTHROPIC_BASE_URL", &m.base);
                env("ANTHROPIC_AUTH_TOKEN", KEY);
                env("ANTHROPIC_API_KEY", "");
                for k in ["ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_SMALL_FAST_MODEL"] {
                    env(k, name);
                }
                if window.is_some() {
                    env("CLAUDE_CODE_MAX_CONTEXT_TOKENS", &size.to_string());
                    env("CLAUDE_CODE_MAX_OUTPUT_TOKENS", &answer.to_string());
                }
                env("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1");
                env("IS_DEMO", "1"); // its first start asks to sign in to an account: a local model has none
                // the `env` of a settings.json, the person's or the folder's, wins over the environment: said there too
                let mut same: serde_json::Map<_, _> = r.env.iter().map(|(k, v)| (k.clone(), json!(v))).collect();
                same.extend(["CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"].map(|k| (k.into(), json!(""))));
                args.extend(["--model".into(), name.into(), "--settings".into(), json!({"env": same}).to_string()]);
                if let Some((folder, t)) = resume {
                    if *folder != crate::home().join(".claude") {
                        r.env.push(("CLAUDE_CONFIG_DIR".into(), folder.to_string_lossy().into_owned())); // its usual folder, named, would start afresh
                    }
                    args.extend(["--resume", t, "--fork-session"].map(String::from));
                }
            }
            "codex" => {
                env("CODEX_HOME", &dir);
                let fixed = ["model_provider=\"kokpit\"", "model_providers.kokpit.name=\"Kokpit\"", "model_providers.kokpit.wire_api=\"responses\"",
                    "analytics.enabled=false", "feedback.enabled=false", "check_for_update_on_startup=false"];
                let set = [format!("model_providers.kokpit.base_url={}", json!(api)), format!("model_context_window={size}")];
                for c in fixed.into_iter().map(String::from).chain(set) {
                    args.extend(["-c".into(), c]);
                }
                args.extend(["--model", name].map(String::from));
            }
            "copilot" => {
                let file = own.join(format!("{}.json", name.replace(|c: char| !c.is_ascii_alphanumeric(), "-")));
                save(&file, &json!({"providers": [{"name": "kokpit", "type": "openai", "baseUrl": api, "wireApi": "completions"}],
                    "models": [{"provider": "kokpit", "id": "selected", "wireModel": name, "name": name, "maxPromptTokens": size - answer,
                        "maxOutputTokens": answer, "maxContextWindowTokens": size}]}).to_string())?;
                env("COPILOT_HOME", &dir);
                env("COPILOT_PROVIDERS_CONFIG", &file.to_string_lossy());
                for (k, v) in [("COPILOT_OFFLINE", "true"), ("COPILOT_AUTO_UPDATE", "false"), ("COPILOT_TELEMETRY_DISABLED", "true")] {
                    env(k, v);
                }
                args.extend(["--model", "kokpit/selected"].map(String::from));
            }
            "opencode" => {
                env("OPENCODE_CONFIG_CONTENT", &json!({"model": format!("kokpit/{name}"), "small_model": format!("kokpit/{name}"), "share": "disabled", "autoupdate": false,
                    "provider": {"kokpit": {"npm": "@ai-sdk/openai-compatible", "name": "Kokpit", "options": {"baseURL": api, "apiKey": KEY},
                        "models": {name: {"name": name, "tool_call": true, "limit": {"context": size, "output": answer}}}}}}).to_string());
                // its background server would keep the settings of an earlier launch, its state the model of the last one
                for (k, sub) in [("XDG_STATE_HOME", "state"), ("XDG_DATA_HOME", "data")] {
                    env(k, &own.join(sub).to_string_lossy());
                }
                screen = Some("--standalone");
            }
            "qwen" => {
                save(&own.join("settings.json"), &json!({"security": {"auth": {"selectedType": "openai"}}, "general": {"enableAutoUpdate": false},
                    "model": {"name": name, "generationConfig": {"contextWindowSize": size}}}).to_string())?;
                for (k, v) in [("QWEN_HOME", dir.as_str()), ("OPENAI_API_KEY", KEY), ("OPENAI_BASE_URL", &api), ("OPENAI_MODEL", name),
                    ("QWEN_TELEMETRY_ENABLED", "0"), ("QWEN_USAGE_STATISTICS_ENABLED", "0")] {
                    env(k, v);
                }
                args.extend(["--auth-type", "openai", "--model", name].map(String::from));
            }
            "pi" => {
                let oppi = own.join("oppi.ts");
                save(&oppi, OPPI)?;
                save(&own.join("models.json"), &json!({"providers": {"kokpit": {"baseUrl": api, "apiKey": KEY, "api": "openai-completions",
                    "models": [{"id": name, "contextWindow": size, "maxTokens": answer}]}}}).to_string())?;
                env("PI_CODING_AGENT_DIR", &dir);
                env("PI_OFFLINE", "1");
                args.extend(["--extension".into(), oppi.to_string_lossy().into_owned()]);
                args.extend(["--provider", "kokpit", "--model", name].map(String::from));
            }
            "deepseek-harness" => {
                let (api, name) = (json!(api), json!(name)); // a JSON string is a YAML string
                save(&own.join("cordis.patch.yml"), &format!("- id: llm-pi-ai\n  config:\n    providers:\n      kokpit:\n        apiKeyEnv: KOKPIT_LOCAL_KEY\n        api: openai-completions\n        baseURL: {api}\n        models:\n          - id: {name}\n            contextWindow: {size}\n- id: agent-default-model\n  config:\n    provider: kokpit\n    model: {name}\n"))?;
                env("DSH_HOME", &dir);
                env("KOKPIT_LOCAL_KEY", KEY);
                screen = Some("web"); // the only interface it ships: a page on this machine, whose address it prints
            }
            "vibe" => {
                for (k, v) in [("VIBE_HOME", dir.as_str()), ("VIBE_LOCAL_KEY", KEY), ("VIBE_ACTIVE_MODEL", "selected"), ("VIBE_ENABLE_TELEMETRY", "false"),
                    ("VIBE_ENABLE_OTEL", "false"), ("VIBE_ENABLE_UPDATE_CHECKS", "false"), ("VIBE_ENABLE_AUTO_UPDATE", "false"),
                    ("VIBE_ENABLE_MODEL_CATALOG", "false"), ("VIBE_ENABLE_BUILTIN_MODELS", "false")] {
                    env(k, v);
                }
                env("VIBE_PROVIDERS", &json!([{"name": "kokpit", "api_base": api, "api_key_env_var": "VIBE_LOCAL_KEY", "backend": "generic", "reasoning_field_name": "reasoning_content"}]).to_string());
                env("VIBE_MODELS", &json!([{"name": name, "provider": "kokpit", "alias": "selected", "max_context_length": size, "input_price": 0, "output_price": 0}]).to_string());
            }
            _ => args.extend(["chat", "--provider", "custom", "--base-url", &api, "--api-key", KEY, "--model", name].map(String::from)),
        }
        (r.args, r.screen) = (args, screen);
        Ok(r)
    }
}

/// A cloud key or address left in the shell must not send the conversation elsewhere.
fn cloud(name: &str) -> bool {
    ["_API_KEY", "_AUTH_TOKEN", "_OAUTH_TOKEN", "_BASE_URL"].iter().any(|s| name.ends_with(s))
        || ["ANTHROPIC_", "OPENAI_", "CLAUDE_CODE_USE_"].iter().any(|s| name.starts_with(s))
}

pub fn command(exe: &Path, run: &Run, state: &Path, dir: &Path) -> Command {
    let mut c = Command::new(exe);
    for (k, _) in std::env::vars_os() {
        if k.to_str().is_some_and(cloud) {
            c.env_remove(k);
        }
    }
    // the Node.js the Hub installed for the tools written in it
    let nodes = [state.join("engines/deepseek-harness/node/bin"), state.join("tools/nodejs/current/bin")];
    let path = std::env::var_os("PATH").unwrap_or_default();
    let path = nodes.into_iter().filter(|p| p.is_dir()).chain(std::env::split_paths(&path));
    if let Ok(p) = std::env::join_paths(path) {
        c.env("PATH", p);
    }
    c.args(&run.args).envs(run.env.iter().map(|(k, v)| (k, v))).current_dir(dir);
    c
}

/// Written whole or not at all, readable by its owner only.
pub fn save(p: &Path, text: &str) -> Res<()> {
    let tmp = p.with_extension(format!("tmp{}", std::process::id()));
    let write = || {
        if let Some(d) = p.parent() {
            std::fs::DirBuilder::new().recursive(true).mode(0o700).create(d)?;
        }
        std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&tmp)?.write_all(text.as_bytes())?;
        std::fs::rename(&tmp, p)
    };
    write().map_err(|e: std::io::Error| format!("{}: {e}", p.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_tool_gets_the_model_its_address_and_its_context() {
        let own = std::env::temp_dir().join(format!("kokpit-cli-test-{}", std::process::id()));
        let m = Model { provider: "delta", name: "sglang/qwen4".into(), base: "http://127.0.0.1:9940".into(), declared: None };
        for t in TOOLS {
            let d = own.join(t.id);
            let r = t.prepare(&m, Some(50_000), &d, None).unwrap();
            let files: String = std::fs::read_dir(&d).unwrap().map(|f| std::fs::read_to_string(f.unwrap().path()).unwrap()).collect();
            let all = format!("{:?} {:?} {files}", r.args, r.env);
            assert!(all.contains("sglang/qwen4") && all.contains("127.0.0.1:9940"), "{}: {all}", t.id);
            assert!(t.id == "hermes" || all.contains("50000"), "{}: {all}", t.id);
        }
    }

    #[test]
    fn a_command_of_the_tool_replaces_its_screen() {
        let run = |extra: &[&str]| {
            let mut r = Run { screen: Some("tui"), ..Default::default() };
            r.extend(extra.iter().map(|s| s.to_string()).collect());
            r.args
        };
        assert_eq!((run(&[]), run(&["--resume", "x"]), run(&["headless", "x"])), (vec!["tui".to_string()], ["tui", "--resume", "x"].map(String::from).to_vec(), ["headless", "x"].map(String::from).to_vec()));
    }

    #[test]
    fn no_cloud_key_goes_through() {
        assert!(["ANTHROPIC_API_KEY", "OPENAI_BASE_URL", "GROQ_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK"].into_iter().all(cloud));
        assert!(!["PATH", "HOME", "CLAUDE_CODE_MAX_OUTPUT_TOKENS", "LANG"].into_iter().any(cloud));
    }
}
