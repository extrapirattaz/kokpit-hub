//! What Claude Code prints, as the events of the journal (server/maxxing/engines/contract.py).
//!
//! The same rules as `engines/claude_code.py: translate` and `sessions/clip.py`, which stay the reference: a line whose
//! shape is not the usual one is not guessed (`Odd`), the runner gives it to Python. tests/test_turn_core.py feeds the
//! same lines to both.

use std::collections::HashSet;

use serde::Serialize;
use serde_json::{json, Map, Value};

/// Not for this reader: Python takes over from this line.
#[derive(Debug, PartialEq)]
pub struct Odd;

type Events = Result<Vec<Value>, Odd>;
type Obj = Map<String, Value>;

const ENGINE: &str = "claude-code";
const RESULT_MOST: usize = 20_000; // characters of a tool result in the journal
const INPUT_MOST: usize = 20_000; // of a large field of a tool's input
const RAW_RESULT_MOST: usize = 2000; // of a tool result in the raw log
const INPUT_FIELDS: [&str; 5] = ["content", "old_string", "new_string", "new_source", "text"];
const INIT_KEEP: [&str; 14] = ["type", "subtype", "cwd", "session_id", "model", "permissionMode", "apiKeySource", "claude_code_version",
    "engine", "output_style", "fast_mode_state", "mcp_servers", "uuid", "mx_at"];

// ---- Python's ways -------------------------------------------------------------------------------------------------

/// `json.dumps(v, ensure_ascii=False)`: the same spaces, so that a search in a journal finds either writer's lines.
pub fn dumps(v: &Value) -> String {
    struct Spaced;
    impl serde_json::ser::Formatter for Spaced {
        fn begin_array_value<W: ?Sized + std::io::Write>(&mut self, w: &mut W, first: bool) -> std::io::Result<()> {
            if first { Ok(()) } else { w.write_all(b", ") }
        }
        fn begin_object_key<W: ?Sized + std::io::Write>(&mut self, w: &mut W, first: bool) -> std::io::Result<()> {
            if first { Ok(()) } else { w.write_all(b", ") }
        }
        fn begin_object_value<W: ?Sized + std::io::Write>(&mut self, w: &mut W) -> std::io::Result<()> {
            w.write_all(b": ")
        }
    }
    let mut out = Vec::new();
    let _ = v.serialize(&mut serde_json::Serializer::with_formatter(&mut out, Spaced)); // a Value into memory: never fails
    String::from_utf8(out).unwrap_or_default()
}

/// `bool(v)`.
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64() != Some(0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// `str(v or "")` of what should be a text.
fn text(v: &Value) -> Result<&str, Odd> {
    match v {
        Value::String(s) => Ok(s),
        v if !truthy(v) => Ok(""),
        _ => Err(Odd),
    }
}

/// The first of these fields that says something, as a text.
fn first<'a>(o: &'a Value, keys: &[&str]) -> Result<&'a str, Odd> {
    keys.iter().map(|k| &o[*k]).find(|v| truthy(v)).map_or(Ok(""), text)
}

fn int(v: &Value) -> Result<i64, Odd> {
    match v {
        Value::Number(n) => n.as_i64().or_else(|| n.as_f64().filter(|f| f.abs() < 9e15).map(|f| f as i64)).ok_or(Odd),
        v if !truthy(v) => Ok(0),
        _ => Err(Odd),
    }
}

fn space(c: char) -> bool {
    c.is_whitespace() || ('\x1c'..='\x1f').contains(&c)
}

pub fn strip(s: &str) -> &str {
    s.trim_matches(space)
}

fn head(s: &str, n: usize) -> &str {
    s.char_indices().nth(n).map_or(s, |(i, _)| &s[..i])
}

fn longer(s: &str, n: usize) -> bool {
    s.len() > n && s.chars().nth(n).is_some()
}

fn short(s: &str, n: usize) -> String {
    let s = s.split(space).filter(|w| !w.is_empty()).collect::<Vec<_>>().join(" ");
    if longer(&s, n) { format!("{}…", head(&s, n - 1)) } else { s }
}

