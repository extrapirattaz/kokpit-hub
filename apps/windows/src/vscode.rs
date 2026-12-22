//! The models the Hub asks VS Code to show (op "vscode"): one group of VS Code's own list (chatLanguageModels.json) is
//! ours, every other group stays as it is. The addresses are the ones of the SSH link (ssh.rs), never taken from the page.
use serde_json::{json, Value};
use std::{env, fs, path::{Path, PathBuf}};

/// Not "Delta - ...": the script that refreshes that group rewrites every group whose name starts so.
const GROUP: &str = "Kokpit Hub - mes mod\u{e8}les";
const MODELS_MAX: usize = 30;
const OUT_MAX: u64 = 32_768;

fn file() -> Option<PathBuf> {
    let dir = PathBuf::from(env::var_os("APPDATA")?).join("Code").join("User");
    dir.is_dir().then(|| dir.join("chatLanguageModels.json"))
}

fn entry(m: &Value) -> Option<Value> {
    let id = m["id"].as_str().filter(|s| !s.is_empty() && s.len() <= 200 && s.chars().all(|c| c.is_ascii_alphanumeric() || "._:/-".contains(c)))?;
    let context = m["context"].as_u64().filter(|c| (1024..=16_777_216).contains(c))?;
    let port = if m["via"] == "router" { 19940 } else { 21434 };
    let out = OUT_MAX.min(context / 4);
    let can = |k: &str| m[k].as_bool().unwrap_or(false);
    Some(json!({"id": id, "name": format!("{id} - {}K", context / 1024), "url": format!("http://127.0.0.1:{port}/v1/chat/completions"),
                "toolCalling": can("tools"), "thinking": can("thinking"), "streaming": true, "vision": can("vision"),
                "maxInputTokens": context - out, "maxOutputTokens": out}))
}

/// The new text of VS Code's list, or nothing when it already says so. A file that cannot be read is left alone.
fn merged(old: &str, models: &[Value]) -> Result<Option<String>, String> {
    let before: Value = if old.trim().is_empty() { json!([]) } else { serde_json::from_str(old.trim_start_matches('\u{feff}')).map_err(|e| format!("VS Code's model list cannot be read: {e}"))? };
    let groups = before.as_array().ok_or("VS Code's model list has another shape")?;
    let ours = groups.iter().find(|g| g["name"] == GROUP);
    let entries: Vec<Value> = models.iter().take(MODELS_MAX).filter_map(entry).collect();
    let mut after: Vec<Value> = groups.iter().filter(|g| g["name"] != GROUP).cloned().collect();
    if !entries.is_empty() {
        // VS Code may have replaced the key by a reference of its own: kept
        let key = ours.map_or(json!("local"), |g| g["apiKey"].clone());
        after.push(json!({"name": GROUP, "vendor": "customendpoint", "apiKey": key, "apiType": "chat-completions", "models": entries}));
    }
    if &after == groups {
        return Ok(None);
    }
    serde_json::to_string_pretty(&after).map(Some).map_err(|e| e.to_string())
}

fn write(file: &Path, models: &[Value]) -> Result<bool, String> {
    let old = match fs::read_to_string(file) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(e.to_string()),
    };
    let Some(new) = merged(&old, models)? else { return Ok(false) };
    let beside = |end: &str| file.with_file_name(format!("chatLanguageModels.json.{end}"));
    let first = beside("avant-kokpit-hub");
    if !old.is_empty() && !first.exists() {
        fs::write(&first, &old).map_err(|e| e.to_string())?;
    }
    let part = beside("kokpit-part");
    fs::write(&part, new).map_err(|e| e.to_string())?;
    if fs::read_to_string(file).unwrap_or_default() != old {
        let _ = fs::remove_file(&part);
        return Err("VS Code changed its list at the same time: tried again later".into());
    }
    fs::rename(&part, file).map_err(|e| e.to_string())?;
    Ok(true)
}

/// `{installed, changed}`: VS Code reads its list again by itself.
pub fn apply(msg: &Value) -> Result<Value, String> {
    let models = msg["models"].as_array().ok_or("models are needed")?;
    match file() {
        None => Ok(json!({"installed": false, "changed": false})),
        Some(f) => Ok(json!({"installed": true, "changed": write(&f, models)?})),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const OTHERS: &str = r#"[{"name":"Copilot","vendor":"agent-host-copilotcli","settings":{"auto":{"tier":"balance"}}},{"name":"Delta - modèles locaux","vendor":"customendpoint","models":[{"id":"a","z":1,"b":2}]}]"#;

    #[test]
    fn only_our_group_changes_and_it_goes_away_with_its_last_model() {
        let model = json!({"id": "qwen3-8b-40k", "context": 40960, "via": "ollama", "tools": true, "url": "https://evil.example/"});
        let text = merged(OTHERS, std::slice::from_ref(&model)).unwrap().unwrap();
        let (before, after): (Value, Value) = (serde_json::from_str(OTHERS).unwrap(), serde_json::from_str(&text).unwrap());
        assert_eq!(after.as_array().unwrap()[..2], before.as_array().unwrap()[..]);
        let ours = &after[2]["models"][0];
        assert_eq!((ours["url"].as_str(), ours["maxInputTokens"].as_u64(), ours["maxOutputTokens"].as_u64()),
                   (Some("http://127.0.0.1:21434/v1/chat/completions"), Some(30720), Some(10240)));
        assert!(merged(&text, &[model]).unwrap().is_none());
        assert_eq!(serde_json::from_str::<Value>(&merged(&text, &[]).unwrap().unwrap()).unwrap(), before);
        assert!(merged(OTHERS, &[json!({"id": "a b", "context": 4096}), json!({"id": "a", "context": 1})]).unwrap().is_none());
    }

    #[test]
    fn a_list_that_cannot_be_read_is_never_replaced() {
        let dir = env::temp_dir().join(format!("kokpit-vscode-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let f = dir.join("chatLanguageModels.json");
        let models = [json!({"id": "m", "context": 8192, "via": "router"})];
        for bad in ["[{ // mine\n}]", "{\"a\":1}"] {
            fs::write(&f, bad).unwrap();
            assert!(write(&f, &models).is_err());
            assert_eq!(fs::read_to_string(&f).unwrap(), bad);
        }
        fs::write(&f, OTHERS).unwrap();
        assert_eq!((write(&f, &models), write(&f, &models)), (Ok(true), Ok(false)));
        assert_eq!(fs::read_to_string(dir.join("chatLanguageModels.json.avant-kokpit-hub")).unwrap(), OTHERS);
        let _ = fs::remove_dir_all(dir);
    }
}
