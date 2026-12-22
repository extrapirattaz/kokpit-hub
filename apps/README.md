# Kokpit apps

Each app is a window on **your** server: it asks for the address once, then shows it. No account, no third party.

| Platform | Build | Choose another server |
|---|---|---|
| Android 11+ | `python apps/android/build.py` (needs `ANDROID_HOME` and a JDK 11+); add `--member` for the member edition, and `--person` for a build that already knows your server (see `build.py`) | Back button |
| Windows 10/11 | `cargo build --release --manifest-path apps/windows/Cargo.toml` (needs Rust; uses the WebView2 runtime); add `--features member` for the member edition | start with `--change` |
| Linux | nothing to build: `bash apps/linux/kokpit.sh` (`--install` adds it to the menu) | `--change` |
| iPhone, iPad | open the page in Safari, then **Add to Home Screen** | |

- The Android APK is written to `apps/android/dist/Kokpit.apk` and signed with a key created on first use in
  `~/.kokpit-hub/`. Keep that folder: an update must be signed with the same key.
- The Windows program is `apps/windows/target/release/kokpit.exe`. It is not signed: Windows may warn.
- Two editions on Android and Windows. **Complete** (`Kokpit Hub`): Android opens the whole app; on Windows the owner can open the control room instead of the
  member page, with a tick box. **Member** (`Kokpit`, `Kokpit-Membre.apk` / `.exe`): only the member page, never the
  control room. They install side by side and keep their own settings. On Linux: `--owner` with `--change`.
- Agent on this computer (complete Windows edition): Machines -> *Agent on this computer* runs Claude Code or Codex,
  when installed on the PC, in a folder picked in the app's own dialog (remembered in `%APPDATA%\KokpitHub\folders.txt`),
  on a model of the server's Ollama (port 11434 of the server's address). The page can ask for nothing else: only these
  two programs, only a picked folder, the instructions on stdin. Claude Code edits files without asking but runs no
  command; Codex works in its Windows sandbox (writes in the folder only). See `apps/windows/src/runner.rs`.
  - **Allow everything** (remembered on this PC): Claude Code with `--dangerously-skip-permissions`, Codex with
    `danger-full-access`. It has the rights of the app.
  - **Restart as administrator** starts the app again elevated (Windows asks you; ShellExecute `runas`); **Back to
    normal user** starts it again through Explorer. The elevated app keeps its own WebView data
    (`%LOCALAPPDATA%\KokpitHub\webview-admin`), so you sign in once there. See `apps/windows/src/pc.rs`.
- This computer on the Machines page (complete Windows edition): its processor, memory, fixed disks, uptime (one
  PowerShell call, CIM) and NVIDIA graphics cards (`nvidia-smi`), read each time the page asks.
- Folders kept in sync (complete Windows edition): SSH and sync -> *Folders kept in sync with the server*, one switch per
  picked folder. Its copy is `~/Kokpit-PC/<computer>/<folder>` on the server. Every 15 s while the app is open, each
  side gets what changed on the other. Rules:
  - a file removed on one side is moved to `.kokpit-corbeille/<date>/` on the other, never deleted;
  - changed on both sides: the PC keeps the server's version beside it, `name (serveur YYYYmmdd-HHMMSS).ext`;
  - files over 32 MB, links and the folders `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `target` stay
    out; the page shows how many files were left out;
  - the app reads and writes only inside a folder picked in its own dialog, never through a link or a junction (`apps/windows/src/files.rs`); the
    server only inside `~/Kokpit-PC` (`server/maxxing/kokpit_sync.py`).
  Turning the switch off stops the sync and keeps both copies.
- Work window (complete Windows edition, 0.16.0): in Project mode, *New Work window* opens the conversation in a second
  window of the app, signed in like the first. It shows the Hub only; sync, runs and notifications stay with the first.
- SSH link (complete Windows edition, 0.17.0, `apps/windows/src/ssh.rs`): Windows' own `ssh.exe`, keys only
  (`BatchMode`), to a name of your SSH configuration or `user@address`. Settings: `%APPDATA%\KokpitHub\ssh.json`.
  - forwards, on 127.0.0.1 only: 19940 models, 21434 Ollama, 19119 Hermes, 15678 n8n, 18188 ComfyUI, 19090 Cockpit; a
    port another program already holds is left to it;
  - it comes back by itself after a cut, and everything it started ends with the app;
  - the folder shown to the server is served by rclone (SFTP) through the link and mounted there by the user units
    `kokpit-windows.service` and `kokpit-context.service`; the notes are read-only.
- Models in VS Code (complete Windows edition, 0.17.0, `apps/windows/src/vscode.rs`): only the group *Kokpit Hub - mes
  modèles* of `chatLanguageModels.json` is written. The file as it was is kept beside it, and a file that cannot be read
  is never replaced.
- The window comes back where it was, at the same size (`apps/windows/src/place.rs`).
- Agents write to you (complete editions): an agent's answer or a new notification shows as a system notification
  when the app is not in front, and a click opens its page. The page asks the server (`GET /api/kokpit/news`); no
  push service is involved.
  - Windows: in the notification area, while the app is open and its window minimized or behind another.
  - Android: a background check about every 15 minutes (later when the phone sleeps), even with the app closed, with
    the app's own sign-in and the certificate you trusted. Android 13+ asks once for the right to notify. Several
    notifications are bundled by Android: open the bundle to reach one page.
  - Settings -> Alerts -> *Messages from agents and notifications* turns it off (Android takes it into account when you
    leave the app). See `apps/windows/src/notify.rs` and `MainActivity.Watch`.
- The Android app trusts the certificate authorities installed on the phone, for a home server with its own CA.
- Dictation: the Android app asks for the microphone the first time the page needs it, for its own server only.

Upstream's `android/` folder is something else (Harness Link: it lets the server control a phone).

## Tried

Android 15 emulator and Windows 11 against a test server; the Linux script with a stand-in browser. Not tried on a
physical phone, on iOS, or on a Linux desktop.