fn clip_text(s: &str) -> String {
    if longer(s, RESULT_MOST) { format!("{}\n… (truncated, {} characters)", head(s, RESULT_MOST), s.chars().count()) } else { s.to_owned() }
}

/// `round(v, digits)`.
pub fn round(v: f64, digits: usize) -> f64 {
    format!("{v:.digits$}").parse().unwrap_or(v)
}

fn event(kind: &str, fields: Value) -> Obj {
    let mut out = Obj::new();
    out.insert("v".into(), 2.into());
    out.insert("type".into(), kind.into());
    if let Value::Object(f) = fields {
        out.extend(f);
    }
    out
}

fn note(level: &str, text: String, more: Value) -> Vec<Value> {
    let mut out = event("note", json!({"text": text, "level": level}));
    if let Value::Object(m) = more {
        out.extend(m);
    }
    vec![out.into()]
}

// ---- tools ---------------------------------------------------------------------------------------------------------

fn tool_kind(name: &str) -> &'static str {
    match name {
        n if n.starts_with("mcp__") => "mcp",
        "Bash" | "BashOutput" | "KillShell" | "KillBash" => "shell",
        "Read" | "NotebookRead" => "read",
        "Write" => "write",
        "Edit" | "MultiEdit" | "NotebookEdit" => "edit",
        "Grep" | "Glob" | "LS" => "search",
        "WebFetch" => "fetch",
        "WebSearch" => "web_search",
        "Task" | "Agent" => "subagent",
        "TodoWrite" => "todo",
        "Skill" => "skill",
        "ExitPlanMode" | "EnterPlanMode" => "plan",
        "AskUserQuestion" => "ask_user",
        _ => "other",
    }
}

/// One line for a tool call ("Read src/app.py", "Bash: ls -la").
fn tool_summary(name: &str, q: &Value) -> Result<String, Odd> {
    let line = |s: String| short(&s, 120);
    Ok(match name {
        "Read" | "Write" | "Edit" | "MultiEdit" | "NotebookEdit" | "NotebookRead" => {
            strip(&format!("{name} {}", short(first(q, &["file_path", "notebook_path", "path"])?, 120))).to_owned()
        }
        "Bash" => line(format!("Bash: {}", text(&q["command"])?)),
        "Grep" | "Glob" => {
            let place = text(&q["path"])?;
            line(format!("{name} '{}'{}", text(&q["pattern"])?, if place.is_empty() { String::new() } else { format!(" in {place}") }))
        }
        "WebFetch" | "WebSearch" => line(format!("{name} {}", first(q, &["url", "query"])?)),
        "Task" | "Agent" => line(format!("{name}: {}", first(q, &["description", "subagent_type"])?)),
        "TodoWrite" => format!("TodoWrite ({} items)", q["todos"].as_array().map_or(0, Vec::len)),
        "Skill" => line(format!("Skill {}", first(q, &["skill", "name"])?)),
        _ if name.starts_with("mcp__") => {
            let parts: Vec<&str> = name.splitn(3, "__").collect();
            line(format!("{} ({})", parts[parts.len() - 1], parts[1]))
        }
        _ => {
            for k in ["description", "command", "file_path", "path", "url", "query", "prompt"] {
                if truthy(&q[k]) {
                    let v = text(&q[k])?;
                    return Ok(line(format!("{name}: {}", if k.ends_with("path") { v.rsplit('/').next().unwrap_or(v) } else { v })));
                }
            }
            name.to_owned()
        }
    })
}

fn cut(s: &str, most: usize) -> String {
    let n = s.chars().count().to_string();
    let commas: Vec<&str> = n.as_bytes().rchunks(3).rev().map(|c| std::str::from_utf8(c).unwrap_or("")).collect();
    format!("{}\n[… clipped by Harness Maxxing: {} characters in total]", head(s, most), commas.join(","))
}

