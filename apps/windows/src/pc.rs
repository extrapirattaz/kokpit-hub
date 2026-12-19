//! This computer, for the Hub's page: what the Machines page shows of it (op "pcinfo": processor, memory, disks and
//! graphics cards, read by PowerShell and nvidia-smi away from the window's thread), and a restart of this app as
//! administrator for "Allow everything" (op "elevate": Windows asks the person with its own prompt) or back as the
//! signed-in user (op "normal", through Explorer, which starts programs without the administrator's rights).
use serde_json::{json, Map, Value};
use std::{
    env,
    os::windows::process::CommandExt,
    process::{Command, Stdio},
};
use windows::core::{w, HSTRING, PCWSTR};
use windows::Win32::UI::Shell::{IsUserAnAdmin, ShellExecuteW};
use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

const NO_WINDOW: u32 = 0x0800_0000;
/// One PowerShell call for the system, the processors, the memory (KiB) and the fixed disks (bytes).
const CIM: &str = "$o=Get-CimInstance Win32_OperatingSystem;$c=@(Get-CimInstance Win32_Processor);\
$d=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3');[pscustomobject]@{os=$o.Caption;cpu_name=$c[0].Name.Trim();\
cpu=[int](($c|Measure-Object LoadPercentage -Average).Average);ram_total=[double]$o.TotalVisibleMemorySize;\
ram_free=[double]$o.FreePhysicalMemory;up_s=[int]((Get-Date)-$o.LastBootUpTime).TotalSeconds;\
disks=@($d|ForEach-Object{[pscustomobject]@{name=$_.DeviceID;size=[double]$_.Size;free=[double]$_.FreeSpace}})}|ConvertTo-Json -Compress -Depth 3";
/// ShellExecute succeeded when it returns more than this.
const SHELL_OK: isize = 32;

/// This app runs with the administrator's rights.
pub fn is_admin() -> bool {
    unsafe { IsUserAnAdmin().as_bool() }
}

fn output(program: &str, args: &[&str]) -> Option<String> {
    let out = Command::new(program).args(args).creation_flags(NO_WINDOW).stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).into_owned())
}

/// nvidia-smi's lines (name, memory used and total in MiB, use in %), as the Machines page draws them.
pub fn gpus(csv: &str) -> Vec<Value> {
    csv.lines()
        .filter_map(|line| {
            let f: Vec<&str> = line.split(',').map(str::trim).collect();
            if f.len() != 4 || f[0].is_empty() {
                return None;
            }
            Some(json!({"name": f[0], "used_mb": f[1].parse::<u64>().ok()?, "total_mb": f[2].parse::<u64>().ok()?,
                        "busy": f[3].parse::<u64>().ok()?}))
        })
        .collect()
}

fn round1(gb: f64) -> f64 {
    (gb * 10.0).round() / 10.0
}

/// What PowerShell printed, in the Machines page's terms (`Machine` in web/src/features/kokpit/api.ts).
pub fn shape(raw: &Value, smi: &str, name: &str, admin: bool) -> Value {
    let kib = |k: &str| raw[k].as_f64().unwrap_or(0.0) * 1024.0 / 1e9;
    let mut stats = Map::new();
    if raw["cpu"].is_number() {
        stats.insert("cpu".into(), raw["cpu"].clone());
    }
    if kib("ram_total") > 0.0 {
        stats.insert("ram_total_gb".into(), json!(round1(kib("ram_total"))));
        stats.insert("ram_used_gb".into(), json!(round1(kib("ram_total") - kib("ram_free"))));
    }
    if raw["up_s"].is_number() {
        stats.insert("up_s".into(), raw["up_s"].clone());
    }
    let disks: Vec<Value> = raw["disks"].as_array().into_iter().flatten()
        .map(|d| {
            let (size, free) = (d["size"].as_f64().unwrap_or(0.0), d["free"].as_f64().unwrap_or(0.0));
            json!({"name": d["name"], "used_gb": ((size - free) / 1e9).round(), "total_gb": (size / 1e9).round()})
        })
        .filter(|d| d["total_gb"].as_f64().unwrap_or(0.0) > 0.0)
        .collect();
    let os = raw["os"].as_str().unwrap_or("Windows").trim_start_matches("Microsoft ").to_string();
    json!({"name": name, "os": os, "cpu_name": raw["cpu_name"], "ram_gb": round1(kib("ram_total")), "stats": stats,
           "disks": disks, "gpus": gpus(smi), "admin": admin})
}

/// This computer now (a few seconds: run it away from the window's thread).
pub fn info() -> Value {
    let raw = output("powershell", &["-NoProfile", "-NonInteractive", "-Command", CIM])
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or(Value::Null);
    let smi = output("nvidia-smi", &["--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"])
        .unwrap_or_default();
    shape(&raw, &smi, &env::var("COMPUTERNAME").unwrap_or_default(), is_admin())
}

/// Starts this app again, as administrator (`admin`) or as the signed-in user. True when the new one started: the
/// caller then closes this one. False when Windows refused or the person said no.
pub fn restart(admin: bool) -> bool {
    let Ok(exe) = env::current_exe() else { return false };
    let code = unsafe {
        if admin {
            ShellExecuteW(None, w!("runas"), &HSTRING::from(exe.as_os_str()), PCWSTR::null(), PCWSTR::null(), SW_SHOWNORMAL)
        } else {
            let quoted = HSTRING::from(format!("\"{}\"", exe.display()));
            ShellExecuteW(None, w!("open"), w!("explorer.exe"), &quoted, PCWSTR::null(), SW_SHOWNORMAL)
        }
    };
    code.0 as isize > SHELL_OK
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn graphics_cards_from_nvidia_smi() {
        let g = gpus("NVIDIA GeForce RTX 5090, 1024, 32607, 7\nbad line\n, 1, 2, 3\n");
        assert_eq!(g, vec![json!({"name": "NVIDIA GeForce RTX 5090", "used_mb": 1024, "total_mb": 32607, "busy": 7})]);
    }

    #[test]
    fn the_page_gets_gigabytes_and_only_what_was_read() {
        let raw = json!({"os": "Microsoft Windows 11 Pro", "cpu_name": "CPU", "cpu": 12, "ram_total": 33554432.0,
                         "ram_free": 16777216.0, "up_s": 3600,
                         "disks": [{"name": "C:", "size": 1.0e12, "free": 4.0e11}, {"name": "Z:", "size": 0.0, "free": 0.0}]});
        let v = shape(&raw, "", "PC", false);
        assert_eq!(v["os"], "Windows 11 Pro");
        assert_eq!(v["stats"]["ram_total_gb"], 34.4);
        assert_eq!(v["stats"]["ram_used_gb"], 17.2);
        assert_eq!(v["disks"], json!([{"name": "C:", "used_gb": 600.0, "total_gb": 1000.0}]));
        let empty = shape(&Value::Null, "", "PC", false);
        assert!(empty["stats"].as_object().unwrap().is_empty() && empty["disks"].as_array().unwrap().is_empty());
    }
}

#[cfg(test)]
mod live {
    /// Reads this very computer (cargo test -- --ignored live): what the Machines page would get.
    #[test]
    #[ignore]
    fn live_this_computer() {
        let v = super::info();
        println!("{v}");
        assert!(v["stats"]["ram_total_gb"].as_f64().unwrap_or(0.0) > 0.0 && !v["disks"].as_array().unwrap().is_empty());
    }
}
