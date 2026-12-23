//! The models of this machine, and the context each one is given: the rules of server/maxxing/providers.py and
//! kokpit_window.py, so that a tool opened here behaves as in the Hub.

use std::path::Path;
use std::time::Duration;

use serde_json::{json, Value};

use crate::{read_json, tr, Res};

const ENGINES: [(&str, &str); 5] = [("delta", "http://127.0.0.1:9940"), ("llamacpp", "http://127.0.0.1:9931"), ("sglang", "http://127.0.0.1:30000"),
    ("vllm", "http://127.0.0.1:8000"), ("dwarfstar", "http://127.0.0.1:9932")];
const OLLAMA_CONTEXT: u64 = 262_144; // the Hub's OLLAMA_CONTEXT
const ANSWER: u64 = 16_384;
const LEAST: u64 = 16_000;
const MOST: u64 = 4_000_000;
const GENERAL: u64 = 300_000; // config.py auto_compact_tokens
const GENERAL_MIN: u64 = 100_000;

#[derive(Debug, Clone, PartialEq)]
pub struct Model {
    pub provider: &'static str,
    pub name: String,
    pub base: String,
    pub declared: Option<u64>, // Ollama says it model by model: asked for the chosen one only (window)
}

impl Model {
    pub fn id(&self) -> String {
        format!("{}/{}", self.provider, self.name)
    }

    pub fn line(&self) -> String {
        self.declared.map_or(self.id(), |w| format!("{}  ({w} tokens)", self.id()))
    }

    pub fn window(&self) -> Option<u64> {
        if self.provider != "ollama" {
            return self.declared;
        }
        let d = ask(&format!("{}/api/show", self.base), Some(json!({"model": self.name})))?;
        let own = d["parameters"].as_str().unwrap_or("").lines().find_map(|l| l.trim().strip_prefix("num_ctx")?.trim().parse().ok());
        own.or_else(|| d["model_info"].as_object()?.iter().find(|(k, _)| k.ends_with(".context_length"))?.1.as_u64().map(|n| n.min(OLLAMA_CONTEXT)))
    }
}

fn ask(url: &str, body: Option<Value>) -> Option<Value> {
    let agent: ureq::Agent = ureq::Agent::config_builder().timeout_global(Some(Duration::from_secs(3))).proxy(None).build().into();
    let r = match body {
        Some(b) => agent.post(url).send_json(b),
        None => agent.get(url).call(),
    };
    r.ok()?.body_mut().read_json().ok()
}

/// Ollama's address, read as the Hub does (local_models.ollama_url).
fn ollama(said: &str) -> String {
    let said = if said.trim().is_empty() { "127.0.0.1" } else { said.trim() };
    let (scheme, host) = said.split_once("://").unwrap_or(("http", said));
    let host = host.trim_end_matches('/').replacen("0.0.0.0", "127.0.0.1", 1);
    let port = if host.split('/').next().is_some_and(|h| h.contains(':')) { "" } else { ":11434" };
    format!("{scheme}://{host}{port}")
}

/// Every model of every server that answers, asked at the same time.
pub fn list() -> Vec<Model> {
    std::thread::scope(|s| {
        let engines: Vec<_> = ENGINES.iter()
            .map(|&(id, base)| s.spawn(move || served(id, base, &ask(&format!("{base}/v1/models"), None).unwrap_or_default()))).collect();
        let base = ollama(&std::env::var("OLLAMA_HOST").unwrap_or_default());
        let mut out = tagged(&base, &ask(&format!("{base}/api/tags"), None).unwrap_or_default());
        out.extend(engines.into_iter().flat_map(|t| t.join().unwrap_or_default()));
        out
    })
}

fn tagged(base: &str, d: &Value) -> Vec<Model> {
    let talks = |m: &&Value| !m["name"].as_str().is_some_and(|n| n.contains("embed")) && !m["details"]["family"].as_str().is_some_and(|f| f.contains("bert"));
    d["models"].as_array().into_iter().flatten().filter(talks).filter_map(|m| m["name"].as_str()).map(|n| Model { provider: "ollama", name: n.into(), base: base.into(), declared: None }).collect()
}

fn served(provider: &'static str, base: &str, d: &Value) -> Vec<Model> {
    d["data"].as_array().into_iter().flatten()
        .filter_map(|m| Some(Model { provider, name: m["id"].as_str()?.into(), base: base.into(), declared: declared(m) })).collect()
}

fn declared(m: &Value) -> Option<u64> {
    let args: Vec<&str> = m["status"]["args"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
    let option = args.iter().position(|a| matches!(*a, "--ctx-size" | "-c")).and_then(|i| args.get(i + 1)?.parse().ok()).filter(|n| *n > 0);
    let said = || {
        let (before, _) = m["description"].as_str()?.split_once(" token context")?;
        before.rsplit(|c: char| !c.is_ascii_digit()).next()?.parse().ok()
    };
    option.or_else(said).or_else(|| m["meta"]["n_ctx"].as_u64())
        .or_else(|| ["max_model_len", "max_context_length", "context_length"].iter().find_map(|k| m[k].as_u64())).filter(|n| *n > 0)
}

/// A model by its full name, or by the end of it when only one ends that way.
pub fn named<'a>(all: &'a [Model], wanted: &str) -> Res<&'a Model> {
    if let Some(m) = all.iter().find(|m| m.id() == wanted) {
        return Ok(m);
    }
    let end = format!("/{wanted}");
    let near: Vec<&Model> = all.iter().filter(|m| m.id().ends_with(&end) || m.id().strip_suffix(":latest").is_some_and(|x| x.ends_with(&end))).collect();
    match near[..] {
        [one] => Ok(one),
        [] => Err(format!("{wanted}: {}", tr("modèle introuvable sur cette machine, voir `kokpit launch --list`", "no such model on this machine, see `kokpit launch --list`"))),
        _ => Err(format!("{wanted}: {} {}", tr("lequel ?", "which one?"), near.iter().map(|m| m.id()).collect::<Vec<_>>().join(", "))),
    }
}