/// Cuts the large texts of a tool's input: was one, and the real line count of each field cut at the top level.
fn clip_input(q: &mut Obj) -> (bool, Obj) {
    let mut lines = Obj::new();
    for k in INPUT_FIELDS {
        if let Some(Value::String(s)) = q.get_mut(k).filter(|v| v.as_str().is_some_and(|s| longer(s, INPUT_MOST))) {
            lines.insert(k.into(), (s.matches('\n').count() + 1).into());
            *s = cut(s, INPUT_MOST);
        }
    }
    let mut any = !lines.is_empty();
    if let Some(Value::Array(edits)) = q.get_mut("edits") {
        edits.iter_mut().filter_map(Value::as_object_mut).for_each(|e| any |= clip_input(e).0);
    }
    (any, lines)
}

fn tool_use(b: &Value, sub: bool) -> Result<Value, Odd> {
    let name = text(&b["name"])?;
    if name.is_empty() || truthy(&b["mx_clipped"]) {
        return Err(Odd);
    }
    let mut q = b["input"].as_object().cloned().unwrap_or_default();
    let kind = tool_kind(name);
    let summary = tool_summary(name, &b["input"])?;
    let target = ["file_path", "notebook_path"].iter().map(|k| &b["input"][*k]).find(|v| truthy(v)).and_then(Value::as_str);
    let (_, lines) = clip_input(&mut q);
    let mut out = event("tool_use", json!({"id": text(&b["id"])?, "name": name, "kind": kind, "input": q, "summary": summary}));
    if let Some(server) = name.strip_prefix("mcp__").and_then(|n| n.split("__").next()).filter(|s| !s.is_empty()) {
        out.insert("server".into(), server.into());
    }
    if let (Some(t), "write" | "edit") = (target, kind) {
        out.insert("paths".into(), json!([t]));
    }
    if !lines.is_empty() {
        out.insert("input_lines".into(), lines.into());
    }
    if sub {
        out.insert("sub".into(), true.into());
    }
    Ok(out.into())
}

fn result_text(c: &Value) -> Result<String, Odd> {
    Ok(match c {
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        Value::Array(parts) => {
            let mut out = Vec::new();
            for b in parts {
                match (b, b["type"].as_str()) {
                    (Value::String(s), _) => out.push(s.as_str()),
                    (_, Some("text")) => out.push(text(&b["text"])?),
                    (_, Some("image")) => out.push("[image]"),
                    _ => {}
                }
            }
            out.join("\n")
        }
        other => dumps(other),
    })
}

fn user(ev: &Value, sub: bool) -> Events {
    let mut out = Vec::new();
    if truthy(&ev["isSynthetic"]) {
        return Ok(out);
    }
    for b in ev["message"]["content"].as_array().into_iter().flatten().filter(|b| b["type"] == "tool_result") {
        let mut e = event("tool_result", json!({"tool_use_id": text(&b["tool_use_id"])?, "text": clip_text(&result_text(&b["content"])?),
                                                "is_error": truthy(&b["is_error"])}));
        if sub {
            e.insert("sub".into(), true.into());
        }
        out.push(e.into());
    }
    Ok(out)
}

// ---- the model's messages ------------------------------------------------------------------------------------------

fn tokens(u: &Value) -> Result<Value, Odd> {
    Ok(json!({"input": int(&u["input_tokens"])?, "output": int(&u["output_tokens"])?,
              "cache_read": int(&u["cache_read_input_tokens"])?, "cache_write": int(&u["cache_creation_input_tokens"])?}))
}

/// The usage of a message, once: it comes as several lines, each with it. (the event, the id to remember)
fn usage(msg: &Value, seen: &HashSet<String>, sub: bool) -> Result<Option<(Value, Option<String>)>, Odd> {
    let (model, id) = (text(&msg["model"])?, text(&msg["id"])?);
    if !msg["usage"].is_object() || !truthy(&msg["usage"]) || model.is_empty() || model.starts_with('<') || seen.contains(id) {
        return Ok(None);
    }
    let mut out = event("usage", json!({ "model": model }));
    if let Value::Object(t) = tokens(&msg["usage"])? {
        out.extend(t);
    }
    if !id.is_empty() {
        out.insert("id".into(), id.into());
    }
    if sub {
        out.insert("sub".into(), true.into());
    }
    Ok(Some((out.into(), (!id.is_empty()).then(|| id.to_owned()))))
}

