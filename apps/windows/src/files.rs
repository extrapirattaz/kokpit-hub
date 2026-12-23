//! This computer's side of a folder kept the same as a server folder (core/src/sync.rs decides, the page
//! web/src/features/kokpit/FolderSync.tsx carries): list, read, write and move files inside a folder picked in this
//! app's own dialog. Paths come with '/' between plain names and never leave the folder; a write or a move happens
//! only if the file is still as the server last saw it, and a move only goes to the folder's trash.
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::{json, Map, Value};
use std::{
    fs,
    io::{ErrorKind, Write},
    path::{Path, PathBuf},
    time::UNIX_EPOCH,
};

// shortcut: a file crosses the page in one piece (kokpit_sync.FILE_MAX on the server); bigger ones stay here
const FILE_MAX: u64 = 32 * 1024 * 1024;
const FILES_MAX: usize = 50_000;
const TMP: &str = ".kokpit-tmp";
const TRASH: &str = ".kokpit-corbeille/";

/// [size, modified in ms] of a file; None if there is none.
fn stat(p: &Path) -> Result<Option<[u64; 2]>, String> {
    match fs::symlink_metadata(p) {
        Ok(m) if m.is_file() => {
            let ms = m.modified().ok().and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map_or(0, |d| d.as_millis() as u64);
            Ok(Some([m.len(), ms]))
        }
        Ok(_) => Err(format!("not a file: {}", p.display())),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.to_string()),
    }
}

/// `rel` inside `dir`: plain names only, none Windows could not hold.
pub fn inside(dir: &str, rel: &str) -> Option<PathBuf> {
    let bad = |p: &str| {
        p.is_empty() || p == "." || p == ".." || p.ends_with(['.', ' ']) || p.chars().any(|c| c < ' ' || "\\:*?\"<>|".contains(c))
    };
    (rel.len() <= 1024 && !rel.split('/').any(bad)).then(|| rel.split('/').fold(PathBuf::from(dir), |p, part| p.join(part)))
}

/// True when a folder between `dir` and `p` is a link or a junction: a write through it would land somewhere else.
fn through_link(dir: &Path, p: &Path) -> bool {
    p.ancestors().skip(1).take_while(|a| *a != dir).any(|a| fs::symlink_metadata(a).is_ok_and(|m| m.file_type().is_symlink()))
}

fn same(p: &Path, expect: &Value) -> Result<(), String> {
    let now = stat(p)?.map_or(Value::Null, |s| json!(s));
    if now == *expect { Ok(()) } else { Err("changed".into()) }
}

fn scan(dir: &Path, skip: &[&str]) -> Result<Value, String> {
    let mut files = Map::new();
    let mut unread = Vec::new(); // told apart from what was removed: the server leaves it as it was
    let mut todo = vec![(dir.to_path_buf(), String::new())];
    while let Some((at, rel)) = todo.pop() {
        let entries = match fs::read_dir(&at) {
            Ok(e) => e,
            Err(e) if rel.is_empty() => return Err(e.to_string()),
            Err(e) if e.kind() == ErrorKind::NotFound => continue,
            Err(_) => {
                unread.push(format!("{rel}/")); // the rest still syncs
                continue;
            }
        };
        for entry in entries.flatten() {
            let (Ok(kind), name) = (entry.file_type(), entry.file_name().to_string_lossy().into_owned()) else { continue };
            let path = if rel.is_empty() { name.clone() } else { format!("{rel}/{name}") };
            // a link or a junction is not followed: is_dir and is_file are false for it
            if kind.is_dir() && !skip.contains(&name.as_str()) {
                todo.push((entry.path(), path));
            } else if kind.is_file() && !name.ends_with(TMP) {
                match stat(&entry.path()) {
                    Ok(Some(s)) => {
                        files.insert(path, json!(s));
                    }
                    Ok(None) => {}
                    Err(_) => unread.push(path),
                }
            }
        }
        if files.len() > FILES_MAX {
            return Err(format!("more than {FILES_MAX} files"));
        }
    }
    Ok(json!({ "files": files, "unread": unread }))
}

fn read(p: &Path) -> Result<Value, String> {
    let s = stat(p)?.ok_or("no such file")?;
    if s[0] > FILE_MAX {
        return Err("file too large".into());
    }
    let data = fs::read(p).map_err(|e| e.to_string())?;
    Ok(json!({ "data": STANDARD.encode(data), "pc": s }))
}

fn write(p: &Path, data: &str, expect: &Value) -> Result<Value, String> {
    same(p, expect)?;
    let bytes = STANDARD.decode(data).map_err(|e| e.to_string())?;
    if let Some(parent) = p.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let mut tmp = p.as_os_str().to_owned();
    tmp.push(TMP);
    // whole on the disk before it has the name: a power loss leaves the old file, never an empty one
    fs::File::create(&tmp).and_then(|mut f| f.write_all(&bytes).and_then(|()| f.sync_data())).map_err(|e| e.to_string())?;
    fs::rename(&tmp, p).map_err(|e| e.to_string())?;
    Ok(json!({ "pc": stat(p)? }))
}