#[derive(Debug, PartialEq)]
pub enum Choice {
    Auto(u64), // the Hub's general ceiling, 0: never summarized by the Hub
    Max,
    Tokens(u64),
}

/// The context chosen for this model in the Hub (config `model_context`).
pub fn choice(state: &Path, id: &str) -> Choice {
    let key = match id.split('/').next() {
        Some("ollama" | "delta") => id.to_owned(),
        _ => format!("delta/{id}"),
    };
    let config = read_json(&state.join("config.json"));
    let general = || match config["auto_compact_tokens"].as_u64().unwrap_or(GENERAL) {
        0 => 0,
        n => n.max(GENERAL_MIN),
    };
    match &config["model_context"][key] {
        Value::String(s) if s == "max" => Choice::Max,
        v => v.as_u64().map_or_else(|| Choice::Auto(general()), |n| Choice::Tokens(n.clamp(LEAST, MOST))),
    }
}

/// The window a tool is told, so that it summarizes where the person chose. `margin`: what it keeps free on its own.
pub fn told(choice: &Choice, window: Option<u64>, margin: u64) -> Option<u64> {
    let w = window?;
    let most = w - (w / 4).min(ANSWER);
    let at = match choice {
        Choice::Auto(0) => return window,
        Choice::Auto(general) => (*general).min(w - (w / 4).min(ANSWER).max(w / 5)),
        Choice::Max => most,
        Choice::Tokens(n) => (*n).min(most),
    };
    Some(w.min(at + margin + ((at + margin) / 3).min(ANSWER)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_context_is_read_wherever_a_server_says_it() {
        for (m, want) in [(json!({"id": "a", "description": "sglang; 589824 token context; 60.20 GB"}), Some(589_824)),
            (json!({"id": "a", "status": {"args": ["--ctx-size", "4096"]}, "meta": {"n_ctx": 9}}), Some(4096)),
            (json!({"id": "a", "meta": {"n_ctx": 1_048_576}}), Some(1_048_576)), (json!({"id": "a", "max_model_len": 5}), Some(5)),
            (json!({"id": "a", "status": {"args": ["--ctx-size", "0"]}, "meta": {"n_ctx": 9}}), Some(9)), (json!({"id": "a", "description": "fast"}), None)] {
            assert_eq!(declared(&m), want, "{m}");
        }
    }

    #[test]
    fn a_short_name_is_enough_when_it_names_one_model() {
        let m = |p, n: &str| Model { provider: p, name: n.into(), base: String::new(), declared: None };
        let all = [m("ollama", "gemma4:31b"), m("ollama", "mine:latest"), m("delta", "sglang/qwen4"), m("delta", "vllm/qwen4")];
        assert_eq!(named(&all, "gemma4:31b").unwrap().id(), "ollama/gemma4:31b");
        assert_eq!(named(&all, "mine").unwrap().id(), "ollama/mine:latest");
        assert_eq!(named(&all, "vllm/qwen4").unwrap().id(), "delta/vllm/qwen4");
        assert!(named(&all, "qwen4").unwrap_err().contains("delta/sglang/qwen4") && named(&all, "4").is_err());
    }

    #[test]
    fn the_address_of_ollama_is_read_as_the_hub_reads_it() {
        for (said, want) in [("", "http://127.0.0.1:11434"), ("0.0.0.0:11500", "http://127.0.0.1:11500"), ("https://box:1/", "https://box:1"), ("box", "http://box:11434")] {
            assert_eq!(ollama(said), want);
        }
    }

    #[test]
    fn embedding_models_are_not_offered() {
        assert_eq!(tagged("b", &json!({"models": [{"name": "qwen3-embedding:0.6b"}, {"name": "all-minilm:22m", "details": {"family": "bert"}}, {"name": "gemma4"}]})).len(), 1);
    }

    #[test]
    fn the_window_told_follows_the_choice_made_in_the_hub() {
        for (c, w, margin, want) in [(Choice::Auto(0), 262_144, 13_000, 262_144), (Choice::Auto(300_000), 262_144, 0, 226_100), (Choice::Auto(400_000), 1_048_576, 0, 416_384),
            (Choice::Auto(300_000), 65_536, 0, 65_536), (Choice::Max, 262_144, 0, 262_144), (Choice::Tokens(32_000), 262_144, 0, 42_666),
            (Choice::Tokens(32_000), 262_144, 13_000, 60_000), (Choice::Tokens(900_000), 65_536, 13_000, 65_536)] {
            assert_eq!(told(&c, Some(w), margin), Some(want), "{c:?} {w} {margin}");
        }
        assert_eq!(told(&Choice::Max, None, 0), None);
    }
}