fn assistant(ev: &Value, seen: &mut HashSet<String>, sub: bool) -> Events {
    let msg = &ev["message"];
    let refused = head(text(&ev["error"])?, 60);
    let counted = usage(msg, seen, sub)?;
    let mut out = Vec::new();
    for b in msg["content"].as_array().into_iter().flatten() {
        match b["type"].as_str() {
            Some("text") if !sub && !strip(text(&b["text"])?).is_empty() => {
                let mut e = event("assistant", json!({"text": b["text"]}));
                if !refused.is_empty() {
                    e.insert("error".into(), refused.into());
                }
                out.push(e.into());
            }
            Some("thinking") if !sub && !strip(text(&b["thinking"])?).is_empty() => {
                out.push(event("thinking", json!({"text": b["thinking"]})).into());
            }
            Some("tool_use") => out.push(tool_use(b, sub)?),
            _ => {}
        }
    }
    // remembered only once the whole line is understood: Python would read it again
    if let Some((e, id)) = counted {
        seen.extend(id);
        out.insert(0, e);
    }
    Ok(out)
}

fn result(ev: &Value) -> Events {
    let mut windows = Obj::new();
    let mut best: Option<(&str, f64)> = None;
    for (k, v) in ev["modelUsage"].as_object().into_iter().flatten().filter(|(_, v)| v.is_object()) {
        let cost = if truthy(&v["costUSD"]) { v["costUSD"].as_f64().ok_or(Odd)? } else { 0.0 };
        if best.is_none_or(|(_, c)| cost > c) {
            best = Some((k, cost));
        }
        let w = int(&v["contextWindow"])?;
        if w > 0 {
            windows.insert(k.clone(), w.into());
        }
    }
    let model = best.map_or("", |(k, _)| k);
    let sub = ev.get("subtype").unwrap_or(&Value::Null);
    let ok = !truthy(&ev["is_error"]) && (ev.get("subtype").is_none() || sub == "success");
    let why = if ok { "done" } else if sub == "error_max_budget_usd" { "budget" } else { "error" };
    let mut out = event("result", json!({"ok": ok, "stop_reason": why, "cost_kind": "reported", "usage": tokens(&ev["usage"])?,
                                         "model": model, "duration_ms": int(&ev["duration_ms"])?}));
    let mut put = |k: &str, v: Value| drop(out.insert(k.into(), v));
    if !ev["total_cost_usd"].is_null() {
        put("thread_cost_total", round(ev["total_cost_usd"].as_f64().ok_or(Odd)?, 6).into());
    }
    if let Some(w) = windows.get(model) {
        put("context_window", w.clone());
    }
    if let Some(t) = ev["result"].as_str().filter(|t| !t.is_empty()) {
        put("final_text", t.into());
    }
    let errors: Vec<&str> = ev["errors"].as_array().into_iter().flatten().filter(|e| truthy(e)).map(text).collect::<Result<_, _>>()?;
    if !errors.is_empty() {
        put("errors", errors.into());
    }
    if !windows.is_empty() {
        put("windows", windows.into());
    }
    let said = |v: &Value| !matches!(v, Value::Null) && (truthy(v) || v.is_number() || v.is_boolean());
    for (k, v) in [("expires_at", &ev["credential_expires_at"]), ("ttft_ms", &ev["ttft_ms"])] {
        if said(v) {
            put(k, v.clone());
        }
    }
    if ev["num_turns"].is_i64() || ev["num_turns"].is_boolean() {
        put("num_turns", ev["num_turns"].clone());
    }
    if ev["origin"].is_object() {
        put("auto", (ev["origin"]["kind"] == "task-notification").into());
    }
    if !ev["mx_turn_cost"].is_null() {
        return Err(Odd);
    }
    Ok(vec![out.into()])
}

// ---- what Claude Code says of itself -------------------------------------------------------------------------------