fn move_to(p: &Path, to: &Path, expect: &Value) -> Result<Value, String> {
    same(p, expect)?;
    same(to, &Value::Null)?; // never over what the trash already holds
    if let Some(parent) = to.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    fs::rename(p, to).map_err(|e| e.to_string())?;
    Ok(json!({}))
}

/// One file request of the page on `dir`, a folder the person picked here.
pub fn handle(op: &str, dir: &str, msg: &Value) -> Result<Value, String> {
    let at = |key: &str| {
        let p = inside(dir, msg[key].as_str().unwrap_or_default()).ok_or_else(|| format!("bad path: {key}"))?;
        if through_link(Path::new(dir), &p) { Err(format!("inside a link: {key}")) } else { Ok(p) }
    };
    match op {
        "scan" => {
            let skip: Vec<&str> = msg["skip"].as_array().map(|a| a.iter().filter_map(Value::as_str).collect()).unwrap_or_default();
            scan(Path::new(dir), &skip)
        }
        "read" => read(&at("path")?),
        "write" => write(&at("path")?, msg["data"].as_str().unwrap_or_default(), &msg["expect"]),
        "move" if msg["to"].as_str().is_some_and(|t| t.starts_with(TRASH)) => move_to(&at("path")?, &at("to")?, &msg["expect"]),
        "move" => Err("only to the trash folder".into()),
        _ => Err("unknown request".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths_stay_inside_the_folder() {
        assert_eq!(inside("C:\\w", "a/b.txt"), Some(PathBuf::from("C:\\w\\a\\b.txt")));
        assert!(inside("C:\\w", ".env").is_some());
        for bad in ["", "..", "a/../b", "/x", "a//b", "C:/x", "a\\b", "a:b", "x.", "x ", "a\u{1}"] {
            assert!(inside("C:\\w", bad).is_none(), "{bad}");
        }
    }

    #[test]
    fn nothing_is_written_through_a_junction() {
        let base = std::env::temp_dir().join(format!("kokpit-junction-{}", std::process::id()));
        let (dir, outside) = (base.join("in"), base.join("out"));
        fs::create_dir_all(dir.join("real")).unwrap();
        fs::create_dir_all(&outside).unwrap();
        let made = std::process::Command::new("cmd").args(["/c", "mklink", "/J"]).arg(dir.join("link")).arg(&outside).output().unwrap();
        assert!(made.status.success());
        let write = |path: &str| handle("write", dir.to_str().unwrap(), &json!({"path": path, "data": "", "expect": null}));
        assert_eq!(write("link/x.txt"), Err("inside a link: path".into()));
        assert_eq!(write("link/deep/x.txt"), Err("inside a link: path".into()));
        assert!(write("real/x.txt").is_ok() && !outside.join("x.txt").exists());
        let _ = fs::remove_dir(dir.join("link")); // the junction itself, before the folders
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_folder_read_written_and_moved_to_its_trash() {
        let dir = std::env::temp_dir().join(format!("kokpit-files-{}", std::process::id()));
        let d = dir.to_str().unwrap();
        let ask = |m: Value| handle(m["op"].as_str().unwrap(), d, &m);
        let made = ask(json!({"op": "write", "path": "a/b.txt", "data": STANDARD.encode("one"), "expect": null})).unwrap();
        // written again as if it were not there: refused, nothing lost
        assert_eq!(ask(json!({"op": "write", "path": "a/b.txt", "data": "", "expect": null})), Err("changed".into()));
        fs::create_dir_all(dir.join("node_modules")).unwrap();
        fs::write(dir.join("node_modules/x.js"), "x").unwrap();
        let files = ask(json!({"op": "scan", "skip": ["node_modules"]})).unwrap();
        assert_eq!(files["files"], json!({"a/b.txt": made["pc"]}));
        let got = ask(json!({"op": "read", "path": "a/b.txt"})).unwrap();
        assert_eq!(STANDARD.decode(got["data"].as_str().unwrap()).unwrap(), b"one");
        assert_eq!(ask(json!({"op": "move", "path": "a/b.txt", "to": "elsewhere/b.txt", "expect": made["pc"]})),
                   Err("only to the trash folder".into()));
        ask(json!({"op": "move", "path": "a/b.txt", "to": ".kokpit-corbeille/1/a/b.txt", "expect": made["pc"]})).unwrap();
        assert!(!dir.join("a/b.txt").exists() && dir.join(".kokpit-corbeille/1/a/b.txt").is_file());
        let _ = fs::remove_dir_all(&dir);
    }
}