/// Without the colours of a terminal, 500 characters at most.
fn plain(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut rest = s;
    while let Some(at) = rest.find("\x1b[") {
        let code = &rest[at + 2..];
        let end = code.trim_start_matches(|c: char| c.is_ascii_digit() || c == ';' || c == '?').trim_start_matches(|c| (' '..='/').contains(&c));
        out += &rest[..at];
        match end.chars().next().filter(|c| ('@'..='~').contains(c)) {
            Some(_) => rest = &end[1..],
            None => {
                out += "\x1b[";
                rest = code;
            }
        }
    }
    out += rest;
    head(strip(&out), 500).to_owned()
}

fn hook(ev: &Value) -> Events {
    let name = head(Some(text(&ev["hook_event"])?).filter(|n| !n.is_empty()).unwrap_or("hook"), 60);
    let said = strip(first(ev, &["stdout", "output"])?);
    if !matches!(&ev["outcome"], Value::Null) && ev["outcome"] != "success" {
        let err = text(&ev["stderr"])?;
        let why = plain(if err.is_empty() { said } else { err });
        let why = why.split('\n').next().unwrap_or("");
        return Ok(note("warn", format!("{name}: {}", if why.is_empty() { text(&ev["outcome"])? } else { why }), json!({ "hook": name })));
    }
    let shown = match serde_json::from_str::<Value>(said) {
        Err(_) if said.starts_with(['{', '[', '"']) => return Err(Odd), // Python reads more than strict JSON
        Err(_) => said.to_owned(),
        Ok(Value::Object(o)) => {
            let o = Value::Object(o);
            let extra = &o["hookSpecificOutput"];
            if truthy(&o["systemMessage"]) {
                text(&o["systemMessage"])?.to_owned()
            } else if truthy(extra) && !extra.is_object() {
                said.to_owned()
            } else {
                text(&extra["additionalContext"])?.to_owned()
            }
        }
        Ok(_) => String::new(),
    };
    let shown = plain(&shown);
    let line = shown.split('\n').map(strip).find(|l| !l.is_empty()).unwrap_or("");
    Ok(if line.is_empty() { vec![] } else { note("info", head(line, 200).to_owned(), json!({ "hook": name })) })
}

fn task(ev: &Value, sub: &str) -> Events {
    let Some(id) = ev["task_id"].as_str().filter(|t| !t.is_empty()) else { return Ok(vec![]) };
    let state = |s: &str| match s {
        "completed" | "failed" | "stopped" => Some(s.to_owned()),
        "killed" => Some("stopped".into()),
        _ => None,
    };
    let mut out = event("task", json!({ "id": id }));
    let mut put = |k: &str, v: Value| drop(out.insert(k.into(), v));
    if truthy(&ev["owned_by_subagent"]) {
        put("sub", true.into());
    }
    if let Some(t) = ev["tool_use_id"].as_str().filter(|t| !t.is_empty()) {
        put("tool_use_id", t.into());
    }
    for (k, key) in [("total_tokens", "tokens"), ("tool_uses", "tools"), ("duration_ms", "duration_ms")] {
        if ev["usage"][k].is_number() {
            put(key, int(&ev["usage"][k])?.into());
        }
    }
    match sub {
        "task_started" => {
            put("state", "running".into());
            put("kind", match ev["task_type"].as_str() { Some("local_agent") => "agent", Some("local_bash") => "shell", _ => "other" }.into());
            put("background", truthy(&ev["is_backgrounded"]).into());
            put("description", short(text(&ev["description"])?, 200).into());
            if truthy(&ev["subagent_type"]) {
                put("agent_type", text(&ev["subagent_type"])?.into());
            }
        }
        "task_progress" => {
            put("state", "running".into());
            if truthy(&ev["description"]) {
                put("activity", short(text(&ev["description"])?, 120).into());
            }
            if truthy(&ev["last_tool_name"]) {
                put("last_tool", text(&ev["last_tool_name"])?.into());
            }
        }
        "task_updated" => {
            let status = ev["patch"]["status"].as_str().unwrap_or("");
            let now = match status {
                "running" => Some("running".into()),
                "cancelled" | "error" => Some("stopped".into()),
                s => state(s),
            };
            let back = &ev["patch"]["is_backgrounded"];
            if now.is_none() && !back.is_boolean() {
                return Ok(vec![]); // nothing shown changed
            }
            if let Some(s) = now {
                put("state", s.into());
            }
            if back.is_boolean() {
                put("background", back.clone());
            }
        }
        "task_notification" => {
            put("state", state(ev["status"].as_str().unwrap_or("")).unwrap_or_else(|| "completed".into()).into());
            if truthy(&ev["summary"]) {
                put("summary", clip_text(strip(text(&ev["summary"])?)).into());
            }
        }
        _ => return Ok(vec![]),
    }
    Ok(vec![out.into()])
}

fn system(ev: &Value) -> Events {
    let shown = |v: &Value| match v {
        Value::Null => Ok("None".to_owned()),
        Value::String(s) => Ok(s.clone()),
        Value::Number(n) => Ok(n.to_string()),
        _ => Err(Odd),
    };
    Ok(match ev["subtype"].as_str().unwrap_or("") {
        "init" => {
            if truthy(&ev["mx_same_proc"]) {
                return Err(Odd);
            }
            let engine = Some(text(&ev["engine"])?).filter(|e| !e.is_empty()).unwrap_or(ENGINE);
            let mut out = event("init", json!({"model": text(&ev["model"])?, "cwd": text(&ev["cwd"])?, "engine": engine}));
            let plugins: Vec<&str> = ev["plugins"].as_array().into_iter().flatten()
                .filter(|p| p.is_object() && truthy(&p["name"]) && p["path"] != "builtin")
                .map(|p| Ok(head(text(&p["name"])?, 80))).collect::<Result<_, Odd>>()?;
            if !plugins.is_empty() {
                out.insert("plugins".into(), plugins.into());
            }
            if let Some(servers) = ev["mcp_servers"].as_array() {
                let ours = |s: &&Value| s["name"].as_str().is_some_and(|n| n.starts_with("claude.ai ")) || s["source"] == "claudeai";
                let names: Vec<&str> = servers.iter().filter(ours).filter_map(|s| s["name"].as_str()).collect();
                out.insert("_connectors".into(), names.into());
            }
            vec![out.into()]
        }
        "hook_response" => hook(ev)?,
        "ui_status" => {
            let t = text(&ev["text"])?;
            if strip(t).is_empty() { vec![] } else { note("info", plain(t), json!({"plugin": head(text(&ev["plugin"])?, 80)})) }
        }
        "compact_boundary" => note("info", "Harness compacted its context automatically.".into(), Value::Null),
        "status" if ev["status"] == "compacting" => note("info", "Harness is compacting its context…".into(), json!({"compacting": true})),
        "status" if ev["compact_result"] == "failed" || truthy(&ev["compact_error"]) => {
            let why = head(strip(text(&ev["compact_error"])?), 300);
            note("warn", if why.is_empty() { "Compaction failed.".into() } else { format!("Compaction failed: {why}") }, Value::Null)
        }
        "background_tasks_changed" if ev["tasks"].is_array() => {
            let ids = ev["tasks"].as_array().into_iter().flatten().filter(|x| x.is_object()).map(|x| shown(&x["task_id"])).collect::<Result<Vec<_>, _>>()?;
            vec![event("tasks", json!({ "running": ids })).into()]
        }
        "api_retry" => {
            let t = format!("API retry {}/{}: {}", shown(&ev["attempt"])?, shown(&ev["max_retries"])?, text(&ev["error"])?);
            let mut out = event("note", json!({"level": "warn"}));
            out.insert("text".into(), strip(&t).into());
            vec![out.into()]
        }
        sub if sub.starts_with("task_") => task(ev, sub)?,
        _ => vec![],
    })
}

/// One object of Claude Code's output -> events. `seen`: the messages whose usage was given.
pub fn translate(ev: &Value, seen: &mut HashSet<String>) -> Events {
    let kind = ev["type"].as_str().unwrap_or("");
    let inside = truthy(&ev["parent_tool_use_id"]); // a sub-agent's: only what it calls matters
    match kind {
        "user" => user(ev, inside),
        "assistant" => assistant(ev, seen, inside),
        _ if inside => Ok(vec![]),
        "system" => system(ev),
        "result" => result(ev),
        "rate_limit_event" => Ok(vec![event("limits", json!({"info": ev["rate_limit_info"]})).into()]),
        "control_request" if ev["request"]["subtype"] == "can_use_tool" => Err(Odd), // a question: Python asks it
        _ => Ok(vec![]),
    }
}

// ---- the raw log ---------------------------------------------------------------------------------------------------

/// The line as the raw log keeps it (clip.py), None when it is not kept: progress only.
pub fn raw(line: &str, ev: &Value) -> Option<String> {
    if ev["type"] == "stream_event" || (ev["type"] == "system" && ev["subtype"] == "thinking_tokens") {
        return None;
    }
    if !longer(line, RAW_RESULT_MOST) && !line.contains("\"signature\"") && !line.contains("\"redacted_thinking\"") {
        return Some(line.to_owned());
    }
    let user = ev["type"] == "user";
    if !user && ev["type"] != "assistant" && !(ev["type"] == "system" && ev["subtype"] == "init") {
        return Some(line.to_owned());
    }
    let mut ev = ev.clone();
    if ev["type"] == "system" {
        if let Some(o) = ev.as_object_mut() {
            o.retain(|k, _| INIT_KEEP.contains(&k.as_str()));
        }
        return Some(dumps(&ev));
    }
    if let Some(o) = ev.as_object_mut().filter(|_| user) {
        o.shift_remove("tool_use_result");
        o.shift_remove("toolUseResult");
    }
    if let Some(blocks) = ev.get_mut("message").and_then(|m| m.get_mut("content")).and_then(Value::as_array_mut) {
        blocks.iter_mut().filter_map(Value::as_object_mut).for_each(|b| if user { clip_result(b) } else { clip_answer(b) });
    }
    Some(dumps(&ev))
}

fn clip_answer(b: &mut Obj) {
    match b.get("type").and_then(Value::as_str) {
        Some("thinking") => drop(b.shift_remove("signature")),
        Some("redacted_thinking") => drop(b.shift_remove("data")),
        Some("tool_use") => {
            let (any, lines) = b.get_mut("input").and_then(Value::as_object_mut).map(clip_input).unwrap_or_default();
            if any {
                b.insert("mx_clipped".into(), true.into());
            }
            if !lines.is_empty() {
                b.insert("mx_lines".into(), lines.into());
            }
        }
        _ => {}
    }
}

fn clip_result(b: &mut Obj) {
    if b.get("type").and_then(Value::as_str) != Some("tool_result") {
        return;
    }
    let (mut size, mut any) = (0, false);
    match b.get_mut("content") {
        Some(Value::String(s)) => (size, any) = clip_string(s),
        Some(Value::Array(parts)) => {
            for p in parts {
                let (n, cut) = clip_part(p);
                size += n;
                any |= cut;
            }
        }
        _ => {}
    }
    if any {
        b.insert("mx_clipped".into(), size.max(1).into());
    }
}

/// Its length, and whether it was cut.
fn clip_string(s: &mut String) -> (usize, bool) {
    let (n, cuts) = (s.chars().count(), longer(s, RAW_RESULT_MOST));
    if cuts {
        *s = cut(s, RAW_RESULT_MOST);
    }
    (n, cuts)
}

fn clip_part(p: &mut Value) -> (usize, bool) {
    if p["type"] == "image" {
        let n = if p["source"].is_object() { dumps(&p["source"]).chars().count() } else { 0 };
        *p = json!({"type": "text", "text": "[image]"});
        return (n, true);
    }
    match p.get_mut("text") {
        Some(Value::String(s)) => clip_string(s),
        _ => (0, false),
    }
}
